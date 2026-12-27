"""Local, descriptive acoustic comparison and bounded favorite variations.

Descriptors are not speaker embeddings, intelligibility or quality scores.
Compare recordings only under matched text, locale and synthesis settings.
"""
from __future__ import annotations
import math
import wave
import numpy as np
from .voice_blend import AXES, Mixture, parents_of, parent_weights, validate_parents


def measure_audio(audio, rate):
    x=np.asarray(audio,dtype=np.float64)
    if rate!=24000 or x.ndim!=1 or not x.size or not np.isfinite(x).all():
        raise ValueError("Expected finite mono 24 kHz audio")
    frame=1440
    hop=720
    if x.size<frame:
        xpad=np.pad(x,(0,frame-x.size))
    else:
        xpad=x
    frames=np.lib.stride_tricks.sliding_window_view(xpad,frame)[::hop]
    rms=np.sqrt(np.mean(frames*frames,axis=1))
    active=rms>=max(.001,float(rms.max())*.05)
    pitch=[];centroids=[]
    window=np.hanning(frame)
    frequencies=np.fft.rfftfreq(frame,1/rate)
    lo,hi=rate//500,rate//60
    for segment in frames[active]:
        centered=segment-segment.mean()
        spectrum=np.abs(np.fft.rfft(centered*window))**2
        power=spectrum.sum()
        if power>1e-14:
            centroids.append(float(spectrum@frequencies/power))
        # Normalized overlap autocorrelation. First strong local peak
        # avoids preferentially selecting a multiple of the period.
        corr=np.correlate(centered,centered,"full")[frame-1:frame-1+hi+2]
        energy=np.r_[0,np.cumsum(centered**2)]
        lags=np.arange(hi+2)
        denom=np.sqrt(np.maximum(0,energy[frame-lags]*(energy[frame]-energy[lags])))
        ac=np.divide(corr,denom,out=np.zeros_like(corr),where=denom>1e-12)
        peaks=np.flatnonzero((ac[lo:hi+1]>ac[lo-1:hi])&(ac[lo:hi+1]>=ac[lo+1:hi+2]))+lo
        if peaks.size:
            best=float(ac[peaks].max())
            eligible=peaks[ac[peaks]>=max(.65,.9*best)]
            if eligible.size:
                lag=int(eligible[0])
                left,mid,right=ac[lag-1:lag+2]
                curvature=left-2*mid+right
                offset=float(np.clip(.5*(left-right)/curvature,-.5,.5)) if curvature else 0.
                pitch.append(rate/(lag+offset))
    return dict(duration_s=x.size/rate,
                pitch_hz=float(np.median(pitch)) if pitch else None,
                pitch_iqr_hz=float(np.percentile(pitch,75)-np.percentile(pitch,25)) if pitch else None,
                centroid_hz=float(np.median(centroids)) if centroids else None,
                voiced_fraction=len(pitch)/len(frames),
                active_fraction=float(np.mean(active)),
                rms_dbfs=20*math.log10(max(float(np.sqrt(np.mean(x*x))),1e-12)),
                clipped_fraction=float(np.mean(np.abs(x)>=.9999)))


def measure_wav(path):
    with wave.open(str(path),"rb") as f:
        if f.getnchannels()!=1 or f.getsampwidth()!=2 or f.getframerate()!=24000 or f.getnframes()>24000*120:
            raise ValueError("Expected bounded 24 kHz mono PCM16 audition")
        x=np.frombuffer(f.readframes(f.getnframes()),dtype="<i2").astype(np.float64)/32768
    return measure_audio(x,24000)


def contrast_order(rows):
    """Greedy max-min distance, retaining every candidate.

    Fixed descriptive scales, not learned perceptual distances. Missing
    features are omitted for the entire comparison (not replaced by zero).
    """
    names=sorted(rows)
    if not names:return []
    fields=[("pitch_hz",lambda v:3*math.log2(v)),
            ("centroid_hz",lambda v:2*math.log2(v)),
            ("duration_s",lambda v:4*math.log2(v)),
            ("voiced_fraction",lambda v:4*v)]
    cols=[]
    for field,transform in fields:
        values=[rows[n].get(field) for n in names]
        if any(v is None or not math.isfinite(v) or (field!="voiced_fraction" and v<=0) for v in values):
            continue
        cols.append([transform(v) for v in values])
    if not cols:return names
    x=np.array(cols).T
    distances=np.linalg.norm(x[:,None]-x[None,:],axis=2)
    # Start at the medoid: a deterministic reference, not the best voice.
    chosen=[int(np.argmin(distances.sum(axis=1)))]
    while len(chosen)<len(names):
        score=distances[:,chosen].min(axis=1)
        score[chosen]=-1
        chosen.append(int(np.argmax(score)))
    return [names[i] for i in chosen]


def variations(blend,*,count=6,seed=5,radius=.2):
    """Convex neighborhood, L1 change <= 2*radius per conditioning group."""
    validate_parents(blend)
    if type(count) is not int or not 1<=count<=12 or type(seed) is not int or not 0<=seed<2**32:
        raise ValueError("Use 1–12 variants and a uint32 seed")
    if isinstance(radius,bool) or not isinstance(radius,(int,float)) or not math.isfinite(radius) or not 0<=radius<=1:
        raise ValueError("Variation radius must be in [0,1]")
    parents=parents_of(blend)
    rng=np.random.Generator(np.random.PCG64(seed))
    independent=any(getattr(blend,axis) is not None for axis in AXES)
    base=blend.weights if isinstance(blend,Mixture) else (1-blend.weight,blend.weight)
    def vary(weights):
        target=rng.dirichlet(np.ones(len(parents)))
        if radius==0:return tuple(weights)
        return tuple(((1-radius)*np.asarray(weights)+radius*target).tolist())
    return [Mixture(f"{blend.name[:18]}-v{seed}-{i+1:02}",parents,vary(base),
                    **({axis:vary(parent_weights(blend,axis)) for axis in AXES} if independent else {}))
            for i in range(count)]

"""Portable delivery presets and explicit offline post-processing."""
from dataclasses import dataclass, asdict
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import numpy as np
from .delivery import DELIVERY_RANGES

STYLE_RANGES={**DELIVERY_RANGES,"pitch":(-4,4),"weight":(-6,6),"resonance":(-6,6),"air":(-6,6)}

@dataclass(frozen=True)
class VoiceStyle:
    energy: float=2
    tension: float=2
    valence: float=2
    assertiveness: float=2
    pitch: float=0
    weight: float=0
    resonance: float=0
    air: float=0

    def __post_init__(self):
        for name,(lo,hi) in STYLE_RANGES.items():
            value=getattr(self,name)
            if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or not lo<=value<=hi:
                raise ValueError(f"{name} must be finite in [{lo}, {hi}]")

    def delivery(self):
        return {axis:getattr(self,axis) for axis in DELIVERY_RANGES}

    def has_effects(self):
        return any(getattr(self,k)!=0 for k in ("pitch","weight","resonance","air"))

STYLE_PRESETS={
    "Neutral":VoiceStyle(),
    "Soft":VoiceStyle(energy=1.8,tension=1,valence=2.2,assertiveness=2.1),
    "Assertive":VoiceStyle(energy=2.3,tension=2.4,valence=2.1,assertiveness=2.4),
    "Warm":VoiceStyle(energy=1.8,tension=1.4,weight=3,air=-2),
    "Bright":VoiceStyle(energy=2.2,valence=2.2,resonance=2,air=3),
    "Lower pitch":VoiceStyle(pitch=-2),
    "Higher pitch":VoiceStyle(pitch=2),
}

def save_style(style,path):
    if not isinstance(style,VoiceStyle):raise ValueError("Invalid style")
    path=Path(path)
    with tempfile.TemporaryDirectory(prefix=".scylla-style-",dir=path.parent) as d:
        stage=Path(d)/"style.json"
        stage.write_text(json.dumps({"schema":1,"style":asdict(style)},indent=2,allow_nan=False)+"\n",encoding="utf-8")
        os.link(stage,path)

def load_style(path):
    path=Path(path)
    if path.stat().st_size>4096:raise ValueError("Style file too large")
    doc=json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(doc,dict) or set(doc)!={"schema","style"} or doc["schema"]!=1 or not isinstance(doc["style"],dict) or set(doc["style"])!=set(STYLE_RANGES):
        raise ValueError("Unsupported style")
    return VoiceStyle(**doc["style"])

def apply_style(audio,rate,style):
    """DSP only; native delivery is applied separately at synthesis."""
    x=np.asarray(audio,dtype=np.float32)
    if rate!=24000 or x.ndim!=1 or not x.size or not np.isfinite(x).all():
        raise ValueError("Expected finite mono 24 kHz audio")
    if not style.has_effects():
        return x
    if x.size>rate*120:raise ValueError("Styled auditions limited to 120 seconds")
    exe=shutil.which("ffmpeg")
    if not exe:raise RuntimeError("Audio effects require local FFmpeg; neutral delivery does not")
    filters=[]
    if style.pitch:
        filters.append(f"rubberband=pitch={2**(style.pitch/12):.12g}:tempo=1:formant=preserved:pitchq=quality")
    if style.weight:filters.append(f"bass=f=220:g={style.weight:g}")
    if style.resonance:filters.append(f"equalizer=f=1200:t=q:w=1:g={style.resonance:g}")
    if style.air:filters.append(f"treble=f=3500:g={style.air:g}")
    try:
        proc=subprocess.run([exe,"-hide_banner","-loglevel","error","-nostdin","-f","f32le","-ar","24000","-ac","1","-i","pipe:0","-af",",".join(filters),"-f","f32le","-ar","24000","-ac","1","pipe:1"],
                            input=x.astype("<f4",copy=False).tobytes(),capture_output=True,timeout=30,check=False)
    except subprocess.TimeoutExpired as exc:raise RuntimeError("Local audio effect timed out") from exc
    if proc.returncode!=0:raise RuntimeError("Local audio effect failed: "+proc.stderr.decode(errors="replace")[:400])
    y=np.frombuffer(proc.stdout,dtype="<f4").copy()
    if not y.size or y.size>rate*121 or not np.isfinite(y).all():raise RuntimeError("Invalid audio effect result")
    peak=float(np.max(np.abs(y)))
    if peak>.99:y*=.99/peak
    return y

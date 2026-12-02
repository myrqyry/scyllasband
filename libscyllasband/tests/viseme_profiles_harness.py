"""Real model profile selection, timeline coverage and legacy PCM parity."""
import argparse
import ctypes as c
import json
from pathlib import Path
import runpy

p=argparse.ArgumentParser(description=__doc__)
p.add_argument("--library",required=True)
p.add_argument("--bundle",required=True)
a=p.parse_args()
n=runpy.run_path(str(Path(__file__).with_name("parity_harness.py")))["Native"](a.library)
class Timing(c.Structure):
    _fields_=[("size",c.c_uint32),("reserved",c.c_uint32),("punctuation_pause_ms",c.c_double)]
class TimingV2(c.Structure):
    _fields_=[("base",Timing),("alignment",c.c_uint32),("reserved2",c.c_uint32)]
class TimingV3(c.Structure):
    _fields_=[("base",TimingV2),("profiles",c.c_uint32),("reserved3",c.c_uint32)]
class Audio(c.Structure):
    _fields_=[("samples",c.POINTER(c.c_float)),("sample_count",c.c_int64),("sample_rate",c.c_int32),("metadata_json",c.c_char_p)]
class Event(c.Structure):
    _fields_=[("type",c.c_int),("chunk_index",c.c_int32),("chunk_count",c.c_int32),("chunk_id",c.c_char_p),
              ("metadata_json",c.c_char_p),("samples",c.POINTER(c.c_float)),("sample_count",c.c_int64),("sample_rate",c.c_int32)]
Callback=c.CFUNCTYPE(c.c_int32,c.POINTER(Event),c.c_void_p)
init=n.lib.scyllasband_timing_v3_init
init.argtypes=[c.POINTER(TimingV3)]
init.restype=None
render=n.lib.scyllasband_synthesize_group
render.argtypes=[c.c_void_p,c.c_void_p,c.POINTER(Timing),c.c_double,c.POINTER(Audio)]
stream=n.lib.scyllasband_synthesize_group_stream
stream.argtypes=[c.c_void_p,c.c_void_p,c.POINTER(Timing),c.c_double,Callback,c.c_void_p]
def run(q,t,expected=0):
    out=Audio()
    try:
        status=render(n.runtime,c.byref(q),c.byref(t),100.1,c.byref(out))
        assert status==expected,(status,n.error())
        if status:
            assert not out.samples and not out.metadata_json
            return
        return c.string_at(out.samples,out.sample_count*4),json.loads(out.metadata_json)
    finally: n.lib.scyllasband_audio_free(c.byref(out))

names=["sil","PP","FF","TH","DD","kk","CH","SS","nn","RR","aa","E","ih","oh","ou"]
# Independent explicit examples of documented OVR categories.
examples={"m":1,"p":1,"b":1,"f":2,"v":2,"θ":3,"ð":3,"t":4,"d":4,"k":5,"ɡ":5,"ʃ":6,"ʒ":6,"s":7,"z":7,"n":8,"l":8,"ɹ":9,"ɑ":10,"ɛ":11,"ɪ":12,"ɔ":13,"u":14,"<sil>":0}
n.open(a.bundle)
try:
    t=TimingV3();init(c.byref(t))
    assert t.base.base.size==c.sizeof(t) and t.profiles==0 and t.base.alignment==0
    t.base.base.punctuation_pause_ms=260
    q=n._request("[scylla] Peter bought five things. She knows the red cat. [ink:vi] Xin chào. Bạn khỏe không?","",5,4,"heun")
    q.voice_id=None
    v2=TimingV2(Timing(c.sizeof(TimingV2),0,260),1,0)
    baseline,bm=run(q,v2.base)
    t.profiles=1
    run(q,t.base.base,1) # cannot request profiles without alignment
    t.base.alignment=1
    t.profiles=8;run(q,t.base.base,1)
    t.profiles=7;t.reserved3=1;run(q,t.base.base,1)
    t.reserved3=0
    seen=set()
    for mask in range(8):
        t.profiles=mask
        pcm,meta=run(q,t.base.base)
        assert pcm==baseline
        for ch,old in zip(meta["chunks"],bm["chunks"],strict=True):
            al=ch["alignment"]
            assert {k:al[k] for k in old["alignment"]}==old["alignment"]
            assert set(al)-set(old["alignment"])=={k for bit,k in [(1,"ovr"),(2,"arkit"),(4,"live2d")] if mask&bit}
            for key in ("ovr","arkit","live2d"):
                if key not in al: continue
                track=al[key]
                assert track is not None,key
                expected_names=names if key=="ovr" else (["jawOpen","mouthClose","mouthFunnel","mouthPucker","mouthStretchLeft","mouthStretchRight","mouthPressLeft","mouthPressRight","mouthRollLower"] if key=="arkit" else ["ParamMouthOpenY","ParamMouthForm"])
                assert track["channels"]==expected_names
                events=track["events"]
                prev=ch["sample_start"]
                for end,values in events:
                    assert end>prev
                    assert len(values)==len(expected_names)
                    assert all((-1 if key=="live2d" and i==1 else 0)<=v<=1 for i,v in enumerate(values))
                    if key=="ovr": assert sum(values)==1 and values.count(1)==1
                    prev=end
                assert prev==ch["sample_end"]
                if ch["pause_samples"]:
                    assert events[0][0]>=ch["speech_sample_start"]
                    assert events[0][1]==([1]+[0]*14 if key=="ovr" else [0]*len(expected_names))
                if key=="ovr":
                    for phone,(start,end) in zip(ch["phones"],al["phones"]):
                        if phone in examples and end>start:
                            val=next(v for e,v in events if e>start)
                            assert val[examples[phone]]==1,(phone,val)
                            seen.add(phone)
            assert all(a[1]!=b[1] for key in ("ovr","arkit","live2d") if key in al for a,b in zip(al[key]["events"],al[key]["events"][1:]))
        if mask==7:
            parts=[]; tracks=[]
            @Callback
            def emit(ptr,_):
                e=ptr.contents
                if e.type==3:
                    parts.append(c.string_at(e.samples,e.sample_count*4))
                    tracks.append(json.loads(e.metadata_json)["alignment"])
                return 0
            n._check(stream(n.runtime,c.byref(q),c.byref(t.base.base),100.1,emit,None),"profile stream")
            assert b"".join(parts)==pcm
            assert tracks==[ch["alignment"] for ch in meta["chunks"]]
    assert len(seen)>=10,seen
    # Verify representative open, closed, spread and rounded presets on the
    # actual event timeline. Values are local rig presets, not SDK outputs.
    for ch in meta["chunks"]:
        al=ch["alignment"]
        for phone,(start,end) in zip(ch["phones"],al["phones"]):
            if end<=start: continue
            ovr=next(v.index(1) for e,v in al["ovr"]["events"] if e>start)
            ar=next(v for e,v in al["arkit"]["events"] if e>start)
            li=next(v for e,v in al["live2d"]["events"] if e>start)
            if ovr==1: assert ar[1]>0.5 and ar[6]==ar[7]>0.5 and li[0]==0
            elif ovr==10: assert ar[0]>0.75 and li[0]>0.75
            elif ovr==12: assert ar[4]==ar[5]>0.5 and li[1]>0
            elif ovr==14: assert ar[3]>0.75 and li[1]<0
            elif ovr==0: assert ar==[0]*9 and li==[0,0]
    # Reuse actual native seed and overlap, not a fixture or injected noise.
    pipeline=n.lib.scyllasband_runtime_set_pipeline
    pipeline.argtypes=[c.c_void_p,c.c_int32]
    status=pipeline(n.runtime,1)
    if status==0:
        piped,pm=run(q,t.base.base)
        assert piped==pcm
        assert [x["alignment"] for x in pm["chunks"]]==[x["alignment"] for x in meta["chunks"]]
        @Callback
        def stop(ptr,_): return int(ptr.contents.type==3)
        assert stream(n.runtime,c.byref(q),c.byref(t.base.base),100.1,stop,None)==3
        recovered,rm=run(q,t.base.base)
        assert recovered==pcm and [x["alignment"] for x in rm["chunks"]]==[x["alignment"] for x in meta["chunks"]]
        n._check(pipeline(n.runtime,0),"disable pipeline")
        print("Profile pipeline and cancellation recovery passed")
    else:
        assert status==1
    print("All profile masks, range and neutral checks, OVR phoneme examples, legacy PCM and streaming passed:",len(baseline)//4,"samples;",len(seen),"documented phone examples")
finally: n.close()

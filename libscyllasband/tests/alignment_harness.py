"""Native opt-in sample-indexed alignment, real model and unchanged PCM."""
import argparse
import ctypes as c
import json
from pathlib import Path
import runpy
import numpy as np
from scyllasband.viseme_alignment import _code

p=argparse.ArgumentParser(description=__doc__)
p.add_argument("--library",required=True)
p.add_argument("--bundle",required=True)
a=p.parse_args()
n=runpy.run_path(str(Path(__file__).with_name("parity_harness.py")))["Native"](a.library)
class Timing(c.Structure):
    _fields_=[("size",c.c_uint32),("reserved",c.c_uint32),("punctuation_pause_ms",c.c_double)]
class TimingV2(c.Structure):
    _fields_=[("base",Timing),("alignment",c.c_uint32),("reserved2",c.c_uint32)]
class Audio(c.Structure):
    _fields_=[("samples",c.POINTER(c.c_float)),("sample_count",c.c_int64),("sample_rate",c.c_int32),("metadata_json",c.c_char_p)]
class Event(c.Structure):
    _fields_=[("type",c.c_int),("chunk_index",c.c_int32),("chunk_count",c.c_int32),("chunk_id",c.c_char_p),
              ("metadata_json",c.c_char_p),("samples",c.POINTER(c.c_float)),("sample_count",c.c_int64),("sample_rate",c.c_int32)]
Callback=c.CFUNCTYPE(c.c_int32,c.POINTER(Event),c.c_void_p)
init=n.lib.scyllasband_timing_v2_init
init.argtypes=[c.POINTER(TimingV2)]
init.restype=None
render=n.lib.scyllasband_synthesize_group
render.argtypes=[c.c_void_p,c.c_void_p,c.POINTER(Timing),c.c_double,c.POINTER(Audio)]
stream=n.lib.scyllasband_synthesize_group_stream
stream.argtypes=[c.c_void_p,c.c_void_p,c.POINTER(Timing),c.c_double,Callback,c.c_void_p]
single=n.lib.scyllasband_synthesize_with_timing
single.argtypes=[c.c_void_p,c.c_void_p,c.POINTER(Timing),c.POINTER(Audio)]
def run(q,timing,pause=100.1,group=True,status=0):
    out=Audio()
    try:
        args=[n.runtime,c.byref(q),c.byref(timing)]
        if group: args.append(pause)
        got=(render if group else single)(*args,c.byref(out))
        assert got==status,(got,status,n.error())
        if status:
            assert not out.samples and not out.metadata_json
            return
        return c.string_at(out.samples,out.sample_count*4),json.loads(out.metadata_json)
    finally: n.lib.scyllasband_audio_free(c.byref(out))
def check(pcm,meta):
    cursor=0; word_count=0; labelled=0
    for ch in meta["chunks"]:
        al=ch["alignment"]
        assert al["version"]==1 and al["hop"]==512
        assert ch["sample_start"]==cursor
        start=cursor+ch["pause_samples"]
        assert ch["speech_sample_start"]==start
        boundaries=[start]
        for duration in ch["durations"]: boundaries.append(boundaries[-1]+duration*512)
        assert al["phones"]==[[s,e] for s,e in zip(boundaries,boundaries[1:])]
        assert boundaries[-1]==ch["sample_end"]
        events=[]
        def append(end,code):
            if events and events[-1][1]==code: events[-1][0]=end
            else: events.append([end,code])
        if ch["pause_samples"]: append(start,0)
        for phone,s,e in zip(ch["phones"],boundaries,boundaries[1:]):
            code=_code(phone)
            assert code is not None,phone
            if e>s: append(e,code)
        assert al["vrm1"]==events,(al["vrm1"],events)
        last=0
        for word in al["words"]:
            first,end=word["phone_start"],word["phone_end"]
            assert last<=first<end<=len(ch["phones"])
            assert word["sample_start"]==boundaries[first]
            assert word["sample_end"]==boundaries[end]
            assert word["sample_end"]>=word["sample_start"]
            assert ch["phones"][first]!="<sil>"
            assert ch["phones"][end-1]!="<sil>"
            assert isinstance(word["record_index"],int) and word["sentence_id"].startswith("chunk_")
            word_count+=1; labelled+=word["text"] is not None
            last=end
        assert al["words"]
        cursor=boundaries[-1]
    assert cursor==len(pcm)//4==meta["sample_count"]
    return word_count,labelled
n.open(a.bundle)
try:
    t=TimingV2();init(c.byref(t))
    assert t.base.size==c.sizeof(t) and t.alignment==0
    t.base.punctuation_pause_ms=260
    old=Timing(c.sizeof(Timing),0,260)
    q=n._request("[scylla] Hello, are you ready? The clock is ticking. [ink:fr] Bonjour, merci. [scylla] Goodbye.", "",5,4,"heun")
    q.voice_id=None
    plain,pm=run(q,old)
    disabled,dm=run(q,t.base)
    assert plain==disabled and all("alignment" not in ch for ch in dm["chunks"])
    t.alignment=2;run(q,t.base,status=1)
    t.alignment=1;t.reserved2=1;run(q,t.base,status=1)
    t.reserved2=0
    pcm,meta=run(q,t.base)
    assert pcm==plain
    words,labels=check(pcm,meta)
    assert (words,labels)==(11,11), (words,labels)
    assert [w["text"] for ch in meta["chunks"] for w in ch["alignment"]["words"]]==[
        "Hello,","are","you","ready?","The","clock","is","ticking.","Bonjour,","merci.","Goodbye."]
    events=[];parts=[];done=[]
    @Callback
    def emit(ptr,_):
        e=ptr.contents
        if e.type==3:
            parts.append(c.string_at(e.samples,e.sample_count*4))
            events.append(json.loads(e.metadata_json))
        if e.type==4: done.append(json.loads(e.metadata_json))
        return 0
    n._check(stream(n.runtime,c.byref(q),c.byref(t.base),100.1,emit,None),"alignment stream")
    assert b"".join(parts)==pcm
    assert [e["alignment"] for e in events]==[e["alignment"] for e in meta["chunks"]]
    assert done[0]["sample_count"]==len(pcm)//4
    q=n._request("Hello world. Are you ready?","scylla",5,4,"heun")
    p0,m0=run(q,old,group=False)
    p1,m1=run(q,t.base,group=False)
    assert p0==p1 and all("alignment" not in ch for ch in m0["chunks"])
    check(p1,m1)
    assert [w["text"] for ch in m1["chunks"] for w in ch["alignment"]["words"]]==["Hello","world.","Are","you","ready?"]
    # Deliberately use unnormalized punctuation/hyphens to exercise a
    # genuine text/G2P word-count mismatch without proportional labelling.
    q=n._request("Mother-in-law.","scylla",5,4,"heun")
    q.normalize_text=0
    x0,_=run(q,old,group=False)
    x1,xm=run(q,t.base,group=False)
    assert x0==x1
    assert check(x1,xm)==(3,0)
    # Vietnamese tone symbols can consume acoustic frames in this bundle.
    # Unlike the old frame-only HTTP header, the sample-indexed VRM track
    # can represent them as neutral without shortening the waveform.
    from scyllasband.viseme_alignment import encode_viseme_alignment
    q=n._request("Xin chào. Bạn khỏe không?","scylla",5,4,"heun")
    q.language=b"vi"
    v0,_=run(q,old,group=False)
    v1,vm=run(q,t.base,group=False)
    assert v0==v1
    check(v1,vm)
    assert any(p in "124567" and d>0 for ch in vm["chunks"]
               for p,d in zip(ch["phones"],ch["durations"]))
    assert encode_viseme_alignment(vm["chunks"],sample_count=len(v1)//4) is None
    print("Vietnamese acoustic tone intervals preserved in new sample-indexed VRM track")
    # The original group waveform and metadata must be identical with
    # real native lookahead (not the injected-noise sequential path).
    q=n._request("[scylla] Hello, are you ready? The clock is ticking. [ink:fr] Bonjour, merci. [scylla] Goodbye.","",5,4,"heun")
    q.voice_id=None
    pipeline=n.lib.scyllasband_runtime_set_pipeline
    pipeline.argtypes=[c.c_void_p,c.c_int32]
    status=pipeline(n.runtime,1)
    if status==0:
        piped,meta2=run(q,t.base)
        assert piped==pcm
        assert [e["alignment"] for e in meta2["chunks"]]==[e["alignment"] for e in meta["chunks"]]
        @Callback
        def stop(ptr,_):
            return int(ptr.contents.type==3)
        assert stream(n.runtime,c.byref(q),c.byref(t.base),100.1,stop,None)==3
        recovered,meta3=run(q,t.base)
        assert recovered==pcm
        assert [e["alignment"] for e in meta3["chunks"]]==[e["alignment"] for e in meta["chunks"]]
        n._check(pipeline(n.runtime,0),"disable pipeline")
        print("Aligned native pipeline and cancellation recovery passed")
    else:
        assert status==1
        print("Native lookahead unsupported on this platform")
    print("Exact PCM and stream alignment:",len(pcm)//4,"samples;",words,"G2P words,",labels,"labels; mismatch abstention passed")
finally: n.close()

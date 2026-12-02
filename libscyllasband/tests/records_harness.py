"""Real CPU LiteRT multi-record C ABI versus Python, with identical noise."""
import argparse
import ctypes as c
import json
import runpy
from pathlib import Path
import numpy as np
from scyllasband.runtime import ScyllasBandRuntime
from scyllasband.planner import parse_group_lines

p=argparse.ArgumentParser(description=__doc__)
p.add_argument("--library",required=True)
p.add_argument("--bundle",required=True)
a=p.parse_args()
n=runpy.run_path(str(Path(__file__).with_name("parity_harness.py")))["Native"](a.library)
class Record(c.Structure):
    _fields_=[("text",c.c_char_p),("voice_id",c.c_char_p),("language",c.c_char_p),("delivery",c.c_char_p)]
class Timing(c.Structure):
    _fields_=[("size",c.c_uint32),("reserved",c.c_uint32),("punctuation_pause_ms",c.c_double)]
class Audio(c.Structure):
    _fields_=[("samples",c.POINTER(c.c_float)),("sample_count",c.c_int64),("sample_rate",c.c_int32),("metadata_json",c.c_char_p)]
class Event(c.Structure):
    _fields_=[("type",c.c_int),("chunk_index",c.c_int32),("chunk_count",c.c_int32),("chunk_id",c.c_char_p),
              ("metadata_json",c.c_char_p),("samples",c.POINTER(c.c_float)),("sample_count",c.c_int64),("sample_rate",c.c_int32)]
Callback=c.CFUNCTYPE(c.c_int32,c.POINTER(Event),c.c_void_p)
plan=n.lib.scyllasband_plan_records_json
plan.argtypes=[c.c_void_p,c.POINTER(Record),c.c_uint32,c.c_int32,c.POINTER(c.c_void_p)]
render=n.lib.scyllasband_synthesize_records
render.argtypes=[c.c_void_p,c.POINTER(Record),c.c_uint32,c.c_void_p,c.POINTER(Timing),c.c_double,c.POINTER(Audio)]
stream=n.lib.scyllasband_synthesize_records_stream
stream.argtypes=[c.c_void_p,c.POINTER(Record),c.c_uint32,c.c_void_p,c.POINTER(Timing),c.c_double,Callback,c.c_void_p]
group_plan=n.lib.scyllasband_plan_group_json
group_plan.argtypes=[c.c_void_p,c.c_void_p,c.POINTER(c.c_void_p)]
group_render=n.lib.scyllasband_synthesize_group
group_render.argtypes=[c.c_void_p,c.c_void_p,c.POINTER(Timing),c.c_double,c.POINTER(Audio)]
group_stream=n.lib.scyllasband_synthesize_group_stream
group_stream.argtypes=[c.c_void_p,c.c_void_p,c.POINTER(Timing),c.c_double,Callback,c.c_void_p]
def encoded(value): return value.encode() if value is not None else None
def records(rows):
    return (Record*len(rows))(*(Record(*(encoded(r.get(k)) for k in ("text","voice","language","delivery"))) for r in rows))
def noise(index,seed,has_seed,dim,frames,pointer,user):
    values=np.random.default_rng(int(seed)).standard_normal((dim,frames)).astype(np.float32)
    c.memmove(pointer,values.ctypes.data,values.nbytes)
rows=[
    dict(text="Wait, are you sure? The clock is ticking.",voice="scylla"),
    dict(text="We should go now.\n\nI heard it too.",voice="scylla",language="en-US",delivery="energy=2"),
    dict(text="Yes, I know.",voice="ink"),
    dict(text="Bonjour, comment allez-vous?",voice="ink",language="fr"),
    dict(text="Très bien, merci.",voice="ink",language="fr",delivery="energy=2.2"),
    dict(text="...",voice="max"),
    dict(text="Goodbye.",voice="ink",language="fr",delivery="energy=2.2"),
]
n.open(a.bundle)
try:
    ref=ScyllasBandRuntime.from_bundle(a.bundle,backend=n.backend,threads=4)
    for normalize in (0,1):
        for case in (rows,rows[:2],[],[dict(text="...",voice="scylla")]):
            arr=records(case)
            out=c.c_void_p()
            n._check(plan(n.runtime,arr,len(arr),normalize,c.byref(out)),"plan records")
            try: actual=json.loads(c.string_at(out))
            finally: n.lib.scyllasband_string_free(out)
            expected=ref.plan_records(case,normalize=bool(normalize)).to_dict()
            assert actual==expected,(actual,expected)
    arr=records(rows)
    request=n._request("", "scylla",5,4,"heun")
    request.voice_id=None
    request.text=None
    timing=Timing(c.sizeof(Timing),0,260)
    cb=n.noise_type(noise)
    n.lib.scyllasband_test_set_noise(n.runtime,cb,None)
    def run(pause,expected=0,arr=arr):
        out=Audio()
        try:
            status=render(n.runtime,arr,len(arr),c.byref(request),c.byref(timing),pause,c.byref(out))
            assert status==expected,(status,n.error(),expected)
            if status:
                assert not out.samples and not out.metadata_json
                return
            return np.ctypeslib.as_array(out.samples,shape=(out.sample_count,)).copy(),json.loads(out.metadata_json)
        finally: n.lib.scyllasband_audio_free(c.byref(out))
    for invalid in (-1,60001,float("nan"),float("inf")): run(invalid,1)
    run(0,1,records([]))
    run(0,1,records([dict(text="hello",voice="missing")]))
    plain,plain_meta=run(0)
    for pause in (0,100.1,260):
        pcm,meta=run(pause)
        py=ref.render_records(rows,seed=5,steps=4,sampler="heun",punctuation_pause_ms=260,pause_ms=pause)
        assert pcm.tobytes()==py.audio.tobytes(),(pcm.size,py.audio.size,pause)
        offset=0
        previous=None
        transitions=0
        for item,expected in zip(meta["chunks"],py.metadata["chunks"],strict=True):
            assert item["chunk"]==expected["chunk"]
            assert item["phones"]==expected["phones"] and item["durations"]==expected["durations"]
            chain=item["chunk"]["chain_id"]
            boundary=previous is not None and previous!=chain
            transitions+=boundary
            silence=int(24000*pause/1000) if boundary else 0
            assert item["sample_start"]==offset and item["pause_samples"]==silence
            assert item["speech_sample_start"]==offset+silence
            assert not np.any(pcm[offset:offset+silence])
            offset+=silence+sum(item["durations"])*512
            assert item["sample_end"]==offset
            previous=chain
        assert transitions==4 and offset==pcm.size and pcm.size==plain.size+4*int(24*pause)
        assert meta["sample_count"]==pcm.size
        parts=[]
        types=[]
        @Callback
        def emit(ptr,_):
            e=ptr.contents
            types.append(e.type)
            if e.type==3: parts.append(c.string_at(e.samples,e.sample_count*4))
            return 0
        n._check(stream(n.runtime,arr,len(arr),c.byref(request),c.byref(timing),pause,emit,None),"stream records")
        assert b"".join(parts)==pcm.tobytes() and types[0]==1 and types[-1]==4
        print("pause",pause,"transitions",transitions,"targets",len(meta["chunks"]),"samples",pcm.size,flush=True)
    @Callback
    def stop(ptr,_): return int(ptr.contents.type==3)
    assert stream(n.runtime,arr,len(arr),c.byref(request),c.byref(timing),260,stop,None)==3
    recovered,_=run(0)
    assert recovered.tobytes()==plain.tobytes()
    print("record planning, exact PCM, sample offsets, streaming cancellation and recovery passed")
    for markup,voice,language,delivery in [
        ("[scylla] Wait. [ink:en_gb:energy=2.2] Yes. [fr] Bonjour.\r\n[scylla] Goodbye.",None,None,None),
        ("One. [es] Dos.\u2028Three. [::energy=3,range=expanded] Four.", "scylla",None,"neutral"),
        ("[scylla] [::energy=auto] Hello. [invalid tag] okay. [fr] Bonjour.",None,None,None),
        ("[ink] Hello.\n[scylla] Hi. [en] Bye.",None,None,None),
        ("   [scylla]   ",None,None,None),
        ("One. [[ink] Two. [bad label] Three. [fr] Bonjour.", "scylla",None,None),
        ("[" + "a"*100000 + "]",None,None,None)
    ]:
        q=n._request(markup,voice or "",5,4,"heun")
        q.voice_id=encoded(voice);q.language=encoded(language);q.delivery=encoded(delivery)
        out=c.c_void_p()
        n._check(group_plan(n.runtime,c.byref(q),c.byref(out)),"group plan")
        try: actual=json.loads(c.string_at(out))
        finally: n.lib.scyllasband_string_free(out)
        expected_rows=parse_group_lines(markup,default_voice=voice,default_language=language,default_delivery=delivery)
        assert actual==ref.plan_records(expected_rows).to_dict(),(markup,actual)
    markup="[scylla] Hello. [ink] Are you ready? [scylla] Goodbye."
    q=n._request(markup,"",5,4,"heun");q.voice_id=None
    out=Audio()
    try:
        n._check(group_render(n.runtime,c.byref(q),c.byref(timing),100.1,c.byref(out)),"group render")
        py=ref.render_records(parse_group_lines(markup,default_voice=None,default_language=None),seed=5,steps=4,
                              sampler="heun",punctuation_pause_ms=260,pause_ms=100.1)
        assert c.string_at(out.samples,out.sample_count*4)==py.audio.tobytes()
        parts=[]
        @Callback
        def emit_group(ptr,_):
            e=ptr.contents
            if e.type==3: parts.append(c.string_at(e.samples,e.sample_count*4))
            return 0
        n._check(group_stream(n.runtime,c.byref(q),c.byref(timing),100.1,emit_group,None),"group stream")
        assert b"".join(parts)==py.audio.tobytes()
    finally: n.lib.scyllasband_audio_free(c.byref(out))
    q=n._request("unlabeled text","",5,4,"heun");q.voice_id=None
    out=c.c_void_p()
    assert group_plan(n.runtime,c.byref(q),c.byref(out))==1 and not out.value
    print("group-speak markup planning and real audio parity passed")
    # Injected noise deliberately disables lookahead. Exercise the actual
    # native RNG and pipeline as a separate real-model qualification.
    n.lib.scyllasband_test_set_noise(n.runtime,n.noise_type(),None)
    pipeline=n.lib.scyllasband_runtime_set_pipeline
    pipeline.argtypes=[c.c_void_p,c.c_int32]
    baseline,_=run(100.1)
    status=pipeline(n.runtime,1)
    if status==1:
        print("native lookahead not supported on this platform")
    else:
        n._check(status,"enable pipeline")
        overlapped,_=run(100.1)
        assert baseline.tobytes()==overlapped.tobytes()
        assert stream(n.runtime,arr,len(arr),c.byref(request),c.byref(timing),260,stop,None)==3
        recovery,_=run(100.1)
        assert baseline.tobytes()==recovery.tobytes()
        n._check(pipeline(n.runtime,0),"disable pipeline")
        print("native seeded multi-record pipeline exact PCM and recovery passed")
finally:
    n.close()

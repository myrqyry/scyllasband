#!/usr/bin/env python3
"""Qualify opt-in native CPU pipeline through the public C ABI and benchmark warm paired requests.

Run on a Linux x86-64 LiteRT CPU build. The same runtime alternates sequential/pipelined
execution, verifies callback thread, event ordering, metadata (except timings), and exact PCM.
Do not run alongside other heavy qualification jobs when measuring latency.
"""
import argparse
from pathlib import Path
import ctypes as c
import hashlib,json,runpy,statistics,time,threading
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--library", required=True)
parser.add_argument("--bundle", required=True)
parser.add_argument("--threads", nargs="+", type=int, default=[2, 4])
parser.add_argument("--pairs", type=int, default=4)
args = parser.parse_args()
if args.pairs < 1 or any(t < 1 for t in args.threads):
    parser.error("pairs and threads must be positive")
m=runpy.run_path(str(Path(__file__).with_name("parity_harness.py")))
libpath=str(Path(args.library).resolve())
text="Hello. The clock is ticking. Did you hear what I said? There were children waiting by the old stone bridge at the edge of the forest, but nobody knew how long they would have to wait before the ferryman finally returned.\n\nThe rain stopped. The sun came out. We went home."
class Options(c.Structure):
    _fields_=[('bundle_dir',c.c_char_p),('threads',c.c_int32),('accelerator',c.c_int)]
class Event(c.Structure):
    _fields_=[('type',c.c_int),('chunk_index',c.c_int32),('chunk_count',c.c_int32),('chunk_id',c.c_char_p),('metadata_json',c.c_char_p),('samples',c.POINTER(c.c_float)),('sample_count',c.c_int64),('sample_rate',c.c_int32)]
Callback=c.CFUNCTYPE(c.c_int32,c.POINTER(Event),c.c_void_p)
def open_native(threads):
    n=m['Native'](libpath)
    n.lib.scyllasband_runtime_set_pipeline.argtypes=[c.c_void_p,c.c_int32]
    n.lib.scyllasband_runtime_set_pipeline.restype=c.c_int
    n.lib.scyllasband_synthesize_stream.argtypes=[c.c_void_p,c.c_void_p,Callback,c.c_void_p]
    n.lib.scyllasband_synthesize_stream.restype=c.c_int
    opt=Options(str(Path(args.bundle).resolve()).encode(),threads,0)
    r=c.c_void_p()
    n._check(n.lib.scyllasband_runtime_create(c.byref(opt),c.byref(r)),'create')
    n.runtime=r
    return n
def stream(n,pipeline,stop=False,voice='scylla',script=text):
    n._check(n.lib.scyllasband_runtime_set_pipeline(n.runtime,pipeline),'pipeline')
    request=n._request(script,voice,5,4,'heun')
    events=[]; pcm=[]; first=None; caller=threading.get_ident(); callback_errors=[]
    start=time.perf_counter()
    @Callback
    def emit(p,_):
        nonlocal first
        try:
            assert threading.get_ident()==caller
            e=p.contents
            meta = json.loads(e.metadata_json)
            if e.type in (3, 4):
                meta.pop("first_audio_ms", None)
                meta.pop("elapsed_ms", None)
            events.append((e.type,e.chunk_index,e.chunk_count,e.chunk_id,meta))
            if e.type==3:
                if first is None: first=(time.perf_counter()-start)*1000
                pcm.append(c.string_at(e.samples,e.sample_count*4))
                if stop: return 1
            return 0
        except Exception as exc:
            callback_errors.append(repr(exc))
            return 1
    status=n.lib.scyllasband_synthesize_stream(n.runtime,c.byref(request),emit,None)
    assert not callback_errors,callback_errors
    if stop:
        assert status==3 and events[-1][0]==3 and sum(e[0]==3 for e in events)==1,(status,events)
    else: n._check(status,'stream')
    return (events,b''.join(pcm),first,(time.perf_counter()-start)*1000)
for threads in args.threads:
    n=open_native(threads)
    try:
        assert n.lib.scyllasband_runtime_set_pipeline(None,1)==1
        assert n.lib.scyllasband_runtime_set_pipeline(n.runtime,2)==1
        # Cold pipeline first; same runtime sequential second. Warm both modes.
        a=stream(n,1); b=stream(n,0)
        assert a[:2]==b[:2] and len(a[1])>0
        assert sum(e[0]==3 for e in a[0])>=3
        # Actual C ABI cancellation and caller-thread delivery; verify a later request.
        stream(n,1,stop=True)
        assert stream(n,1)[:2]==a[:2]
        # One-shot synthesis also uses runtime setting.
        wav,meta=n.synthesize(text,'scylla',5,steps=4,sampler='heun')
        assert wav.tobytes()==a[1]
        times=[[],[]]; first=[[],[]]
        for pair in range(args.pairs):
            order = (0,1) if pair % 2 == 0 else (1,0)
            for mode in order:
                r=stream(n,mode)
                assert r[:2]==a[:2]
                first[mode].append(r[2]); times[mode].append(r[3])
        print(json.dumps(dict(threads=threads,targets=sum(e[0]==3 for e in a[0]),samples=len(a[1])//4,sha256=hashlib.sha256(a[1]).hexdigest(),total_ms=times,first_audio_ms=first,total_medians=[statistics.median(x) for x in times],first_medians=[statistics.median(x) for x in first])),flush=True)
    finally: n.close()

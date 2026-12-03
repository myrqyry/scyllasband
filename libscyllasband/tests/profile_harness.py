"""Actual native graph profiling, cold/warm/reset/disabled and PCM parity."""
import argparse
from scyllasband import NativeScyllasBandRuntime,SynthesisRequest
p=argparse.ArgumentParser()
p.add_argument("--library",required=True);p.add_argument("--bundle",required=True)
a=p.parse_args()
q=SynthesisRequest("Hello world. Are you ready? The clock is ticking.","scylla",seed=5,steps=4,sampler="heun")
with NativeScyllasBandRuntime.from_bundle(a.bundle,library=a.library,threads=2) as rt:
    assert rt.profile_snapshot()=={"enabled":False,"components":{}}
    rt.set_profiling(True)
    pcm=rt.synthesize(q).audio.tobytes()
    cold=rt.profile_snapshot()["components"]
    assert {"g2p","duration_predictor","vector_context_encoder"}<=set(cold)
    assert sum(x["opens"] for x in cold.values())>0
    assert all(x["runs"]>0 and x["run_ms"]>=0 and x["open_ms"]>=0 for x in cold.values())
    rt.set_profiling(True)
    assert rt.synthesize(q).audio.tobytes()==pcm
    warm=rt.profile_snapshot()["components"]
    assert sum(x["opens"] for x in warm.values())==0
    assert sum(x["runs"] for x in warm.values())<=sum(x["runs"] for x in cold.values())
    assert sum(x["runs"] for k,x in warm.items() if k.startswith("vector_estimator"))>0
    rt.set_pipeline(True)
    rt.set_profiling(True)
    assert rt.synthesize(q).audio.tobytes()==pcm
    assert sum(x["runs"] for k,x in rt.profile_snapshot()["components"].items() if k.startswith("vector_estimator"))==sum(x["runs"] for k,x in warm.items() if k.startswith("vector_estimator"))
    rt.set_profiling(False)
    assert rt.synthesize(q).audio.tobytes()==pcm
    assert rt.profile_snapshot()=={"enabled":False,"components":{}}
    print("Native profile exact PCM, cold/warm/reset and pipeline graph accounting passed",len(pcm)//4,"samples")

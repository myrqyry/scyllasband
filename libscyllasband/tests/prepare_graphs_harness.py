"""Real native graph preopening: explicit selection, no inference, PCM unchanged."""
import argparse
from scyllasband import NativeScyllasBandRuntime,SynthesisRequest
p=argparse.ArgumentParser()
p.add_argument("--library",required=True);p.add_argument("--bundle",required=True)
a=p.parse_args()
q=SynthesisRequest("Hello world. Are you ready? The clock is ticking.","scylla",seed=5,steps=4,sampler="heun")
with NativeScyllasBandRuntime.from_bundle(a.bundle,library=a.library,threads=2) as rt:
    rt.set_profiling(True)
    for names in ([],["g2p","nonexistent"],["g2p","g2p"]):
        try: rt.prepare_graphs(names)
        except ValueError: pass
        else: raise AssertionError("Invalid list accepted")
        assert rt.profile_snapshot()["components"]=={}
    selected=["g2p","duration_predictor","vector_context_encoder","vector_estimator_128","vocoder_128"]
    rt.prepare_graphs(selected)
    profile=rt.profile_snapshot()["components"]
    assert set(profile)==set(selected)
    assert all(x["opens"]==1 and x["runs"]==0 for x in profile.values())
    rt.prepare_graphs(selected)
    assert rt.profile_snapshot()["components"]==profile
    rt.set_profiling(True)
    audio=rt.synthesize(q).audio
    assert all(x["opens"]==0 for k,x in rt.profile_snapshot()["components"].items() if k in selected)
    assert any(x["opens"] for k,x in rt.profile_snapshot()["components"].items() if k not in selected)
with NativeScyllasBandRuntime.from_bundle(a.bundle,library=a.library,threads=2) as rt:
    assert rt.synthesize(q).audio.tobytes()==audio.tobytes()
print("Real selective graph preparation: validation, no graph invocations, reuse, exact PCM",audio.size,"samples")

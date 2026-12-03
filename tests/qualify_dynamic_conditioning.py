"""Real native dynamic inputs versus equivalent static speaker-table export."""
import argparse
from pathlib import Path
import tempfile,time,json
import numpy as np
from scyllasband.voice_blend import Blend,build_bundle
from scyllasband.dynamic_conditioning import DynamicPreview, payload
from scyllasband import NativeScyllasBandRuntime,SynthesisRequest
p=argparse.ArgumentParser()
p.add_argument("--bundle",required=True,type=Path)
p.add_argument("--library",required=True)
a=p.parse_args()
rows=[Blend("a-control","scylla","gwen",0),Blend("b-control","scylla","gwen",1),
      Blend("split","scylla","gwen",.5,identity=.25,prosody=.75,vocoder=.5),
      Blend("vocoder-only","scylla","gwen",0,vocoder=1)]
long_blend=Blend("long-hybrid","felix","kincade",.5,identity=.2,prosody=.7,vocoder=.4)
long_text="The train is waiting at the station. We have time to watch the lights across the city before we leave. I wonder what we will discover when we arrive. Tomorrow will be another adventure."
with tempfile.TemporaryDirectory(prefix="dynamic-qualification-") as tmp:
    root=Path(tmp)
    static=build_bundle(a.bundle,root/"static",[*rows,long_blend])
    expected={}
    with NativeScyllasBandRuntime.from_bundle(static,library=a.library,threads=2) as rt:
        for lang,text in (("en_us","Hello world. Are you ready?"),("fr","Bonjour, merci.")):
            for b in rows:
                q=SynthesisRequest(text,b.name,language=lang,steps=4,sampler="heun",seed=5)
                expected[lang,b.name]=rt.synthesize(q,alignment=True)
        long_q=SynthesisRequest(long_text,long_blend.name,language="en_us",steps=4,sampler="heun",seed=5)
        long_expected=rt.synthesize(long_q,alignment=True)
        assert len(long_expected.metadata["chunks"])>1
        try: rt.synthesize_conditioned(long_q,np.zeros(2562,np.float32))
        except ValueError: pass
        else: raise AssertionError("Ordinary bundle accepted preview payload")
    start=time.perf_counter()
    with DynamicPreview(a.bundle,a.library,root/"dynamic",threads=2) as preview:
        setup=(time.perf_counter()-start)*1000
        timings=[]
        for lang,text in (("en_us","Hello world. Are you ready?"),("fr","Bonjour, merci.")):
            for b in rows:
                preview.runtime.set_profiling(True)
                q=SynthesisRequest(text,b.a,language=lang,steps=4,sampler="heun",seed=5)
                start=time.perf_counter()
                r=preview.render(b,q,alignment=True)
                ms=(time.perf_counter()-start)*1000
                ref=expected[lang,b.name]
                assert r.audio.shape==ref.audio.shape,(lang,b.name,r.audio.shape,ref.audio.shape)
                assert [c["durations"] for c in r.metadata["chunks"]]==[c["durations"] for c in ref.metadata["chunks"]]
                err=float(np.max(np.abs(r.audio-ref.audio)))
                assert err<1e-5,(lang,b.name,err)
                profile=preview.runtime.profile_snapshot()["components"]
                timings.append(dict(lang=lang,voice=b.name,ms=ms,opens=sum(x["opens"] for x in profile.values()),max_error=err))
        assert all(x["opens"]==0 for x in timings[1:4])
        q=SynthesisRequest("Hello world. Are you ready?","scylla",language="en_us",steps=4,sampler="heun",seed=5)
        for invalid in (np.zeros(2561,np.float32),np.full(2562,np.nan,np.float32)):
            try: preview.runtime.synthesize_conditioned(q,invalid)
            except ValueError: pass
            else: raise AssertionError("Invalid payload accepted")
        # Native validation failure inside the actual scoped render must
        # also clear the borrowed payload before the next request.
        bad=SynthesisRequest("Hello.","nonexistent",language="en_us",seed=5)
        try: preview.runtime.synthesize_conditioned(bad,payload(preview.tables,rows[0],"en_us"))
        except ValueError: pass
        else: raise AssertionError("Invalid voice accepted")
        assert preview.render(rows[0],q).audio.tobytes()==expected["en_us","a-control"].audio.tobytes()
        try: preview.runtime.synthesize(q)
        except (RuntimeError,ValueError): pass
        else: raise AssertionError("Missing dynamic inputs accepted")
        preview.runtime.set_pipeline(True)
        long_dynamic=preview.render(long_blend,SynthesisRequest(long_text,long_blend.a,language="en_us",steps=4,sampler="heun",seed=5),alignment=True)
        assert long_dynamic.audio.tobytes()==long_expected.audio.tobytes()
        assert [c["durations"] for c in long_dynamic.metadata["chunks"]]==[c["durations"] for c in long_expected.metadata["chunks"]]
        print(json.dumps(dict(setup_ms=setup,requests=timings,long_samples=int(long_dynamic.audio.size),long_targets=len(long_dynamic.metadata["chunks"])),indent=2))
print("Dynamic native model reuses graph sessions, parity with static exports and missing-payload rejection passed.")

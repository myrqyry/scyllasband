"""Real graph and PCM checks for independent speaker-conditioning ratios."""
import argparse
import tempfile
from pathlib import Path
import json
import numpy as np
from scyllasband.voice_blend import Blend,build_bundle
from scyllasband.voice_studio import audition,PreviewSpec
from scyllasband import NativeScyllasBandRuntime,SynthesisRequest

p=argparse.ArgumentParser()
p.add_argument("--bundle",required=True);p.add_argument("--library",required=True)
p.add_argument("--audition",required=True,type=Path)
a=p.parse_args()
rows=[Blend("linked","scylla","gwen",.5),
      Blend("same","scylla","gwen",.1,identity=.5,prosody=.5,vocoder=.5),
      Blend("all-a","scylla","gwen",.5,identity=0,prosody=0,vocoder=0),
      Blend("all-b","scylla","gwen",.5,identity=1,prosody=1,vocoder=1),
      Blend("identity-b","scylla","gwen",0,identity=1),
      Blend("prosody-b","scylla","gwen",0,prosody=1),
      Blend("vocoder-b","scylla","gwen",0,vocoder=1)]
with tempfile.TemporaryDirectory(prefix="scylla-split-") as tmp:
    model=build_bundle(a.bundle,Path(tmp)/"litert",rows)
    with NativeScyllasBandRuntime.from_bundle(model,library=a.library,threads=2) as rt:
        for text,lang in (("Hello world. Are you ready?","en_us"),("Bonjour, merci.","fr")):
            results={}
            for voice in ["scylla","gwen"]+[r.name for r in rows]:
                r=rt.synthesize(SynthesisRequest(text,voice,language=lang,seed=5,steps=4,sampler="heun"),alignment=True)
                assert np.isfinite(r.audio).all() and np.max(np.abs(r.audio))>.01
                results[voice]=r
            for x,y in (("linked","same"),("all-a","scylla"),("all-b","gwen")):
                assert results[x].audio.tobytes()==results[y].audio.tobytes(),(lang,x,y)
            for v in ("identity-b","prosody-b","vocoder-b"):
                assert results[v].audio.tobytes()!=results["scylla"].audio.tobytes(),v
            assert results["vocoder-b"].audio.shape==results["scylla"].audio.shape
            assert [c["durations"] for c in results["vocoder-b"].metadata["chunks"]]==[c["durations"] for c in results["scylla"].metadata["chunks"]]
            print(lang, {v:r.audio.size for v,r in results.items()},flush=True)
    provenance=json.loads((model/"voice_blends.json").read_text())
    assert provenance["schema"]==2 and provenance["blends"][-1]["vocoder"]==1
audition(a.bundle,a.library,a.audition,rows[4:],PreviewSpec("Hello there. I have something wonderful to tell you.","en_us"))
print("Independent conditioning: exact linked and parent endpoints; all 3 axes change PCM; vocoder-only preserves phone durations; real audition gallery ready.")

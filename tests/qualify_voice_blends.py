"""Real-model qualification for the experimental, pinned v2 blend builder."""
import argparse
from pathlib import Path
import json
import hashlib
import wave
import numpy as np
from scyllasband import NativeScyllasBandRuntime, SynthesisRequest
from scyllasband.voice_blend import build_bundle, Blend

p=argparse.ArgumentParser()
p.add_argument("--bundle",required=True,type=Path)
p.add_argument("--output",required=True,type=Path)
p.add_argument("--library",required=True)
p.add_argument("--audition",required=True,type=Path)
a=p.parse_args()
blends=[Blend("scylla-control","scylla","gwen",0),
        Blend("gwen-control","scylla","gwen",1),
        Blend("silk","scylla","gwen",.5),
        Blend("ember","scylla","poppy",.35),
        Blend("dusk","felix","kincade",.5)]
build_bundle(a.bundle,a.output,blends)
a.audition.mkdir(parents=True,exist_ok=True)
def render(rt,v,text,lang):
    q=SynthesisRequest(text,v,language=lang,seed=5,steps=4,sampler="heun")
    r=rt.synthesize(q,alignment=True)
    assert r.audio.ndim==1 and np.isfinite(r.audio).all() and np.max(np.abs(r.audio))>.01
    assert r.metadata["sample_count"]==r.audio.size
    return r.audio
text="Hello there. I have something wonderful to tell you."
reference={}
with NativeScyllasBandRuntime.from_bundle(a.bundle,library=a.library,threads=2) as rt:
    for v in rt.available_voices():
        reference[v]=render(rt,v,text,None)
    reference["scylla-fr"]=render(rt,"scylla","Bonjour, merci.","fr")
    reference["gwen-fr"]=render(rt,"gwen","Bonjour, merci.","fr")
with NativeScyllasBandRuntime.from_bundle(a.output,library=a.library,threads=2) as rt:
    assert len(rt.available_voices())==19
    for v in sorted(set(reference)-{"scylla-fr","gwen-fr"}):
        assert render(rt,v,text,None).tobytes()==reference[v].tobytes(),v
    for v,parent in (("scylla-control","scylla"),("gwen-control","gwen")):
        assert render(rt,v,text,None).tobytes()==reference[parent].tobytes(),v
        assert render(rt,v,"Bonjour, merci.","fr").tobytes()==reference[parent+"-fr"].tobytes(),v
    records=[]
    for b in blends[2:]:
        audio=render(rt,b.name,text,None)
        assert audio.tobytes() not in (reference[b.a].tobytes(),reference[b.b].tobytes())
        assert render(rt,b.name,text,None).tobytes()==audio.tobytes()
        fr=render(rt,b.name,"Bonjour, merci.","fr")
        for lang,pcm in (("en",audio),("fr",fr)):
            with wave.open(str(a.audition/f"{b.name}-{lang}.wav"),"wb") as f:
                f.setparams((1,2,24000,0,"NONE","not compressed"))
                f.writeframes(np.rint(np.clip(pcm,-1,1)*32767).astype("<i2").tobytes())
            records.append(dict(voice=b.name,language=lang,samples=int(pcm.size),peak=float(np.max(np.abs(pcm))),sha256=hashlib.sha256(pcm.tobytes()).hexdigest()))
    print(json.dumps(records,indent=2))
print("All fourteen original voices unchanged; two endpoint controls exact in English/French; three distinct experimental voices render deterministically.")

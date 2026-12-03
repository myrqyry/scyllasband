"""Repeated and novel text corpus, with exact PCM and graph counts."""
import argparse
import json
import statistics
import time
from scyllasband import NativeScyllasBandRuntime
from scyllasband.diagnostics import measure

CORPUS = [
    ("scylla","en_us","The clock is ticking. We should leave now."),
    ("scylla","en_us","A different road leads to the village."),
    ("scylla","en_us","The train is waiting at the station."),
    ("scylla","en_us","Look at the lights. We should leave now."),
    ("ink","fr","Bonjour, merci. Nous sommes prêts."),
    ("scylla","vi","Xin chào. Bạn khỏe không?"),
    ("scylla","en_us","The lights of the city shine at night."),
    ("scylla","en_us","Did you leave the keys at the station?"),
    ("scylla","en_us","Hello world. Are you ready? The clock is ticking."),
    ("scylla","en_us","We can talk about it tomorrow."),
    ("ink","fr","Le train arrive. Bonjour, merci."),
    ("scylla","en_us","The old radio still works at night."),
]

def run(args):
    with NativeScyllasBandRuntime.from_bundle(args.bundle,library=args.library,threads=2) as runtime:
        preopen=None
        if args.preopen:
            runtime.set_profiling(True)
            start=time.perf_counter()
            runtime.prepare_graphs(args.preopen.split(","))
            preopen={"ms":(time.perf_counter()-start)*1000,"graphs":runtime.profile_snapshot()["components"]}
        phases={}
        for phase in ("novel","repeat"):
            rows=[]
            for voice,language,text in CORPUS:
                runtime.set_profiling(True)
                result=measure(runtime,[dict(voice=voice,language=language,text=text)],dict(seed=5,steps=4,sampler="heun"))
                result["graphs"]=runtime.profile_snapshot()["components"]
                rows.append(result)
            phases[phase]=rows
        assert [x["pcm_sha256"] for x in phases["novel"]]==[x["pcm_sha256"] for x in phases["repeat"]]
        return {"schema":1,"preopen":preopen,"phases":phases}

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--library",required=True);p.add_argument("--bundle",required=True)
    p.add_argument("--preopen")
    print(json.dumps(run(p.parse_args()),indent=2,allow_nan=False))

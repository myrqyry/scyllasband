"""Local voice design projects, A/B auditions and interpolation sweeps.

No server, network, model download, or changes to the active speech bundle.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, replace
import html
import json
import math
from pathlib import Path
import re
import tempfile
import wave

import numpy as np

from .voice_blend import Blend, Mixture, parents_of, parent_weights, validate_parents, recipe_schema, VOICES, MANIFEST_SHA, AXES, _sha, build_bundle, blend_record, conditioning_weight

from .voice_style import VoiceStyle, apply_style, load_style


def common_languages(voices, a, b):
    if a not in voices or b not in voices or a == b:
        raise ValueError("Select two distinct original speakers")
    return [lang for lang in voices[a]["languages"] if lang in voices[b]["languages"]]


def mixture_languages(voices,blend):
    validate_parents(blend)
    parents=parents_of(blend)
    return [v for v in voices[parents[0]]["languages"] if all(v in voices[p]["languages"] for p in parents)]


def discover_voices(voices,language,*,count=6,parent_count=3,seed=5,alpha=1):
    if type(count) is not int or not 1<=count<=12 or type(parent_count) is not int or not 2<=parent_count<=4:
        raise ValueError("Use 1–12 candidates with 2–4 parents")
    if type(seed) is not int or not 0<=seed<2**32 or alpha not in (.25,1,4) or isinstance(alpha,bool):
        raise ValueError("Invalid discovery seed or concentration")
    eligible=[v for v in VOICES if v in voices and language in voices[v]["languages"]]
    if len(eligible)<parent_count:
        raise ValueError("Too few compatible trained voices")
    rng=np.random.Generator(np.random.PCG64(seed))
    designs=[]
    for i in range(count):
        parents=tuple(sorted(rng.choice(eligible,parent_count,replace=False).tolist(),key=VOICES.index))
        weights=tuple(rng.dirichlet([alpha]*parent_count).tolist())
        designs.append(Mixture(f"discover-{seed}-{i+1:02}",parents,weights))
    return list(DesignBook(designs).blends)


def check_blend(b):
    if (not isinstance(b.name,str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,39}",b.name)
            or b.name in VOICES):
        raise ValueError("Use a new voice ID (lowercase letters, digits, _ or -)")
    validate_parents(b)


class DesignBook:
    """Small portable recipe file; never contains audio or model weights."""
    def __init__(self, blends=()):
        self.blends=tuple(blends)
        if len(self.blends)>32:
            raise ValueError("At most 32 custom voices per export")
        seen=set()
        for blend in self.blends:
            check_blend(blend)
            if blend.name in seen:
                raise ValueError("Duplicate voice ID")
            seen.add(blend.name)

    @classmethod
    def load(cls,path):
        path=Path(path)
        if path.stat().st_size>65536:
            raise ValueError("Recipe file is too large")
        try:
            doc=json.loads(path.read_text(encoding="utf-8"))
            if set(doc)!={"schema","blends"} or doc["schema"] not in (1,2,3) or not isinstance(doc["blends"],list):
                raise ValueError("Unsupported recipe format")
            if doc["schema"] == 1 and any(set(row)!={"name","a","b","weight"} for row in doc["blends"]):
                raise ValueError("Invalid legacy recipe")
            return cls(Mixture(**row) if doc["schema"]==3 and "parents" in row else Blend(**row) for row in doc["blends"])
        except (TypeError,KeyError,AttributeError) as exc:
            raise ValueError("Invalid recipe file") from exc

    def save(self,path):
        # Publish an entirely written file using an exclusive hardlink.
        # An existing user project is never overwritten.
        path=Path(path)
        with tempfile.TemporaryDirectory(prefix=".scylla-recipe-",dir=path.parent) as tmp:
            staged=Path(tmp)/"recipe.json"
            rows=[blend_record(b) for b in self.blends]
            schema=recipe_schema(self.blends)
            staged.write_text(json.dumps({"schema":schema,"blends":rows},indent=2)+"\n",encoding="utf-8")
            import os
            os.link(staged,path)


def sweep(name,a,b,count=5,*,design=None,axis="linked"):
    if type(count) is not int or not 3<=count<=9:
        raise ValueError("Use 3–9 sweep points")
    if axis not in ("linked",*AXES):
        raise ValueError("Unknown sweep axis")
    design=design or Blend(name,a,b,.5)
    if (design.a,design.b)!=(a,b):
        raise ValueError("Sweep parents differ from design")
    if axis=="linked":
        rows=[Blend(f"{name}-{i:02}",a,b,i/(count-1)) for i in range(count)]
    else:
        rows=[replace(design,name=f"{name}-{i:02}",**{axis:i/(count-1)}) for i in range(count)]
    return list(DesignBook(rows).blends)


def describe_blend(b):
    if isinstance(b,Mixture):
        def describe(axis):
            return " / ".join(f"{v} {w*100:.1f}%" for v,w in zip(b.parents,parent_weights(b,axis)))
        if all(getattr(b,axis) is None for axis in AXES):
            return describe("identity")
        return " · ".join(f"{axis}: {describe(axis)}" for axis in AXES)
    if all(getattr(b,axis) is None for axis in AXES):
        return f"{b.a} {(1-b.weight)*100:.1f}% · {b.b} {b.weight*100:.1f}%"
    return f"{b.a} / {b.b} · B: " + " · ".join(f"{axis} {conditioning_weight(b,axis)*100:g}%" for axis in AXES)


@dataclass(frozen=True)
class PreviewSpec:
    text: str
    language: str
    seed: int=5
    steps: int=4
    speed: float=1.0
    style: VoiceStyle=VoiceStyle()

    def validate(self, languages):
        if not isinstance(self.style,VoiceStyle):raise ValueError("Invalid audition style")
        if not isinstance(self.text,str) or not self.text.strip() or len(self.text)>500 or "\0" in self.text:
            raise ValueError("Enter 1–500 characters of speech")
        if self.language not in languages:
            raise ValueError("Language must be shared by the parents")
        if type(self.seed) is not int or not 0<=self.seed<=2**32-1:
            raise ValueError("Seed must be a uint32")
        if type(self.steps) is not int or not 1<=self.steps<=16:
            raise ValueError("Use 1–16 Heun steps")
        if not math.isfinite(self.speed) or not .5<=self.speed<=2:
            raise ValueError("Speed must be 0.5–2")


def source_voices(bundle):
    path=Path(bundle)/"manifest.json"
    if _sha(path)!=MANIFEST_SHA:
        raise ValueError("Voice Studio requires the qualified 14-voice v2-20261020 LiteRT source")
    return {v["id"]:v for v in json.loads(path.read_text())["voices"]}


def _write_wav(path,audio,rate):
    if rate!=24000 or audio.ndim!=1 or not audio.size or not np.isfinite(audio).all():
        raise RuntimeError("Invalid generated audio")
    with wave.open(str(path),"wb") as f:
        f.setparams((1,2,rate,0,"NONE","not compressed"))
        f.writeframes(np.rint(np.clip(audio,-1,1)*32767).astype("<i2").tobytes())


def render_preview_clip(preview,blend,spec,path,*,cache=None):
    from .runtime import SynthesisRequest
    from .studio_preview import clip_key
    check_blend(blend)
    spec.validate(mixture_languages(preview.voices,blend))
    key=clip_key(spec,blend)
    data=cache.get(key) if cache is not None else None
    if data is not None:
        Path(path).write_bytes(data)
        return False
    request=SynthesisRequest(spec.text,blend.a,language=spec.language,seed=spec.seed,
                             steps=spec.steps,sampler="heun",speed=spec.speed,delivery=spec.style.delivery())
    result=preview.render(blend,request)
    _write_wav(path,apply_style(result.audio,result.sample_rate,spec.style),result.sample_rate)
    if cache is not None:
        cache.put(key,Path(path).read_bytes())
    return True


def _gallery(path, blends, spec, clips, metrics=None):
    def card(voice,description):
        m=(metrics or {}).get(voice)
        summary=""
        if m:
            pitch=f'{m["pitch_hz"]:.0f} Hz' if m["pitch_hz"] is not None else "unavailable"
            centroid=f'{m["centroid_hz"]:.0f} Hz' if m["centroid_hz"] is not None else "unavailable"
            summary=f'<p><small>Estimated pitch: {pitch} · spectral centroid: {centroid} · {m["duration_s"]:.2f} s · voiced frames: {m["voiced_fraction"]:.0%}</small></p>'
        return (f'<article><h2>{html.escape(voice)}</h2><p>{html.escape(description)}</p>'
                +summary+f'<audio controls preload="none" src="{voice}.wav"></audio></article>')
    desc={b.name:describe_blend(b) for b in blends}
    style_note=html.escape(", ".join(f"{k}={v:g}" for k,v in asdict(spec.style).items()))
    cards="".join(card(v,desc.get(v,"Original trained voice")) for v in clips)
    path.write_text("""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Scylla Voice Studio</title>
<style>body{background:#181b20;color:#e7e9ee;font:16px system-ui,sans-serif;max-width:1000px;margin:36px auto;padding:0 20px}h1{font-size:32px}h2{font-size:18px;margin:0}p{line-height:1.5;color:#b7c0d0}section{display:grid;grid-template-columns:repeat(auto-fit,minmax(270px,1fr));gap:14px}article{background:#242932;padding:18px;border:1px solid #394151;border-radius:14px}audio{width:100%}small{color:#b7c0d0}</style>
<h1>Scylla Voice Studio</h1>"""+f"<p>{html.escape(spec.text)}</p><p><small>{html.escape(spec.language)} · seed {spec.seed} · {spec.steps} Heun steps · speed {spec.speed:g}</small></p><p><small>Audition style: {style_note}. Audio effects are not embedded in exported models.</small></p><section>"+cards+"</section><p>Experimental speaker conditioning blends; compare the original parent voices before choosing a design. Acoustic estimates describe these recordings, not voice quality. No network or autoplay.</p></html>",encoding="utf-8")


def audition(bundle, library, output, blends, spec, *, threads=2, preview=None, cache=None, contrast=False):
    """Render all candidates and their parent voices in one temporary runtime.

    With an explicit DynamicPreview, reuse its graphs instead of exporting
    a temporary static bundle. The finished gallery is published only
    after all synthesis succeeds.
    """
    from .native import NativeScyllasBandRuntime
    from .runtime import SynthesisRequest
    bundle,output=Path(bundle).resolve(strict=True),Path(output).resolve()
    if output.exists() or bundle in output.parents or output in bundle.parents:
        raise ValueError("Choose a new audition directory outside the source bundle")
    if preview is not None and (preview.source != bundle or preview.library != Path(library).resolve(strict=True)):
        raise ValueError("Preview source/library does not match audition")
    book=DesignBook(blends)
    if not book.blends:
        raise ValueError("Select at least one design")
    voices=source_voices(bundle)
    parents=[]
    for b in book.blends:
        spec.validate(mixture_languages(voices,b))
        for v in parents_of(b):
            if v not in parents: parents.append(v)
    output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".scylla-audition-",dir=output.parent) as tmp:
        root=Path(tmp)
        staged=root/"audition";staged.mkdir()
        clips=parents+[b.name for b in book.blends]
        # A / candidate(s) / B in the comparison gallery when a single
        # parent pair is used, including sweeps.
        if len(parents)==2 and all(parents_of(b)==tuple(parents) for b in book.blends):
            clips=[parents[0],*[b.name for b in book.blends],parents[1]]
        def request(voice):
            return SynthesisRequest(spec.text,voice,language=spec.language,seed=spec.seed,
                                    steps=spec.steps,sampler="heun",speed=spec.speed,delivery=spec.style.delivery())
        if preview is None:
            model=build_bundle(bundle,root/"model",book.blends)
            with NativeScyllasBandRuntime.from_bundle(model,library=library,threads=threads) as rt:
                for voice in clips:
                    result=rt.synthesize(request(voice))
                    _write_wav(staged/(voice+".wav"),apply_style(result.audio,result.sample_rate,spec.style),result.sample_rate)
        else:
            designs={b.name:b for b in book.blends}
            for voice in clips:
                b=designs.get(voice)
                if b is None:
                    pair=next(b for b in book.blends if voice in parents_of(b))
                    ps=parents_of(pair)
                    b=Mixture("preview-parent",ps,tuple(float(v==voice) for v in ps))
                render_preview_clip(preview,b,spec,staged/(voice+".wav"),cache=cache)
        book.save(staged/"design.json")
        (staged/"preview.json").write_text(json.dumps(asdict(spec),indent=2)+"\n",encoding="utf-8")
        from .voice_explorer import measure_wav, contrast_order
        metrics={v:measure_wav(staged/(v+".wav")) for v in clips}
        candidates=contrast_order({b.name:metrics[b.name] for b in book.blends}) if contrast else [b.name for b in book.blends]
        if contrast:
            clips=candidates+parents
        (staged/"acoustics.json").write_text(json.dumps({
            "schema":1,"method":"pcm16-descriptors-v1","contrast_order":contrast,
            "candidate_order":candidates,"clip_order":clips,"clips":metrics
        },indent=2,allow_nan=False)+"\n",encoding="utf-8")
        _gallery(staged/"index.html",book.blends,spec,clips,metrics)
        if output.exists():
            raise FileExistsError(output)
        staged.rename(output)
    return output


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bundle",type=Path,required=True)
    p.add_argument("--library",type=Path,required=True)
    p.add_argument("--threads",type=int,default=2)
    sub=p.add_subparsers(dest="command",required=True)
    sub.add_parser("gui",help="open offline voice designer")
    for name in ("audition","export"):
        q=sub.add_parser(name)
        q.add_argument("--recipe",type=Path,required=True)
        q.add_argument("--output",type=Path,required=True)
        if name=="audition":
            q.add_argument("--text",default="Hello there. I have something wonderful to tell you.")
            q.add_argument("--language",default="en_us")
            q.add_argument("--seed",type=int,default=5)
            q.add_argument("--steps",type=int,default=4)
            q.add_argument("--speed",type=float,default=1.)
            q.add_argument("--style",type=Path,help="Optional saved audition style JSON")
    a=p.parse_args(argv)
    try:
        if a.command=="gui":
            from .voice_studio_gui import launch
            launch(a.bundle,a.library,a.threads)
        else:
            book=DesignBook.load(a.recipe)
            if a.command=="export":
                print(build_bundle(a.bundle,a.output,book.blends))
            else:
                print(audition(a.bundle,a.library,a.output,book.blends,PreviewSpec(a.text,a.language,a.seed,a.steps,a.speed,load_style(a.style) if a.style else VoiceStyle()),threads=a.threads))
    except (OSError,ValueError,RuntimeError,ImportError) as exc:
        p.error(str(exc))


if __name__=="__main__":
    main()

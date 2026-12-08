"""Portable voice design recipes and deterministic discovery for v4.
The full interactive studio is not part of this port.
"""
from __future__ import annotations
from dataclasses import replace
import json
from pathlib import Path
import re
import tempfile
import numpy as np
from .voice_blend import Blend, Mixture, parents_of, parent_weights, validate_parents, recipe_schema, VOICES, AXES, blend_record, conditioning_weight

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

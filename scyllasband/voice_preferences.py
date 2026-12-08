"""Portable explicit feedback and preference-guided conditioning search.

No audio, text, identity classifier or model weights in a profile.
Distances are between recipe vectors, not learned perceptual distances.
"""
from __future__ import annotations
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import tempfile

import numpy as np

from .voice_blend import Blend, Mixture, AXES, VOICES, LANGUAGES, MANIFEST_SHA, blend_record, parents_of, parent_weights
from .voice_studio import check_blend, discover_voices, mixture_languages


def design_key(blend):
    check_blend(blend)
    ps=parents_of(blend)
    return tuple(round(float(dict(zip(ps,parent_weights(blend,axis))).get(v,0)),12)
                 for axis in AXES for v in VOICES)


@dataclass(frozen=True)
class Feedback:
    blend: Blend | Mixture
    locale: str
    value: int


class PreferenceProfile:
    MAX_ENTRIES=256
    def __init__(self):
        self._entries={}

    @property
    def entries(self):
        return tuple(self._entries.values())

    def rate(self,blend,locale,value):
        if locale not in LANGUAGES or type(value) is not int or value not in (-1,0,1):
            raise ValueError("Feedback must be like, reject or clear for a known locale")
        key=(locale,design_key(blend))
        if value==0:
            self._entries.pop(key,None)
        else:
            if key not in self._entries and len(self._entries)>=self.MAX_ENTRIES:
                raise ValueError("Profile full; clear existing ratings or start a new profile")
            self._entries[key]=Feedback(blend,locale,value)

    def rating(self,blend,locale):
        entry=self._entries.get((locale,design_key(blend)))
        return entry.value if entry else 0

    def save(self,path):
        path=Path(path)
        rows=[dict(blend=blend_record(e.blend),locale=e.locale,value=e.value) for e in self.entries]
        with tempfile.TemporaryDirectory(prefix=".voice-profile-",dir=path.parent) as tmp:
            stage=Path(tmp)/"profile.json"
            stage.write_text(json.dumps(dict(schema=1,source_manifest=MANIFEST_SHA,feedback=rows),
                                         indent=2,allow_nan=False)+"\n",encoding="utf-8")
            os.link(stage,path)  # Exclusive publication, never overwrite another profile.

    @classmethod
    def load(cls,path):
        path=Path(path)
        if path.stat().st_size>1024*1024:raise ValueError("Profile too large")
        doc=json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(doc,dict) or set(doc)!={"schema","source_manifest","feedback"} or doc["schema"]!=1 or doc["source_manifest"]!=MANIFEST_SHA or not isinstance(doc["feedback"],list) or len(doc["feedback"])>cls.MAX_ENTRIES:
            raise ValueError("Unsupported preference profile")
        result=cls()
        for row in doc["feedback"]:
            try:
                if set(row)!={"blend","locale","value"} or row["value"]==0:raise ValueError("Invalid saved feedback")
                raw=row["blend"]
                b=Mixture(**raw) if "parents" in raw else Blend(**raw)
                if result.rating(b,row["locale"]):raise ValueError("Duplicate feedback")
                result.rate(b,row["locale"],row["value"])
            except (TypeError,KeyError,AttributeError) as exc:raise ValueError("Invalid preference profile") from exc
        return result


def preference_score(profile,blend,locale):
    """Signed radial similarity with a neutral prior; not a quality score."""
    x=np.asarray(design_key(blend))
    total=0.;mass=1.
    for entry in profile.entries:
        if entry.locale!=locale:continue
        delta=x-np.asarray(design_key(entry.blend))
        # Mean squared distance across the three conditioning groups.
        kernel=math.exp(-float(delta@delta)/(3*.25))
        total+=entry.value*kernel
        mass+=kernel
    return total/mass


def guided_discovery(voices,locale,profile,*,count=6,parent_count=3,seed=5,alpha=1):
    """Preserve a seeded exploration quota and select other candidates by feedback."""
    baseline=discover_voices(voices,locale,count=count,parent_count=parent_count,seed=seed,alpha=alpha)
    relevant=[e for e in profile.entries if e.locale==locale and locale in mixture_languages(voices,e.blend)]
    if not relevant:return baseline
    # Fixed, bounded recipe-only proposal pool. No candidate inference here.
    rng=np.random.Generator(np.random.PCG64(seed))
    candidates=list(baseline)
    for _ in range(8):
        candidates.extend(discover_voices(voices,locale,count=12,parent_count=parent_count,
                                           seed=int(rng.integers(0,2**32)),alpha=alpha))
    used=set();pool=[]
    for b in candidates:
        k=design_key(b)
        if k in used or profile.rating(b,locale)!=0:continue
        used.add(k);pool.append(b)
    if len(pool)<count:raise ValueError("Not enough unrated distinct candidates; try a different seed")
    # Reserve at least one unranked exploratory sample; do not hard-exclude
    # any trained parent simply because one mixture was disliked.
    n_explore=max(1,count//3)
    exploration=pool[:n_explore]
    # Use only compatible same-locale feedback for the actual search.
    local=PreferenceProfile()
    for e in relevant:local.rate(e.blend,e.locale,e.value)
    ranked=sorted(pool[n_explore:],key=lambda b:-preference_score(local,b,locale))
    selected=ranked[:count-n_explore]+exploration
    from dataclasses import replace
    return [replace(b,name=f"guided-{seed}-{i+1:02}") for i,b in enumerate(selected)]

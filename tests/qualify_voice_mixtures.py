"""Exercise multi-parent static export, dynamic inference and the Tk designer."""
import argparse
import tempfile
import time
from pathlib import Path
import tkinter as tk
import numpy as np
from scyllasband.voice_blend import Blend, Mixture, build_bundle
from scyllasband.dynamic_conditioning import DynamicPreview
from scyllasband.voice_studio import DesignBook, discover_voices
from scyllasband.voice_studio_gui import Studio
from scyllasband.mixture_gui import MixtureEditor, DiscoveryEditor, VariationEditor
from scyllasband.voice_explorer import measure_wav, contrast_order, variations
import json
from scyllasband import NativeScyllasBandRuntime, SynthesisRequest

p=argparse.ArgumentParser()
p.add_argument("--bundle",required=True);p.add_argument("--library",required=True)
a=p.parse_args()
parents=("scylla","gwen","poppy")
rows=[Mixture("trio",parents,(.2,.3,.5)),
      Mixture("quad",(*parents,"felix"),(.1,.2,.3,.4),identity=(.4,.3,.2,.1),prosody=(0,1,0,0),vocoder=(.25,.25,.25,.25)),
      Mixture("endpoint",parents,(0,1,0)),
      Mixture("pair-alias",parents,(.6,.4,0)),
      Blend("legacy","scylla","gwen",.4)]
with tempfile.TemporaryDirectory(prefix="mixture-qualification-") as tmp:
    root=Path(tmp);model=build_bundle(a.bundle,root/"static",rows)
    expected={}
    with NativeScyllasBandRuntime.from_bundle(model,library=a.library,threads=2) as rt:
        assert len(rt.available_voices())==19
        for lang,phrase in (("en_us","Hello world. Are you ready?"),("fr","Bonjour, merci.")):
            for v in ("scylla","gwen","poppy","felix",*(b.name for b in rows)):
                r=rt.synthesize(SynthesisRequest(phrase,v,language=lang,seed=5,steps=4,sampler="heun"),alignment=True)
                assert np.isfinite(r.audio).all() and np.max(np.abs(r.audio))>.01
                expected[lang,v]=r
            for left,right in (("endpoint","gwen"),("pair-alias","legacy")):
                assert expected[lang,left].audio.tobytes()==expected[lang,right].audio.tobytes()
            for v in ("trio","quad"):
                assert all(expected[lang,v].audio.tobytes()!=expected[lang,p].audio.tobytes() for p in parents)
    with DynamicPreview(a.bundle,a.library,root/"preview",threads=2) as preview:
        for lang,phrase in (("en_us","Hello world. Are you ready?"),("fr","Bonjour, merci.")):
            for b in rows:
                r=preview.render(b,SynthesisRequest(phrase,b.a,language=lang,seed=5,steps=4,sampler="heun"),alignment=True)
                assert r.audio.tobytes()==expected[lang,b.name].audio.tobytes(),(lang,b.name)
                assert [c["durations"] for c in r.metadata["chunks"]]==[c["durations"] for c in expected[lang,b.name].metadata["chunks"]]
            print(lang,{b.name:int(expected[lang,b.name].audio.size) for b in rows},flush=True)
    print("Five static/dynamic designs, two languages, exact PCM and duration parity; one-hot and legacy pair exact",flush=True)
    # Real GUI controller and dialogs, no unexpected audio playback.
    win=tk.Tk();studio=Studio(win,a.bundle,a.library,2)
    def finish():
        deadline=time.monotonic()+120
        while studio.future is not None:
            win.update();time.sleep(.03)
            assert time.monotonic()<deadline
        win.update()
        assert not studio.status.get().startswith("Operation failed"),studio.status.get()
    try:
        win.update()
        editor=MixtureEditor(win,studio.voices,rows[1])
        assert editor.design()==rows[1]
        editor.accept("save")
        studio.store_design(editor.result[1])
        assert studio.book.blends==(rows[1],)
        discover=DiscoveryEditor(win,studio.voices,"en_us")
        discover.count.set("3");discover.seed.set("13");discover.parents.set("3")
        discover.accept()
        locale,designs=discover.result
        assert designs==discover_voices(studio.voices,locale,count=3,parent_count=3,seed=13)
        studio.text.delete("1.0","end");studio.text.insert("1.0","Hello world.")
        win.update()
        studio.generate_designs(designs,studio.spec_for_locale(locale),contrast=True);finish()
        report=json.loads((studio.last_gallery/"acoustics.json").read_text())
        assert report["contrast_order"] is True
        assert report["candidate_order"]==contrast_order({b.name:report["clips"][b.name] for b in designs})
        assert list(studio.clip_combo["values"])==report["clip_order"]
        for name,m in report["clips"].items():
            assert m==measure_wav(studio.last_gallery/(name+".wav"))
            assert m["duration_s"]>0 and m["centroid_hz"]>0
        assert len({tuple(m[k] for k in ("duration_s","centroid_hz","pitch_hz")) for m in report["clips"].values()})>1
        assert "Descriptive, not a quality score" in studio.metric_status.get()
        print("Real discovery descriptors",json.dumps({b.name:report["clips"][b.name] for b in designs}),flush=True)
        assert DesignBook.load(studio.last_gallery/"design.json").blends==tuple(designs)
        assert all((studio.last_gallery/(b.name+".wav")).is_file() for b in designs)
        studio.clip_choice.set(designs[1].name);studio.add_audition_design()
        assert designs[1] in studio.book.blends
        studio.export(root/"gui-export");finish()
        with NativeScyllasBandRuntime.from_bundle(root/"gui-export",library=a.library,threads=2) as rt:
            r=rt.synthesize(SynthesisRequest("Hello world.",designs[1].name,language=locale,seed=5,steps=4,sampler="heun"))
            import wave
            with wave.open(str(studio.last_gallery/(designs[1].name+".wav")),"rb") as f:
                assert f.readframes(f.getnframes())==np.rint(np.clip(r.audio,-1,1)*32767).astype("<i2").tobytes()
        favorite=designs[1]
        editor=VariationEditor(win,studio.voices,favorite,locale)
        editor.count.set("3");editor.seed.set("21");editor.radius.set(20);editor.accept()
        variation_locale,variants=editor.result
        assert variants==variations(favorite,count=3,seed=21,radius=.2)
        studio.generate_designs(variants,studio.spec_for_locale(variation_locale),contrast=True);finish()
        assert DesignBook.load(studio.last_gallery/"design.json").blends==tuple(variants)
        report=json.loads((studio.last_gallery/"acoustics.json").read_text())
        assert set(report["candidate_order"])=={b.name for b in variants}
        studio.clip_choice.set(variants[0].name);studio.add_audition_design()
        assert variants[0] in studio.book.blends
        print("Real GUI mixture editor, discovery descriptors, contrast order, favorite, export parity and neighborhood variations passed",flush=True)
    finally:
        studio.dirty=False;studio.close()

"""Real local preview, native delivery and separate pitch/EQ render."""
import argparse
from pathlib import Path
import tempfile
import time
import tkinter as tk
import json
import numpy as np
from scyllasband.voice_studio_gui import Studio
from scyllasband.style_gui import StyleEditor
from scyllasband.voice_style import VoiceStyle, STYLE_PRESETS, apply_style
from scyllasband.voice_studio import render_preview_clip, _write_wav
from scyllasband.voice_blend import Blend
from scyllasband.voice_explorer import measure_wav
from scyllasband import SynthesisRequest, NativeScyllasBandRuntime

p=argparse.ArgumentParser()
p.add_argument("--bundle",required=True);p.add_argument("--library",required=True)
a=p.parse_args()
with tempfile.TemporaryDirectory(prefix="scylla-style-qualification-") as tmp:
    root=Path(tmp);win=tk.Tk();studio=Studio(win,a.bundle,a.library,2)
    def finish():
        deadline=time.monotonic()+120
        while studio.future is not None:
            win.update();time.sleep(.03)
            assert time.monotonic()<deadline
        win.update()
        assert not studio.status.get().startswith("Operation failed"),studio.status.get()
    try:
        studio.text.delete("1.0","end");studio.text.insert("1.0","Hello there. I have something wonderful to tell you.")
        win.update()
        b=Blend("silk","scylla","gwen",.5)
        editor=StyleEditor(win,studio.style)
        editor.set_style(STYLE_PRESETS["Soft"])
        editor.accept()
        assert editor.result==STYLE_PRESETS["Soft"]
        styles={"neutral":VoiceStyle(),"soft":editor.result,"lower":VoiceStyle(pitch=-3),
                "higher":VoiceStyle(pitch=3),"weight":VoiceStyle(weight=6),
                "resonance":VoiceStyle(resonance=6),"air":VoiceStyle(air=6)}
        records={}
        for name,style in styles.items():
            studio.set_style(style)
            spec=studio.spec_for_locale("en_us")
            if name=="neutral":
                studio.generate_designs([b],spec);finish()
                neutral=studio.last_gallery/"silk.wav"
                unstyled=studio.preview.render(b,SynthesisRequest(spec.text,b.a,language=spec.language,seed=5,steps=4,sampler="heun"))
                direct=root/"direct.wav";_write_wav(direct,unstyled.audio,unstyled.sample_rate)
                assert direct.read_bytes()==neutral.read_bytes()
            path=root/(name+".wav")
            assert render_preview_clip(studio.preview,b,spec,path,cache=studio.clip_cache)==(name!="neutral")
            assert not render_preview_clip(studio.preview,b,spec,path,cache=studio.clip_cache)
            records[name]=measure_wav(path)
            if name!="neutral":assert path.read_bytes()!=neutral.read_bytes()
        print(json.dumps(records,indent=2),flush=True)
        m=records
        assert m["lower"]["pitch_hz"]<m["neutral"]["pitch_hz"]<m["higher"]["pitch_hz"]
        for name in ("lower","higher"):
            assert abs(m[name]["duration_s"]-m["neutral"]["duration_s"])<.15
        for name in ("weight","resonance","air"):
            assert m[name]["duration_s"]==m["neutral"]["duration_s"]
        assert m["air"]["centroid_hz"]>m["neutral"]["centroid_hz"]
        studio.set_style(VoiceStyle(pitch=2,air=2,energy=1.8))
        spec=studio.spec_for_locale("en_us")
        studio.generate_designs([b],spec);finish()
        report=json.loads((studio.last_gallery/"preview.json").read_text())
        assert report["style"]["pitch"]==2
        studio.clip_choice.set("silk")
        try:studio.rate_selected(1)
        except ValueError:pass
        else:raise AssertionError("Styled rating accepted as neutral")
        studio.add_audition_design();studio.export(root/"export");finish()
        with NativeScyllasBandRuntime.from_bundle(root/"export",library=a.library,threads=2) as rt:
            r=rt.synthesize(SynthesisRequest(spec.text,b.name,language=spec.language,seed=5,steps=4,sampler="heun",delivery=spec.style.delivery()))
            p=root/"static-styled.wav"
            _write_wav(p,apply_style(r.audio,r.sample_rate,spec.style),r.sample_rate)
            assert p.read_bytes()==(studio.last_gallery/"silk.wav").read_bytes()
        print("Real GUI style, neutral parity, measured pitch/EQ, cache, profile guard and static plus DSP parity passed")
    finally:
        studio.dirty=False;studio.close()

"""Real v4 studio GUI workflow; no audible playback during qualification."""
import argparse
from pathlib import Path
import tempfile
import time
import tkinter as tk
import json
import numpy as np
from scyllasband.voice_studio_gui import Studio
from scyllasband.voice_studio import DesignBook
from scyllasband.voice_style import STYLE_PRESETS, VoiceStyle
from scyllasband.style_gui import StyleEditor
from scyllasband.native import NativeRuntime, load_library
from scyllasband.runtime import SynthesisRequest
from scyllasband.cli import write_wav

p=argparse.ArgumentParser()
p.add_argument("--bundle",required=True,type=Path)
p.add_argument("--library",required=True,type=Path)
a=p.parse_args()
root=tk.Tk()
studio=Studio(root,a.bundle,a.library,2)
def finish():
    deadline=time.monotonic()+120
    while studio.future is not None:
        root.update();time.sleep(.03)
        assert time.monotonic()<deadline
    root.update()
    assert not studio.status.get().startswith("Operation failed"),studio.status.get()
try:
    root.update()
    editor=StyleEditor(root,VoiceStyle())
    assert editor.design()==VoiceStyle()
    editor.set_style(STYLE_PRESETS["Soft"])
    assert editor.design()==STYLE_PRESETS["Soft"]
    editor.window.destroy()
    studio.name.set("new-silk")
    studio.independent.set(True)
    for axis,value in (("identity",25),("prosody",75),("vocoder",50)):
        studio.axis_vars[axis].set(value)
    studio.update_ratio()
    studio.text.delete("1.0","end");studio.text.insert("1.0","Hello world.")
    studio.add_design()
    studio.generate(False)
    assert studio.future is not None
    finish()
    folder=studio.last_gallery
    assert {x.stem for x in folder.glob("*.wav")}=={"scylla","gwen","new-silk"}
    assert DesignBook.load(folder/"design.json").blends==studio.book.blends
    assert (folder/"index.html").is_file()
    expected=(folder/"new-silk.wav").read_bytes()
    studio.rate_selected(1)
    assert studio.preferences.rating(studio.book.blends[0],"en_us")==1
    studio.generate(False);finish()
    assert expected==(studio.last_gallery/"new-silk.wav").read_bytes()
    played=[]
    studio.play_path=lambda path:played.append(Path(path).read_bytes())
    studio.request_quick();finish()
    assert played==[expected]
    studio.set_style(STYLE_PRESETS["Soft"])
    studio.generate(False);finish()
    assert expected!=(studio.last_gallery/"new-silk.wav").read_bytes()
    try:studio.rate_selected(1)
    except ValueError:pass
    else:raise AssertionError("styled rating accepted")
    studio.set_style(VoiceStyle())
    with tempfile.TemporaryDirectory(prefix="studio-export-test-",dir=a.bundle.parent) as tmp:
        target=Path(tmp)/"bundle"
        studio.export(target);finish()
        with NativeRuntime(target,backend="litert",library=load_library("litert",a.library),threads=2) as rt:
            result=rt.synthesize(SynthesisRequest("Hello world.","new-silk",language="en_us",seed=5,steps=4,sampler="heun"))
            wav=Path(tmp)/"export.wav"
            write_wav(wav,result.audio,result.sample_rate)
            assert wav.read_bytes()==expected
    studio.sweep_axis.set("vocoder")
    studio.generate(True);finish()
    assert len(list(studio.last_gallery.glob("*.wav")))==7
    print("Real GUI comparison/cache/playback boundary/expression/feedback/export PCM parity/sweep passed",flush=True)
finally:
    studio.dirty=False
    studio.preferences_dirty=False
    studio.close()

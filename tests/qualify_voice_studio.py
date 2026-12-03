"""Real desktop GUI qualification under Xvfb, using the actual local model."""
import argparse
import tempfile
from pathlib import Path
import tkinter as tk
import time
import wave
import numpy as np
from scyllasband.voice_studio_gui import Studio
from scyllasband.voice_studio import DesignBook
from scyllasband import NativeScyllasBandRuntime,SynthesisRequest

p=argparse.ArgumentParser()
p.add_argument("--bundle",required=True);p.add_argument("--library",required=True)
a=p.parse_args()
root=tk.Tk()
studio=Studio(root,a.bundle,a.library,2)
def finish():
    deadline=time.monotonic()+180
    while studio.future is not None:
        root.update();time.sleep(.03)
        if time.monotonic()>deadline:raise RuntimeError("Studio operation timed out")
    root.update()
    assert not studio.status.get().startswith("Operation failed"),studio.status.get()
try:
    root.update()
    studio.name.set("new-silk");studio.weight.set(35);studio.update_ratio()
    assert studio.axis_sliders["identity"].instate(["disabled"])
    studio.independent.set(True);studio.update_ratio()
    assert studio.master_slider.instate(["disabled"])
    for axis,value in (("identity",25),("prosody",75),("vocoder",50)):
        studio.axis_vars[axis].set(value)
    studio.update_ratio()
    studio.text.delete("1.0","end");studio.text.insert("1.0","Hello world.")
    studio.add_design()
    assert studio.book.blends[0].name=="new-silk"
    assert (studio.book.blends[0].identity,studio.book.blends[0].prosody,studio.book.blends[0].vocoder)==(.25,.75,.5)
    studio.listbox.selection_set(0)
    studio.independent.set(False);studio.update_ratio()
    studio.edit_selected()
    assert studio.independent.get() and studio.design()==studio.book.blends[0]
    studio.generate(False)
    assert studio.future is not None and studio.actions[0].instate(["disabled"])
    finish()
    assert studio.preview is not None, "GUI did not retain dynamic preview runtime"
    preview=studio.preview
    model=preview.runtime.bundle_dir/"litert/vector_estimator.tflite"
    model_stamp=model.stat().st_mtime_ns
    folder=studio.last_gallery
    assert folder and (folder/"index.html").is_file()
    assert DesignBook.load(folder/"design.json").blends==studio.book.blends
    assert {x.stem for x in folder.glob("*.wav")}=={"scylla","gwen","new-silk"}
    assert not list(Path(studio.session.name).glob(".scylla-audition-*"))
    with wave.open(str(folder/"new-silk.wav"),"rb") as f:
        expected=f.readframes(f.getnframes())
        assert f.getframerate()==24000 and len(expected)>0
    with tempfile.TemporaryDirectory(prefix="studio-export-test-") as tmp:
        target=Path(tmp)/"litert"
        studio.export(target);finish()
        with NativeScyllasBandRuntime.from_bundle(target,library=a.library,threads=2) as rt:
            assert len(rt.available_voices())==15
            pcm=rt.synthesize(SynthesisRequest("Hello world.","new-silk",language="en_us",seed=5,steps=4,sampler="heun")).audio
            assert np.rint(np.clip(pcm,-1,1)*32767).astype("<i2").tobytes()==expected
    preview.runtime.set_profiling(True)
    studio.sweep_axis.set("vocoder")
    studio.generate(True);finish()
    assert len(list(studio.last_gallery.glob("*.wav")))==7
    assert studio.preview is preview and model.stat().st_mtime_ns==model_stamp
    assert sum(v["opens"] for v in preview.runtime.profile_snapshot()["components"].values())==0
    rows=DesignBook.load(studio.last_gallery/"design.json").blends
    assert [b.vocoder for b in rows]==[0,.25,.5,.75,1]
    assert all(b.identity==.25 and b.prosody==.75 for b in rows)
    print("Real Tk GUI dynamic preview reuse, static export PCM parity and vocoder-axis sweep passed")
finally:
    studio.dirty=False
    studio.close()

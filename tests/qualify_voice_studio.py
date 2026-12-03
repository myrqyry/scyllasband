"""Real desktop GUI qualification under Xvfb, using the actual local model."""
import argparse
import tempfile
from pathlib import Path
import tkinter as tk
import time
import wave
import numpy as np
from scyllasband.voice_studio_gui import Studio
from scyllasband.voice_studio import DesignBook, render_preview_clip
from scyllasband.voice_blend import Blend
from scyllasband.studio_preview import LocalPlayback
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
    # Repeating the comparison should reuse all three actual PCM recordings.
    preview.runtime.set_profiling(True)
    studio.generate(False);finish()
    assert preview.runtime.profile_snapshot()["components"]=={}
    for wav in folder.glob("*.wav"):
        assert wav.read_bytes()==(studio.last_gallery/wav.name).read_bytes()
    # New ratio: only candidate inference, not parents. Verify graph calls
    # against an uncached independent render of exactly that ratio.
    studio.axis_vars["vocoder"].set(60);studio.update_ratio()
    preview.runtime.set_profiling(True)
    studio.generate(False);finish()
    compare_profile=preview.runtime.profile_snapshot()["components"]
    assert compare_profile
    preview.runtime.set_profiling(True)
    one=Path(studio.session.name)/"uncached.wav"
    render_preview_clip(preview,studio.design(),studio.preview_spec(),one)
    one_profile=preview.runtime.profile_snapshot()["components"]
    assert {k:v["runs"] for k,v in compare_profile.items()}=={k:v["runs"] for k,v in one_profile.items()}
    assert one.read_bytes()==(studio.last_gallery/"new-silk.wav").read_bytes()
    # Cross-pair endpoint parity, not merely equal key construction.
    spec=studio.preview_spec()
    alternate=Path(studio.session.name)/"alternate.wav"
    render_preview_clip(preview,Blend("endpoint","poppy","scylla",1),spec,alternate)
    assert alternate.read_bytes()==(folder/"scylla.wav").read_bytes()
    studio.axis_vars["vocoder"].set(50);studio.update_ratio()

    # Real synthesis with a playback boundary recorder (no surprise sound).
    played=[]
    original_play=studio.play_path
    studio.play_path=lambda path:played.append(Path(path).read_bytes())
    studio.axis_vars["vocoder"].set(11);studio.request_quick()
    studio.axis_vars["vocoder"].set(22);studio.request_quick()
    studio.axis_vars["vocoder"].set(33);studio.request_quick()
    finish()
    assert len(played)==1
    expected_quick=Path(studio.session.name)/"expected-quick.wav"
    render_preview_clip(preview,studio.design(),studio.preview_spec(),expected_quick)
    assert played[0]==expected_quick.read_bytes()
    assert studio.latest.active is None and studio.latest.pending is None
    # Actual debounce path, and cancellation of stale completion.
    played.clear()
    studio.live.set(True)
    for value in (41,42,43):
        studio.axis_vars["vocoder"].set(value);studio.slider_changed("vocoder")
    deadline=time.monotonic()+10
    while studio.debounce is not None or studio.future is not None:
        root.update();time.sleep(.03)
        assert time.monotonic()<deadline
    assert len(played)==1
    render_preview_clip(preview,studio.design(),studio.preview_spec(),expected_quick)
    assert played[0]==expected_quick.read_bytes()
    played.clear()
    studio.axis_vars["vocoder"].set(57);studio.request_quick()
    studio.stop_playback();finish()
    assert not played
    studio.live.set(False);studio.live_changed()
    studio.play_path=original_play
    studio.axis_vars["vocoder"].set(50);studio.update_ratio()
    # Real system playback boundary, silent samples only.
    silent=Path(studio.session.name)/"silence.wav"
    with wave.open(str(silent),"wb") as f:
        f.setparams((1,2,24000,0,"NONE","not compressed"))
        f.writeframes(bytes(24000*2//4))
    player=LocalPlayback()
    if player.command is None:raise RuntimeError("No installed local audio player")
    proc=player.play(silent)
    assert proc.wait(timeout=10)==0
    assert player.poll()==0
    proc=player.play(silent);player.stop()
    assert proc.poll() is not None and player.process is None
    print("Actual parent cache hits, candidate-only graph calls, cross-pair endpoint, latest-only/debounce/Stop and silent player passed",flush=True)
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

"""Real model audition -> explicit feedback -> profile -> guided audition/export."""
import argparse
from pathlib import Path
import tempfile
import time
import tkinter as tk
import wave
import numpy as np
from scyllasband.voice_studio_gui import Studio
from scyllasband.preference_gui import PreferenceEditor
from scyllasband.mixture_gui import DiscoveryEditor
from scyllasband.voice_preferences import guided_discovery, preference_score
from scyllasband.voice_studio import discover_voices, DesignBook
from scyllasband.voice_blend import Blend
from scyllasband import NativeScyllasBandRuntime, SynthesisRequest

p=argparse.ArgumentParser()
p.add_argument("--bundle",required=True);p.add_argument("--library",required=True)
a=p.parse_args()
with tempfile.TemporaryDirectory(prefix="scylla-profile-test-") as tmp:
    root=Path(tmp)
    win=tk.Tk();studio=Studio(win,a.bundle,a.library,2)
    def finish():
        deadline=time.monotonic()+120
        while studio.future is not None:
            win.update();time.sleep(.03)
            assert time.monotonic()<deadline
        win.update()
        assert not studio.status.get().startswith("Operation failed"),studio.status.get()
    try:
        studio.text.delete("1.0","end");studio.text.insert("1.0","Hello world.")
        win.update()
        rows=[Blend("silk","scylla","gwen",.4),Blend("other","felix","poppy",.7)]
        spec=studio.spec_for_locale("en_us")
        studio.generate_designs(rows,spec);finish()
        original=studio.last_gallery
        for name,value in (("silk",1),("other",-1)):
            studio.clip_choice.set(name)
            editor=PreferenceEditor(studio)
            editor.rate(value)
            assert studio.preferences.rating(studio.last_designs[name],"en_us")==value
            editor.window.destroy()
        path=root/"profile.json"
        studio.save_preferences(path)
        assert not studio.preferences_dirty
        studio.load_preferences(path)
        assert len(studio.preferences.entries)==2
        editor=PreferenceEditor(studio)
        editor.listbox.selection_set(1)
        editor.remove_selected()
        assert len(studio.preferences.entries)==1 and studio.preferences_dirty
        editor.window.destroy()
        studio.load_preferences(path)
        assert len(studio.preferences.entries)==2 and not studio.preferences_dirty
        # Profile must not save audition text/audio.
        assert "Hello world." not in path.read_text()
        opts=dict(count=4,parent_count=2,seed=23,alpha=1)
        neutral=discover_voices(studio.voices,"en_us",**opts)
        dialog=DiscoveryEditor(win,studio.voices,"en_us",studio.preferences)
        dialog.count.set("4");dialog.parents.set("2");dialog.seed.set("23");dialog.guided.set(True)
        dialog.accept()
        locale,designs=dialog.result
        assert designs==guided_discovery(studio.voices,locale,studio.preferences,**opts)
        assert designs!=neutral
        score=lambda rows:sum(preference_score(studio.preferences,b,locale) for b in rows)/len(rows)
        assert score(designs)>score(neutral)
        studio.generate_designs(designs,spec,contrast=True);finish()
        assert DesignBook.load(studio.last_gallery/"design.json").blends==tuple(designs)
        studio.clip_choice.set(designs[0].name);studio.add_audition_design()
        studio.export(root/"export");finish()
        with NativeScyllasBandRuntime.from_bundle(root/"export",library=a.library,threads=2) as rt:
            r=rt.synthesize(SynthesisRequest("Hello world.",designs[0].name,language="en_us",seed=5,steps=4,sampler="heun"))
            with wave.open(str(studio.last_gallery/(designs[0].name+".wav")),"rb") as f:
                assert f.readframes(f.getnframes())==np.rint(np.clip(r.audio,-1,1)*32767).astype("<i2").tobytes()
        # Explicit ratings do not modify the underlying speech or cache key.
        studio.generate_designs(rows,spec);finish()
        for b in rows:
            assert (studio.last_gallery/(b.name+".wav")).read_bytes()==(original/(b.name+".wav")).read_bytes()
        print(f"Neutral recipe score {score(neutral):.6f}; guided {score(designs):.6f}")
        print("Real GUI feedback, profile reload, guided discovery, static export PCM parity and unchanged rated audio passed")
    finally:
        studio.dirty=False;studio.preferences_dirty=False;studio.close()

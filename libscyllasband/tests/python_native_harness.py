"""Production Python ABI facade versus native C ABI/CLI on the real bundle."""
import argparse
import subprocess
import tempfile
import threading
from pathlib import Path
import wave
import numpy as np
from scyllasband import NativeScyllasBandRuntime, SynthesisRequest, NativeCancelled
from scyllasband.runtime import ScyllasBandRuntime

p=argparse.ArgumentParser(description=__doc__)
p.add_argument("--library",required=True)
p.add_argument("--bundle",required=True)
p.add_argument("--cli",required=True)
a=p.parse_args()
rows=[dict(text="Hello world. Are you ready?",voice="scylla"),
      dict(text="Bonjour, merci.",voice="ink",language="fr"),
      dict(text="Goodbye.",voice="scylla")]
q=SynthesisRequest("Hello world. Are you ready?","scylla",seed=5,steps=4,sampler="heun",punctuation_pause_ms=260)
with tempfile.TemporaryDirectory(prefix="scylla-native-python-") as tmp:
    with NativeScyllasBandRuntime.from_bundle(a.bundle,library=a.library,threads=2,cache_dir=Path(tmp)/"weights") as runtime:
        assert runtime.backend=="litert" and runtime.implementation=="native"
        assert "scylla" in runtime.available_voices()
        baseline=runtime.synthesize(q)
        aligned=runtime.synthesize(q,alignment=True,viseme_profiles=("ovr","arkit","live2d"))
        assert baseline.audio.tobytes()==aligned.audio.tobytes()
        assert aligned.metadata["chunks"][0]["alignment"]["ovr"]
        ref=ScyllasBandRuntime.from_bundle(a.bundle,backend="litert",threads=2)
        assert runtime.plan_records(rows).to_dict()==ref.plan_records(rows).to_dict()
        opts=dict(seed=5,steps=4,sampler="heun",punctuation_pause_ms=260,pause_ms=100.1,alignment=True,viseme_profiles=("ovr","arkit","live2d"))
        dialogue=runtime.render_records(rows,**opts)
        events=list(runtime.synthesize_stream(rows,**opts))
        assert [e.type for e in events][0]=="plan" and events[-1].type=="done"
        audio=[e for e in events if e.type=="audio_chunk"]
        assert np.concatenate([e.audio for e in audio]).tobytes()==dialogue.audio.tobytes()
        assert [e.metadata["alignment"] for e in audio]==[c["alignment"] for c in dialogue.metadata["chunks"]]
        assert sum(e.metadata["pause_samples"] for e in audio)==4804
        assert events[-1].metadata["sample_count"]==dialogue.audio.size
        assert runtime.render_group("[scylla:en_us] Hello world. Are you ready? [ink:fr] Bonjour, merci. [scylla:en_us] Goodbye.",**opts).audio.tobytes()==dialogue.audio.tobytes()
        # Compare a separate public native CLI process, not the test hooks.
        wav=Path(tmp)/"native.wav"
        subprocess.run([a.cli,"--bundle",a.bundle,"--threads","2","--voice","scylla","--text",q.text,
                        "--seed","5","--steps","4","--sampler","heun","--punctuation-pause-ms","260","--output",str(wav)],check=True,capture_output=True)
        with wave.open(str(wav),"rb") as f:
            expected=np.rint(np.clip(baseline.audio,-1,1)*32767).astype("<i2").tobytes()
            assert f.readframes(f.getnframes())==expected
        stream=runtime.synthesize_stream(rows,**opts)
        next(stream)
        try:
            runtime.close()
        except RuntimeError: pass
        else: raise AssertionError("close freed active runtime")
        # Busy operations fail instead of deadlocking or freeing memory.
        try: runtime.render_records(rows,**opts)
        except RuntimeError: pass
        else: raise AssertionError("Concurrent request accepted")
        runtime.cancel()
        try: list(stream)
        except NativeCancelled: pass
        else: raise AssertionError("cancel not propagated")
        finally: stream.close()
        stop=threading.Event(); stop.set()
        try: list(runtime.synthesize_stream(rows,cancel_event=stop,**opts))
        except NativeCancelled: pass
        else: raise AssertionError("Pre-cancelled stream ran")
        stop=threading.Event()
        stream=runtime.synthesize_stream(rows,cancel_event=stop,**opts)
        next(stream); stream.close()
        assert stop.is_set()
        stop=threading.Event()
        list(runtime.synthesize_stream(rows,cancel_event=stop,**opts))
        assert not stop.is_set(), "Successful stream falsely cancelled"
        assert runtime.render_records(rows,**opts).audio.tobytes()==dialogue.audio.tobytes()
        runtime.set_pipeline(True)
        assert runtime.render_records(rows,**opts).audio.tobytes()==dialogue.audio.tobytes()
        runtime.set_pipeline(False)
        for bad in (dict(seed=-1),dict(viseme_profiles=("bogus",)),dict(speed=float("nan")),dict(pause_ms=float("inf")),dict(speed=1e99)):

            try: runtime.render_records(rows,**bad)
            except ValueError: pass
            else: raise AssertionError(bad)
        assert len(list((Path(tmp)/"weights").glob("*.bin")))==5
        print("Native Python facade real CLI PCM parity, record/group alignment, stream cancellation/close, cache and pipeline:",dialogue.audio.size,"samples")
    try: runtime.synthesize(q)
    except RuntimeError: pass
    else: raise AssertionError("closed runtime reused")
    with ScyllasBandRuntime.from_bundle(a.bundle, backend="litert", native_library=a.library, threads=2) as via_factory:
        assert via_factory.implementation=="native"
        assert via_factory.synthesize(q).audio.tobytes()==baseline.audio.tobytes()
    try:
        ScyllasBandRuntime.from_bundle(a.bundle, backend="onnx", native_library=a.library, threads=2)
    except ValueError: pass
    else: raise AssertionError("Requested graph backend was silently substituted")

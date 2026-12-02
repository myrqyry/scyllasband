"""Real model parity for the additive per-request phoneme pause control."""
import argparse
import ctypes as c
import json
from pathlib import Path
import runpy
import numpy as np
from scyllasband.runtime import ScyllasBandRuntime, SynthesisRequest

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--library", required=True)
parser.add_argument("--bundle", required=True)
args = parser.parse_args()
m = runpy.run_path(str(Path(__file__).with_name("parity_harness.py")))
n = m["Native"](args.library)

class Timing(c.Structure):
    _fields_ = [("struct_size", c.c_uint32), ("reserved", c.c_uint32), ("punctuation_pause_ms", c.c_double)]

class Audio(c.Structure):
    _fields_ = [("samples", c.POINTER(c.c_float)), ("sample_count", c.c_int64),
                ("sample_rate", c.c_int32), ("metadata_json", c.c_char_p)]

fn = n.lib.scyllasband_synthesize_with_timing
fn.argtypes = [c.c_void_p, c.c_void_p, c.POINTER(Timing), c.POINTER(Audio)]
fn.restype = c.c_int
stream = n.lib.scyllasband_synthesize_stream_with_timing
class Event(c.Structure):
    _fields_ = [("type", c.c_int), ("chunk_index", c.c_int32), ("chunk_count", c.c_int32),
                ("chunk_id", c.c_char_p), ("metadata_json", c.c_char_p), ("samples", c.POINTER(c.c_float)),
                ("sample_count", c.c_int64), ("sample_rate", c.c_int32)]
Callback = c.CFUNCTYPE(c.c_int32, c.POINTER(Event), c.c_void_p)
stream.argtypes = [c.c_void_p, c.c_void_p, c.POINTER(Timing), Callback, c.c_void_p]
stream.restype = c.c_int

def noise(index, seed, has_seed, dim, frames, pointer, user):
    values = np.random.default_rng(int(seed)).standard_normal((dim, frames)).astype(np.float32)
    c.memmove(pointer, values.ctypes.data, values.nbytes)

def native(text, voice, speed, pause, expected=0, size=c.sizeof(Timing), reserved=0):
    request = n._request(text, voice, 5, 4, "heun")
    request.speed = speed
    timing = Timing(size, reserved, pause)
    audio = Audio()
    callback = n.noise_type(noise)
    n.lib.scyllasband_test_set_noise(n.runtime, callback, None)
    try:
        status = fn(n.runtime, c.byref(request), c.byref(timing), c.byref(audio))
        assert status == expected, (status, expected, n.error())
        if status:
            assert not audio.samples and not audio.metadata_json
            return
        pcm = np.ctypeslib.as_array(audio.samples, shape=(audio.sample_count,)).copy()
        meta = json.loads(audio.metadata_json)
        return pcm, meta
    finally:
        n.lib.scyllasband_audio_free(c.byref(audio))
        n.lib.scyllasband_test_set_noise(n.runtime, n.noise_type(), None)

n.open(args.bundle)
try:
    runtime = ScyllasBandRuntime.from_bundle(args.bundle, backend=n.backend, threads=4)
    text = "Wait, I heard it too; listen: are you sure? Yes! Well... maybe. We should go now."
    for pause in (-1, 501, float("nan"), float("inf")):
        native(text, "scylla", 1, pause, expected=1)
    native(text, "scylla", 1, 260, expected=1, size=4)
    native(text, "scylla", 1, 260, expected=1, reserved=1)
    for voice, speed, pause in [("scylla",1,0), ("scylla",1,260), ("scylla",0.85,500),
                                ("ink",1.5,260), ("max",1,43)]:
        # C ABI speed is float32, compare the exact same input.
        speed = float(np.float32(speed))
        reference = runtime.synthesize(SynthesisRequest(text=text, voice_id=voice, speed=speed,
            punctuation_pause_ms=pause, seed=5, steps=4, sampler="heun"))
        pcm, meta = native(text, voice, speed, pause)
        assert pcm.tobytes() == reference.audio.tobytes(), (voice,speed,pause,pcm.size,reference.audio.size)
        chunks = meta["chunks"]
        assert len(chunks) == len(reference.metadata["chunks"])
        for p,q in zip(reference.metadata["chunks"],chunks):
            assert p["chunk"] == q["chunk"]
            assert p["durations"] == q["durations"]
            assert p["phones"] == q["phones"]
        assert pcm.size == sum(sum(q["durations"]) for q in chunks)*512
        print(voice, speed, pause, "targets",len(chunks),"samples",pcm.size,flush=True)
        if pause == 0:
            old, _ = n.synthesize(text,voice,5,noise=noise,steps=4,sampler="heun")
            assert old.tobytes()==pcm.tobytes()
        if voice=="scylla" and pause==260:
            extended = pcm
            # Streaming and one-shot use the same duration control.
            request=n._request(text,voice,5,4,"heun")
            timing=Timing(c.sizeof(Timing),0,pause)
            parts=[]
            @Callback
            def emit(p,_):
                if p.contents.type==3:
                    parts.append(c.string_at(p.contents.samples,p.contents.sample_count*4))
                return 0
            cb=n.noise_type(noise)
            n.lib.scyllasband_test_set_noise(n.runtime,cb,None)
            try:
                n._check(stream(n.runtime,c.byref(request),c.byref(timing),emit,None),"stream")
                assert b"".join(parts)==extended.tobytes()
            finally:
                n.lib.scyllasband_test_set_noise(n.runtime,n.noise_type(),None)
    # Explicit settings do not leak into the next legacy request.
    old,_=n.synthesize(text,"scylla",5,noise=noise,steps=4,sampler="heun")
    zero,_=native(text,"scylla",1,0)
    assert old.tobytes()==zero.tobytes()
    print("Exact Python/native PCM, duration and target parity; legacy default unchanged")
finally:
    n.close()

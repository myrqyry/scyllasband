"""Explicit Python facade for a trusted, locally built libscyllasband C ABI.

No automatic library search, download, or substitution for the Python engine.
Native RNG differs from NumPy RNG; reproducibility is within a native build.
"""
from __future__ import annotations

import ctypes as c
from contextlib import contextmanager
import json
import math
import operator
from pathlib import Path
import queue
import threading
import weakref

import numpy as np

from .contract import load_manifest
from .delivery import delivery_spec, delivery_range_expanded
from .planner import PlanChunk, SynthesisPlan
from .runtime import ScyllasBandRuntime, SynthesisResult, VoiceSpec
from .streaming import StreamingEvent

P = c.c_void_p
I = c.c_int32
U = c.c_uint32
S = c.c_char_p
F = c.POINTER(c.c_float)


class NativeCancelled(RuntimeError):
    """Native synthesis was cancelled; the runtime may be reused."""


class _Options(c.Structure):
    _fields_ = [("bundle_dir", S), ("threads", I), ("accelerator", I)]


class _Request(c.Structure):
    _fields_ = [("text", S), ("voice_id", S), ("language", S), ("delivery", S),
                ("speed", c.c_float), ("steps", I), ("sampler", I), ("seed", c.c_uint64),
                ("has_seed", I), ("temperature", c.c_float), ("normalize_text", I)]


class _Timing(c.Structure):
    _fields_ = [("struct_size", U), ("reserved", U), ("punctuation_pause_ms", c.c_double)]


class _TimingV2(c.Structure):
    _fields_ = [("base", _Timing), ("alignment", U), ("reserved2", U)]


class _TimingV3(c.Structure):
    _fields_ = [("base", _TimingV2), ("profiles", U), ("reserved3", U)]


class _Record(c.Structure):
    _fields_ = [("text", S), ("voice_id", S), ("language", S), ("delivery", S)]


class _Audio(c.Structure):
    _fields_ = [("samples", F), ("sample_count", c.c_int64), ("sample_rate", I), ("metadata_json", S)]


class _Event(c.Structure):
    _fields_ = [("type", I), ("chunk_index", I), ("chunk_count", I), ("chunk_id", S),
                ("metadata_json", S), ("samples", F), ("sample_count", c.c_int64), ("sample_rate", I)]


_Callback = c.CFUNCTYPE(I, c.POINTER(_Event), P)
_SAMPLERS = {"heun": 1, "euler": 2, "midpoint": 3, "rk4": 4}
_PROFILES = {"ovr": 1, "arkit": 2, "live2d": 4}
_ACCELERATORS = {"cpu": 0, "gpu": 1, "auto": 2, "ane": 3}


def _bytes(value):
    if value is None:
        return None
    if not isinstance(value, str) or "\0" in value:
        raise ValueError("Native strings must be text without NUL characters")
    return value.encode("utf-8")


def _bind(path):
    lib = c.CDLL(str(Path(path).resolve(strict=True)))
    def bind(name, args, result=I):
        try:
            fn = getattr(lib, "scyllasband_" + name)
        except AttributeError as exc:
            raise RuntimeError(f"Native library lacks required ABI function {name}") from exc
        fn.argtypes, fn.restype = args, result
        return fn
    if bind("version", [], S)() != b"2.0.0":
        raise RuntimeError("Expected ScyllasBand ABI 2.0.0")
    for name in ("backend", "last_error"):
        bind(name, [], S)
    bind("runtime_create", [c.POINTER(_Options), c.POINTER(P)])
    bind("runtime_create_with_cache", [c.POINTER(_Options), S, c.POINTER(P)])
    bind("runtime_destroy", [P], None)
    bind("runtime_set_pipeline", [P, I])
    bind("voices_json", [P], S)
    bind("request_init", [c.POINTER(_Request)], None)
    bind("timing_v3_init", [c.POINTER(_TimingV3)], None)
    bind("cancel", [P], None)
    bind("audio_free", [c.POINTER(_Audio)], None)
    bind("string_free", [P], None)
    bind("plan_records_json", [P,c.POINTER(_Record),U,I,c.POINTER(P)])
    bind("plan_group_json", [P,c.POINTER(_Request),c.POINTER(P)])
    for name, prefix in (
        ("records", [P,c.POINTER(_Record),U,c.POINTER(_Request),c.POINTER(_Timing),c.c_double]),
        ("group", [P,c.POINTER(_Request),c.POINTER(_Timing),c.c_double]),
    ):
        bind("synthesize_"+name, prefix+[c.POINTER(_Audio)])
        bind("synthesize_"+name+"_stream", prefix+[_Callback,P])
    return lib


class NativeScyllasBandRuntime:
    """Public native runtime, with one active operation per instance.

    Close explicitly (or use a context manager). Streaming iterators must be
    exhausted or closed. Cancellation is safe from another thread; close
    refuses while an operation is active instead of freeing borrowed memory.
    """
    implementation = "native"
    stream_options = ScyllasBandRuntime.stream_options
    available_voices = ScyllasBandRuntime.available_voices
    voice_for_id = ScyllasBandRuntime.voice_for_id
    resolve_language_for_voice = ScyllasBandRuntime.resolve_language_for_voice
    normalize_text = ScyllasBandRuntime.normalize_text

    @classmethod
    def from_bundle(cls, bundle_dir, *, library, threads=0, accelerator="cpu", cache_dir=None, pipeline=False):
        return cls(bundle_dir, library=library, threads=threads, accelerator=accelerator, cache_dir=cache_dir, pipeline=pipeline)

    def __init__(self, bundle_dir, *, library, threads=0, accelerator="cpu", cache_dir=None, pipeline=False):
        self.bundle_dir = Path(bundle_dir).resolve(strict=True)
        self.manifest = load_manifest(self.bundle_dir)
        self._lib = _bind(library)
        if accelerator not in _ACCELERATORS:
            raise ValueError("Unsupported native accelerator")
        threads = operator.index(threads)
        if not 0 <= threads <= 2**31-1:
            raise ValueError("threads must fit nonnegative int32")
        self._gate = threading.Lock()
        self._state = threading.Lock()
        self._active = None
        handle = P()
        options = _Options(_bytes(str(self.bundle_dir)),threads,_ACCELERATORS[accelerator])
        if cache_dir is None:
            self._check(self._lib.scyllasband_runtime_create(c.byref(options),c.byref(handle)))
        else:
            self._check(self._lib.scyllasband_runtime_create_with_cache(c.byref(options),_bytes(str(Path(cache_dir).absolute())),c.byref(handle)))
        if not handle:
            raise RuntimeError("Native runtime returned no handle")
        self._handle = handle
        self._finalizer = weakref.finalize(self, self._lib.scyllasband_runtime_destroy, handle)
        try:
            info = json.loads(self._lib.scyllasband_voices_json(handle))
            self.backend = info["backend"]
            self.accelerator = info["accelerator"]
            self.sample_rate = int(info["sample_rate"])
            self.voices = {v["id"]:VoiceSpec(v["id"],tuple(v["languages"]),v["default_language"]) for v in info["voices"]}
            controls = self.manifest["controls"]
            self.default_steps = int(controls.get("steps",{}).get("default",4))
            self.default_sampler = str(controls.get("sampler",{}).get("default","euler"))
            if pipeline:
                self.set_pipeline(True)
        except BaseException:
            self.close()
            raise

    def _check(self, status):
        if status == 0:
            return
        message = (self._lib.scyllasband_last_error() or b"Native runtime error").decode("utf-8",errors="replace")
        raise (ValueError if status==1 else NativeCancelled if status==3 else RuntimeError)(message)

    @contextmanager
    def _operation(self, stop=None):
        if not self._gate.acquire(blocking=False):
            raise RuntimeError("Native runtime already has an active operation")
        try:
            with self._state:
                if not self._handle:
                    raise RuntimeError("Native runtime is closed")
                self._active = stop if stop is not None else threading.Event()
                handle = self._handle
                active = self._active
            if active.is_set():
                raise NativeCancelled("Cancelled before synthesis")
            yield handle
        finally:
            with self._state:
                self._active = None
            self._gate.release()

    def _cancel(self, stop=None):
        with self._state:
            if self._handle and self._active is not None and (stop is None or stop is self._active):
                self._active.set()
                self._lib.scyllasband_cancel(self._handle)

    def cancel(self, *, cancel_event=None):
        self._cancel(cancel_event)

    def close(self):
        if not self._gate.acquire(blocking=False):
            raise RuntimeError("Cannot close an active native runtime")
        try:
            with self._state:
                if self._handle:
                    self._finalizer()
                    self._handle = None
        finally:
            self._gate.release()

    def __enter__(self):
        return self

    def __exit__(self,*_):
        self.close()

    def set_pipeline(self, enabled):
        with self._operation() as handle:
            self._check(self._lib.scyllasband_runtime_set_pipeline(handle,int(bool(enabled))))

    def _profile_function(self, name, args):
        try:
            fn = getattr(self._lib, "scyllasband_runtime_"+name)
        except AttributeError as exc:
            raise RuntimeError("Native library does not export graph profiling; rebuild it") from exc
        fn.argtypes, fn.restype = args, I
        return fn

    def prepare_graphs(self, components):
        """Synchronously open selected native CPU LiteRT graphs without inference."""
        if isinstance(components, str):
            raise ValueError("Pass a sequence of component names")
        names = [_bytes(name) for name in components]
        if not names or len(names)>len(self.manifest["components"]):
            raise ValueError("Select existing graph component names")
        array = (S*len(names))(*names)
        stop = threading.Event()
        with self._operation(stop) as handle:
            fn = self._profile_function("prepare_graphs",[P,c.POINTER(S),U])
            self._check(fn(handle,array,len(names)))
            if stop.is_set():
                raise NativeCancelled("Graph preparation cancelled")

    def set_profiling(self, enabled):
        with self._operation() as handle:
            fn = self._profile_function("set_profiling", [P,I])
            self._check(fn(handle, int(bool(enabled))))

    def profile_snapshot(self):
        with self._operation() as handle:
            fn = self._profile_function("profile_json", [P,c.POINTER(P)])
            out=P()
            try:
                self._check(fn(handle,c.byref(out)))
                return json.loads(c.string_at(out))
            finally:
                if out:
                    self._lib.scyllasband_string_free(out)

    def runtime_status(self):
        return dict(implementation=self.implementation,backend=self.backend,accelerator=self.accelerator,
                    bundle_dir=str(self.bundle_dir),voices=self.available_voices())

    def _records(self, records, expand=False):
        rows=[]
        for r in records:
            wide=delivery_range_expanded(r.get("delivery"),default=bool(r.get("expand_delivery_range",expand)))
            rows.append(_Record(_bytes(r.get("text") or ""),_bytes(r.get("voice") or ""),
                                _bytes(r.get("language")),_bytes(delivery_spec(r.get("delivery"),expand_range=wide))))
        if len(rows)>2**31-1:
            raise ValueError("Too many records")
        return (_Record*len(rows))(*rows)

    def _request(self, *, normalize=True, text=None, voice=None, language=None, delivery=None,
                 alignment=False, viseme_profiles=(), **options):
        stream = self.stream_options(**options)
        request = _Request()
        self._lib.scyllasband_request_init(c.byref(request))
        request.text,request.voice_id,request.language = _bytes(text),_bytes(voice),_bytes(language)
        request.delivery = _bytes(delivery_spec(delivery,expand_range=stream.expand_delivery_range))
        request.speed,request.temperature = stream.speed,stream.temperature
        if not math.isfinite(request.speed) or request.speed<=0 or not math.isfinite(request.temperature):
            raise ValueError("Speed/temperature must fit native float32")
        if not 1<=stream.steps<=2**31-1:
            raise ValueError("steps must fit positive int32")
        request.steps,request.sampler=stream.steps,_SAMPLERS[stream.sampler]
        if stream.seed is not None:
            seed=operator.index(stream.seed)
            if not 0<=seed<=2**63-1-2**31:
                raise ValueError("seed must fit native signed metadata range")
            request.seed,request.has_seed=seed,1
        request.normalize_text=int(bool(normalize))
        timing=_TimingV3()
        self._lib.scyllasband_timing_v3_init(c.byref(timing))
        timing.base.base.punctuation_pause_ms=stream.punctuation_pause_ms
        timing.base.alignment=int(bool(alignment))
        for profile in viseme_profiles:
            if profile not in _PROFILES:
                raise ValueError(f"Unknown viseme profile {profile!r}")
            timing.profiles |= _PROFILES[profile]
        if timing.profiles and not alignment:
            raise ValueError("Viseme profiles require alignment")
        if not math.isfinite(stream.pause_ms) or not 0<=stream.pause_ms<=60000:
            raise ValueError("pause_ms must be finite and in 0..60000")
        return request,timing,stream.pause_ms

    def _plan(self, name, args):
        with self._operation() as handle:
            out=P()
            try:
                self._check(getattr(self._lib,"scyllasband_plan_"+name+"_json")(handle,*args,c.byref(out)))
                data=json.loads(c.string_at(out))
                return SynthesisPlan([PlanChunk(**x) for x in data["chunks"]],data["source_kind"])
            finally:
                if out:
                    self._lib.scyllasband_string_free(out)

    def plan_records(self, records, *, normalize=True, source_kind="text", expand_delivery_range=False):
        rows=self._records(records,expand_delivery_range)
        plan=self._plan("records",(rows,len(rows),int(bool(normalize))))
        plan.source_kind=source_kind
        return plan

    def plan_text(self,text,*,voice_id,language=None,delivery=None,normalize=True,expand_delivery_range=False):
        return self.plan_records([dict(text=text,voice=voice_id,language=language,delivery=delivery)],
                                 normalize=normalize,expand_delivery_range=expand_delivery_range)

    def plan_group(self,text,*,voice=None,language=None,delivery=None,normalize=True,expand_delivery_range=False):
        req,_,_=self._request(text=text,voice=voice,language=language,delivery=delivery,normalize=normalize,
                              expand_delivery_range=expand_delivery_range)
        return self._plan("group",(c.byref(req),))

    def _arguments(self, mode, records, **options):
        rows = self._records(records,options.get("expand_delivery_range",False)) if mode=="records" else None
        request,timing,pause=self._request(**options)
        # Return owned ctypes structs as well as byref arguments; all strings
        # and pointers remain alive until the native call returns.
        args = (c.byref(request),c.byref(timing.base.base),pause)
        # Retain the outer timing object, not only its nested prefix.
        return ((rows,len(rows))+args if rows is not None else args),(rows,request,timing)

    def _render(self,mode,records=None,**options):
        args,owners=self._arguments(mode,records,**options)
        stop=threading.Event()
        with self._operation(stop) as handle:
            out=_Audio()
            try:
                self._check(getattr(self._lib,"scyllasband_synthesize_"+mode)(handle,*args,c.byref(out)))
                if stop.is_set():
                    raise NativeCancelled("Cancelled during synthesis")
                audio=self._copy_audio(out)
                metadata=json.loads(out.metadata_json)
                metadata["implementation"]="native"
                return SynthesisResult(audio,int(out.sample_rate),metadata)
            finally:
                self._lib.scyllasband_audio_free(c.byref(out))

    def _copy_audio(self,event):
        if event.sample_count<=0 or not event.samples or event.sample_rate!=self.sample_rate:
            raise RuntimeError("Invalid native PCM")
        audio=np.ctypeslib.as_array(event.samples,shape=(event.sample_count,)).copy()
        if not np.isfinite(audio).all():
            raise RuntimeError("Nonfinite native PCM")
        return audio

    def render_records(self,records,*,progress=None,**options):
        if progress is not None:
            raise ValueError("Native progress is available via streaming events")
        return self._render("records",records,**options)

    def render_group(self,text,*,voice=None,language=None,delivery=None,**options):
        return self._render("group",text=text,voice=voice,language=language,delivery=delivery,**options)

    def synthesize(self,request,*,progress=None,alignment=False,viseme_profiles=()):
        result = self.render_records([dict(text=request.text,voice=request.voice_id,language=request.language,delivery=request.delivery)],
            progress=progress,normalize=request.normalize_text,quality=request.quality,steps=request.steps,
            sampler=request.sampler,speed=request.speed,seed=request.seed,temperature=request.temperature,
            expand_delivery_range=request.expand_delivery_range,punctuation_pause_ms=request.punctuation_pause_ms,
            alignment=alignment,viseme_profiles=viseme_profiles)
        first = result.metadata["chunks"][0]["chunk"]
        result.metadata.update(voice_id=request.voice_id, language=first["language"], delivery=first["delivery"],
                               seed=request.seed, quality=request.quality, bundle_dir=str(self.bundle_dir))
        return result

    def synthesize_conditioned(self, request, values, *, alignment=False):
        """Experimental preview-only one-shot render with an explicit float payload."""
        values=np.array(values,dtype=np.float32,order="C",copy=True)
        if values.shape!=(2562,) or not np.isfinite(values).all():
            raise ValueError("Preview conditioning requires 2562 finite float32 values")
        req,timing,_=self._request(text=request.text,voice=request.voice_id,language=request.language,
            delivery=request.delivery,normalize=request.normalize_text,quality=request.quality,steps=request.steps,
            sampler=request.sampler,speed=request.speed,seed=request.seed,temperature=request.temperature,
            expand_delivery_range=request.expand_delivery_range,punctuation_pause_ms=request.punctuation_pause_ms,
            alignment=alignment)
        stop=threading.Event()
        with self._operation(stop) as handle:
            out=_Audio()
            try:
                try:
                    fn=self._lib.scyllasband_synthesize_dynamic
                except AttributeError as exc:
                    raise RuntimeError("Native preview export requires a rebuilt native library") from exc
                fn.argtypes=[P,c.POINTER(_Request),c.POINTER(_Timing),F,U,c.POINTER(_Audio)]
                fn.restype=I
                self._check(fn(handle,c.byref(req),c.byref(timing.base.base),values.ctypes.data_as(F),values.size,c.byref(out)))
                if stop.is_set():raise NativeCancelled("Cancelled during preview")
                metadata=json.loads(out.metadata_json)
                metadata["implementation"]="native-preview"
                return SynthesisResult(self._copy_audio(out),int(out.sample_rate),metadata)
            finally:
                self._lib.scyllasband_audio_free(c.byref(out))

    def warmup(self,*,voice_id=None):
        from .runtime import SynthesisRequest
        voice=voice_id or self.available_voices()[0]
        result=self.synthesize(SynthesisRequest("Hello.",voice,steps=1,sampler="euler",seed=0))
        return dict(voice=voice,samples=int(result.audio.size))

    def _stream(self,mode,records=None,*,cancel_event=None,**options):
        args,owners=self._arguments(mode,records,**options)
        stop=cancel_event if cancel_event is not None else threading.Event()
        abandoned=threading.Event()
        ack=threading.Event()
        pending=queue.Queue(maxsize=1)

        def put(value):
            while not abandoned.is_set():
                try:
                    pending.put(value,timeout=.05)
                    return True
                except queue.Full:
                    pass
            return False

        def worker():
            failure=None
            try:
                with self._operation(stop) as handle:
                    @_Callback
                    def callback(ptr,_):
                        nonlocal failure
                        try:
                            if stop.is_set() or abandoned.is_set():
                                return 1
                            event=ptr.contents
                            metadata=json.loads(event.metadata_json)
                            kind={1:"plan",2:"chunk_started",3:"audio_chunk",4:"done"}[event.type]
                            chunk=PlanChunk(**(metadata if event.type==2 else metadata["chunk"])) if event.type in (2,3) else None
                            audio=self._copy_audio(event) if event.type==3 else None
                            ack.clear()
                            if not put(StreamingEvent(kind,chunk,audio,event.sample_rate,metadata)):
                                return 1
                            # Wait for the consumer to request its next item:
                            # no unbounded production or dropped audio.
                            while not stop.is_set() and not abandoned.is_set():
                                if ack.wait(.05):
                                    return 0
                            return 1
                        except BaseException as exc:
                            failure=exc
                            return 1
                    status=getattr(self._lib,"scyllasband_synthesize_"+mode+"_stream")(handle,*args,callback,None)
                    if failure is not None:
                        raise failure
                    self._check(status)
            except BaseException as exc:
                failure=exc
            finally:
                put(failure if failure is not None else None)

        thread=threading.Thread(target=worker,name="scylla-native-stream")
        thread.start()
        finished=False
        try:
            while True:
                value=pending.get()
                if value is None:
                    finished=True
                    break
                if isinstance(value,BaseException):
                    finished=True
                    raise value
                if not stop.is_set():
                    yield value
                ack.set()
        finally:
            abandoned.set()
            if not finished:
                stop.set()
                ack.set()
                self._cancel(stop)
            thread.join()

    def synthesize_stream(self,records,*,normalize=True,progress=None,cancel_event=None,**options):
        if progress is not None:
            raise ValueError("Native progress is available via streaming events")
        return self._stream("records",records,normalize=normalize,cancel_event=cancel_event,**options)

    def synthesize_group_stream(self,text,*,voice=None,language=None,delivery=None,cancel_event=None,**options):
        return self._stream("group",text=text,voice=voice,language=language,delivery=delivery,cancel_event=cancel_event,**options)

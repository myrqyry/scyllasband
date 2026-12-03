"""Local, explicit diagnostics and streaming benchmark. Never installs or downloads."""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import math
from pathlib import Path
import platform
import statistics
import sys
import time

from .contract import load_manifest, validate_bundle_layout

DEFAULT_TEXT = "Hello world. Are you ready? The clock is ticking."
PACKAGES = {"litert": "ai-edge-litert", "onnx": "onnxruntime", "coreml": "coremltools", "coreai": "coreai-core"}


def _version(package):
    try:
        return importlib.metadata.version(package)
    except importlib.metadata.PackageNotFoundError:
        return None


def _sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1024*1024), b""):
            digest.update(block)
    return digest.hexdigest()


def doctor(bundle, *, backend=None, native_library=None):
    """Read-only layout and package/library checks, not a graph compilation test."""
    import ctypes
    root = Path(bundle).resolve()
    report = dict(schema=1, ok=False, bundle=str(root), checks={}, errors=[],
                  environment=dict(python=platform.python_version(), system=platform.system(),
                                   machine=platform.machine(), processor=platform.processor(),
                                   numpy=_version("numpy")))
    checks = report["checks"]
    try:
        layout = validate_bundle_layout(root)
        manifest = load_manifest(root)
        report["manifest_sha256"] = _sha(root/"manifest.json")
        checks["layout"] = layout
        chosen = backend or next((b for b in manifest.get("preferred_backends",[]) if b in layout["backends"]),layout["backends"][0])
        if chosen not in layout["backends"]:
            raise ValueError(f"Bundle lacks requested backend {chosen!r}")
        report["backend"] = chosen
        report["implementation"] = "native" if native_library is not None else "python"
        if report["environment"]["numpy"] is None:
            report["errors"].append("NumPy is not installed in this interpreter")
        if native_library is not None:
            path = Path(native_library).resolve(strict=True)
            lib = ctypes.CDLL(str(path))
            lib.scyllasband_version.argtypes=[];lib.scyllasband_version.restype=ctypes.c_char_p
            lib.scyllasband_backend.argtypes=[];lib.scyllasband_backend.restype=ctypes.c_char_p
            version = lib.scyllasband_version().decode()
            actual = lib.scyllasband_backend().decode()
            symbols = ("runtime_create","runtime_destroy","voices_json","request_init","audio_free",
                       "string_free","timing_v3_init","runtime_create_with_cache","runtime_set_pipeline",
                       "cancel","last_error","synthesize_records","synthesize_records_stream",
                       "synthesize_group","synthesize_group_stream","plan_records_json","plan_group_json",
                       "runtime_set_profiling","runtime_profile_json")
            missing = [s for s in symbols if not hasattr(lib,"scyllasband_"+s)]
            checks["library"] = dict(path=str(path),sha256=_sha(path),abi=version,backend=actual,missing_exports=missing)
            if version!="2.0.0" or missing or (actual!=chosen and not (actual=="apple" and chosen in ("coreml","coreai"))):
                report["errors"].append("Native library ABI, exports or backend do not match diagnostics requirements")
        else:
            package = PACKAGES[chosen]
            version = _version(package)
            checks["backend_package"] = dict(name=package,version=version)
            if version is None:
                report["errors"].append(f"Missing {package} in this interpreter")
    except (OSError, ValueError, AttributeError, KeyError, IndexError, TypeError) as error:
        report["errors"].append(str(error))
    report["ok"] = not report["errors"]
    return report


def measure(runtime, rows, options):
    """Consume one complete stream immediately; hash canonical float32 LE PCM."""
    import numpy as np
    digest=hashlib.sha256()
    count=events=0
    rate=None
    first_audio=plan_ms=None
    done=False
    started=time.perf_counter()
    iterator=runtime.synthesize_stream(rows,**options)
    try:
        for event in iterator:
            if event.type=="plan" and plan_ms is None:
                plan_ms=(time.perf_counter()-started)*1000
            elif event.type=="audio_chunk":
                if first_audio is None:
                    first_audio=(time.perf_counter()-started)*1000
                audio=np.asarray(event.audio,dtype="<f4")
                if audio.ndim!=1 or not audio.size or not np.isfinite(audio).all() or not event.sample_rate or (rate is not None and rate!=event.sample_rate):
                    raise RuntimeError("Invalid audio event")
                rate=event.sample_rate
                count+=audio.size
                events+=1
                digest.update(audio.tobytes())
            elif event.type=="done":
                done=True
    finally:
        iterator.close()
    total=(time.perf_counter()-started)*1000
    if not done or first_audio is None or not count:
        raise RuntimeError("Benchmark did not receive complete audio")
    seconds=count/rate
    return dict(plan_ms=plan_ms,first_audio_ms=first_audio,total_ms=total,
                samples=int(count),sample_rate=rate,audio_seconds=seconds,audio_events=events,
                rtf=total/1000/seconds,pcm_sha256=digest.hexdigest())


def summarize(rows):
    if not rows:
        return {}
    return {key: dict(min=min(v),median=statistics.median(v),max=max(v))
            for key in ("first_audio_ms","total_ms","rtf")
            for v in ([row[key] for row in rows],)}


def benchmark(bundle, *, backend=None, native_library=None, threads=None, accelerator=None,
              cache_dir=None, pipeline=False, profile=False, repeats=3, warmup=False, prepare_graphs=None,
              text=DEFAULT_TEXT, voice="scylla", seed=5, steps=None, sampler=None, speed=1.0):
    """One new runtime: first request and subsequent warm requests, no OS cache flushing."""
    if not 1<=repeats<=30:
        raise ValueError("repeats must be 1..30")
    if not text.strip() or not math.isfinite(speed) or speed<=0:
        raise ValueError("Nonempty text and positive finite speed required")
    if native_library is None and (cache_dir is not None or pipeline or accelerator is not None or prepare_graphs is not None):
        raise ValueError("Native cache/pipeline/accelerator require --native-library")
    report=doctor(bundle,backend=backend,native_library=native_library)
    if not report["ok"]:
        raise ValueError("; ".join(report["errors"]))
    from .runtime import ScyllasBandRuntime
    started=time.perf_counter()
    runtime=ScyllasBandRuntime.from_bundle(bundle,backend=report["backend"],threads=threads,
        native_library=native_library,native_cache_dir=cache_dir,native_pipeline=pipeline,native_accelerator=accelerator)
    load_ms=(time.perf_counter()-started)*1000
    rows=[dict(text=text,voice=voice)]
    options=dict(seed=seed,steps=steps,sampler=sampler,speed=speed)
    report.update(runtime_create_ms=load_ms, configuration=dict(threads=threads, accelerator=getattr(runtime,"accelerator",None),
        cache_dir=None if cache_dir is None else str(cache_dir),pipeline=pipeline,profile=profile,voice=voice,
        seed=seed,steps=steps,sampler=sampler,speed=speed,text_sha256=hashlib.sha256(text.encode()).hexdigest(),
        text_chars=len(text)), first_request=None,warmup_ms=None,warm_requests=[])
    try:
        if prepare_graphs is not None:
            names=prepare_graphs.split(",")
            runtime.set_profiling(profile)
            start=time.perf_counter()
            runtime.prepare_graphs(names)
            report["preparation"]={"components":names,"ms":(time.perf_counter()-start)*1000}
            if profile:
                report["preparation"]["graphs"]=runtime.profile_snapshot()["components"]
        def run():
            runtime.set_profiling(profile)
            result=measure(runtime,rows,options)
            if profile:
                result["graphs"]=runtime.profile_snapshot()["components"]
            return result
        # Always report the actual first request before any optional warmup.
        report["first_request"]=run()
        if warmup:
            runtime.set_profiling(False)
            start=time.perf_counter()
            runtime.warmup(voice_id=voice)
            report["warmup_ms"]=(time.perf_counter()-start)*1000
        for _ in range(repeats):
            report["warm_requests"].append(run())
        report["warm_summary"]=summarize(report["warm_requests"])
        report["all_pcm_identical"]=len({r["pcm_sha256"] for r in [report["first_request"],*report["warm_requests"]]})==1
        return report
    finally:
        runtime.set_profiling(False)
        if native_library is not None:
            runtime.close()


def add_arguments(sub):
    for name in ("doctor","benchmark"):
        p=sub.add_parser(name,help="inspect local bundle/runtime" if name=="doctor" else "measure first and warm speech requests")
        p.add_argument("--bundle",type=Path,required=True)
        p.add_argument("--backend",choices=list(PACKAGES))
        p.add_argument("--native-library",type=Path)
        if name=="benchmark":
            p.add_argument("--threads",type=int)
            p.add_argument("--accelerator",choices=("cpu","gpu","auto","ane"))
            p.add_argument("--cache-dir",type=Path)
            p.add_argument("--pipeline",action="store_true")
            p.add_argument("--prepare-graphs",help="comma-separated native graph names; separately measure preparation before first request")
            p.add_argument("--profile",action="store_true")
            p.add_argument("--repeats",type=int,default=3)
            p.add_argument("--warmup",action="store_true",help="extra warmup after first measured request")
            p.add_argument("--text",default=DEFAULT_TEXT)
            p.add_argument("--voice",default="scylla")
            p.add_argument("--seed",type=int,default=5)
            p.add_argument("--steps",type=int)
            p.add_argument("--sampler",choices=("euler","heun","midpoint","rk4"))
            p.add_argument("--speed",type=float,default=1.0)
        p.set_defaults(func=run_command)


def run_command(args):
    values=vars(args).copy()
    command=values.pop("command")
    values.pop("func",None)
    try:
        report=(doctor if command=="doctor" else benchmark)(**values)
    except (ValueError,OSError,RuntimeError,ImportError) as error:
        report=dict(schema=1,ok=False,errors=[str(error)])
    print(json.dumps(report,indent=2,allow_nan=False))
    return 0 if report["ok"] else 2


def main(argv=None):
    parser=argparse.ArgumentParser(prog="scyllasband")
    add_arguments(parser.add_subparsers(dest="command",required=True))
    return run_command(parser.parse_args(argv))

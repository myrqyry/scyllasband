"""Public C ABI qualification of persistent LiteRT CPU packed weights.

Run separate processes: exact PCM, file identities, and opt-in invalidation.
"""
import argparse
import ctypes as c
import hashlib
import fcntl
import statistics
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import time

p=argparse.ArgumentParser(description=__doc__)
p.add_argument("--library",required=True)
p.add_argument("--bundle",required=True)
p.add_argument("--cache")
p.add_argument("--child",action="store_true")
p.add_argument("--pairs",type=int,default=0)
p.add_argument("--fd-control",action="store_true")
p.add_argument("--sdk-library")
a=p.parse_args()
a.library=str(Path(a.library).resolve())
a.bundle=str(Path(a.bundle).resolve())
Native=runpy.run_path(str(Path(__file__).with_name("parity_harness.py")))["Native"]
class Options(c.Structure):
    _fields_=[("bundle_dir",c.c_char_p),("threads",c.c_int32),("accelerator",c.c_int)]

def child():
    n=Native(a.library)
    opts=Options(os.fsencode(a.bundle),2,0)
    runtime=c.c_void_p()
    create=n.lib.scyllasband_runtime_create_with_cache
    create.argtypes=[c.POINTER(Options),c.c_char_p,c.POINTER(c.c_void_p)]
    create.restype=c.c_int
    started=time.perf_counter()
    if a.fd_control:
        class Region(c.Structure):
            _fields_=[("artifact_path",c.c_char_p),("fd",c.c_int32),("offset",c.c_uint64),("size",c.c_uint64)]
        paths=sorted({v["artifacts"]["litert"]["path"] for v in json.loads(
            (Path(a.bundle)/"manifest.json").read_text())["components"].values()})
        fds=[]
        try:
            regions=[]
            for rel in paths:
                fd=os.open(Path(a.bundle)/rel,os.O_RDONLY)
                fds.append(fd)
                regions.append(Region(os.fsencode(rel),fd,0,os.fstat(fd).st_size))
            array=(Region*len(regions))(*regions)
            create_fd=n.lib.scyllasband_runtime_create_with_model_regions
            create_fd.argtypes=[c.POINTER(Options),c.POINTER(Region),c.c_uint32,c.POINTER(c.c_void_p)]
            create_fd.restype=c.c_int
            n._check(create_fd(c.byref(opts),array,len(regions),c.byref(runtime)),"create fd control")
        finally:
            for fd in fds: os.close(fd)
    else:
        n._check(create(c.byref(opts),os.fsencode(a.cache) if a.cache else None,c.byref(runtime)),"create")
    n.runtime=runtime
    try:
        pcm,_=n.synthesize("Hello. Are you ready? The clock is ticking.","scylla",5,steps=4,sampler="heun")
        elapsed=(time.perf_counter()-started)*1000
        sdk_paths={line.split(maxsplit=5)[5].strip() for line in Path("/proc/self/maps").read_text().splitlines()
                   if len(line.split(maxsplit=5))==6 and line.split(maxsplit=5)[5].strip().endswith("/libLiteRt.so")}
        print(json.dumps({"sha256":hashlib.sha256(pcm.tobytes()).hexdigest(),"samples":int(pcm.size),"ms":elapsed,
                          "sdk_paths":sorted(sdk_paths)}))
    finally:
        n.close()
def run(cache,bundle=a.bundle,fd_control=False,env=None):
    cmd=[sys.executable,__file__,"--child","--library",a.library,"--bundle",str(bundle)]
    if cache is not None: cmd+=["--cache",str(cache)]
    if fd_control: cmd+=["--fd-control"]
    return json.loads(subprocess.check_output(cmd,text=True,env=env).splitlines()[-1])
def state(root):
    return {str(f.relative_to(root)):(f.stat().st_ino,f.stat().st_mtime_ns,f.stat().st_size)
            for f in root.rglob("*.bin") if f.is_file()}
if a.child:
    child()
else:
    with tempfile.TemporaryDirectory(prefix="scylla-cache-") as tmp:
        root=Path(tmp)/"cache"
        baseline=run(None)
        first=run(root)
        files=state(root)
        assert len(files)==5 and all(v[2]>0 for v in files.values()),files
        second=run(root)
        assert files==state(root),"warm process rewrote cache"
        # Simulate another live runtime holding all model cache leases.
        locks=[f.open("rb") for f in root.glob("*.lock")]
        try:
            for lock in locks: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            contended=run(root)
            assert contended["sha256"]==baseline["sha256"] and state(root)==files
        finally:
            for lock in locks: lock.close()
        # A key collision or corrupted identity must never authorize reuse.
        identity=next(root.glob("*.identity"))
        original=identity.read_bytes()
        identity.write_bytes(b"!" + original[1:])
        mismatch=run(root)
        assert mismatch["sha256"]==baseline["sha256"] and state(root)==files
        assert identity.read_bytes()==b"!"+original[1:]
        identity.write_bytes(original)
        # Simulate a crash before the cache was fully published. Existing bytes
        # without the completion marker must not be used or rewritten.
        ready=next(root.glob("*.ready"))
        record=ready.read_bytes()
        ready.unlink()
        incomplete=run(root)
        assert incomplete["sha256"]==baseline["sha256"] and state(root)==files and not ready.exists()
        ready.write_bytes(record)
        # External modification invalidates the publication (ctime changes),
        # even if the file size and its mtime are preserved.
        weight=next(root.glob("*.bin"))
        before=weight.stat()
        with weight.open("r+b") as fp:
            data=fp.read(1)
            fp.seek(0); fp.write(data)
        os.utime(weight,ns=(before.st_atime_ns,before.st_mtime_ns))
        changed=run(root)
        assert changed["sha256"]==baseline["sha256"] and state(root)==files
        # Use a fresh complete cache for the benchmark; do not repair or modify
        # the suspected entry in place.
        root=Path(tmp)/"complete"
        first=run(root)
        files=state(root)
        assert len(files)==5
        second=run(root)
        assert state(root)==files
        # Insecure root and unsupported accelerators must be rejected.
        n=Native(a.library)
        create=n.lib.scyllasband_runtime_create_with_cache
        create.argtypes=[c.POINTER(Options),c.c_char_p,c.POINTER(c.c_void_p)]
        create.restype=c.c_int
        bad=Path(tmp)/"unsafe"
        bad.mkdir(mode=0o755)
        for directory,accelerator in [(bad,0),(root,1),(root,2)]:
            opts=Options(os.fsencode(a.bundle),2,accelerator)
            ptr=c.c_void_p()
            assert create(c.byref(opts),os.fsencode(directory),c.byref(ptr))==1 and not ptr.value
        # Compare process-cold synthesis after warming filesystem pages.
        times=[[],[],[]]
        # Three controls: ordinary file load, uncached FD load, cached FD load.
        for pair in range(a.pairs):
            order=(0,1,2)[pair%3:]+(0,1,2)[:pair%3]
            for mode in order:
                result=run(root if mode==2 else None,fd_control=mode==1)
                assert result["sha256"]==baseline["sha256"]
                times[mode].append(result["ms"])
        if a.pairs:
            print(json.dumps({"paired_ms":times,"medians":[statistics.median(v) for v in times]}),flush=True)
        assert files==state(root),"cache files changed during reuse"
        assert baseline["sha256"]==first["sha256"]==second["sha256"] and baseline["samples"]>0
        # Same file content at a different file identity must not reuse existing model cache.
        alternate=Path(tmp)/"bundle"
        shutil.copytree(a.bundle,alternate,symlinks=False,copy_function=os.symlink)
        relative=Path("litert/duration_predictor.tflite")
        (alternate/relative).unlink()
        shutil.copy2(Path(a.bundle)/relative,alternate/relative)
        copied=run(root,alternate)
        assert copied["sha256"]==baseline["sha256"]
        assert len(state(root))==6,"different model file identity did not invalidate cache"
        sdk_invalidation="not requested"
        if a.sdk_library:
            sdk_dir=Path(tmp)/"sdk"
            sdk_dir.mkdir()
            replacement=sdk_dir/"libLiteRt.so"
            shutil.copy2(a.sdk_library,replacement)
            env=dict(os.environ)
            env["LD_LIBRARY_PATH"]=str(sdk_dir)+(":"+env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
            changed_sdk=run(root,env=env)
            assert str(replacement) in changed_sdk["sdk_paths"],changed_sdk
            assert changed_sdk["sha256"]==baseline["sha256"]
            assert len(state(root))==11,"different loaded SDK identity did not invalidate caches"
            sdk_invalidation="passed"
        print(json.dumps({"baseline":baseline,"cold":first,"warm":second,"cache_files":len(files),
                          "cache_bytes":sum(v[2] for v in files.values()),"invalidation":"passed",
                          "sdk_invalidation":sdk_invalidation}))

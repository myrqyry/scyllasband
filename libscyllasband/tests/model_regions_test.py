#!/usr/bin/env python3
"""Real C ABI test for model regions inside one uncompressed APK-style ZIP file."""
import argparse
import ctypes as c
import json
import os
from pathlib import Path
import runpy
import shutil
import struct
import tempfile
import zipfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--library", required=True)
parser.add_argument("--bundle", required=True)
args = parser.parse_args()
Native = runpy.run_path(str(Path(__file__).with_name("parity_harness.py")))["Native"]
source = Path(args.bundle).resolve()

class Options(c.Structure):
    _fields_ = [("bundle_dir", c.c_char_p), ("threads", c.c_int32), ("accelerator", c.c_int)]

class Region(c.Structure):
    _fields_ = [("artifact_path", c.c_char_p), ("fd", c.c_int32),
                ("offset", c.c_uint64), ("size", c.c_uint64)]

n = Native(args.library)
create = n.lib.scyllasband_runtime_create_with_model_regions
create.argtypes = [c.POINTER(Options), c.POINTER(Region), c.c_uint32, c.POINTER(c.c_void_p)]
create.restype = c.c_int
manifest = json.loads((source / "manifest.json").read_text())
paths = sorted({v["artifacts"]["litert"]["path"] for v in manifest["components"].values()})
with tempfile.TemporaryDirectory(prefix="scylla-regions-") as tmp:
    root = Path(tmp) / "metadata"
    root.mkdir()
    shutil.copy2(source / "manifest.json", root)
    shutil.copytree(source / "assets", root / "assets")
    apk = Path(tmp) / "models.apk"
    # Store models uncompressed and align each local file payload to 16 bytes.
    with zipfile.ZipFile(apk, "w", compression=zipfile.ZIP_STORED) as z:
        for rel in paths:
            entry = zipfile.ZipInfo("assets/scyllasband/bundle/" + rel)
            entry.compress_type = zipfile.ZIP_STORED
            position = z.fp.tell() + 30 + len(entry.filename.encode()) + 4
            padding = (-position) % 16
            entry.extra = struct.pack("<HH", 0xA11E, padding) + b"\0" * padding
            with z.open(entry, "w") as dst, (source / rel).open("rb") as src:
                shutil.copyfileobj(src, dst)
    fd = os.open(apk, os.O_RDONLY)
    try:
        with zipfile.ZipFile(apk) as z:
            rows = []
            for rel in paths:
                entry = z.getinfo("assets/scyllasband/bundle/" + rel)
                local = os.pread(fd, 30, entry.header_offset)
                assert local[:4] == b"PK\x03\x04"
                name_length, extra_length = struct.unpack_from("<HH", local, 26)
                offset = entry.header_offset + 30 + name_length + extra_length
                assert offset % 16 == 0
                rows.append(Region(rel.encode(), fd, offset, entry.file_size))
        assert any(r.offset % os.sysconf("SC_PAGE_SIZE") for r in rows)
        opts = Options(str(root).encode(), 2, 0)
        def attempt(regions, expected=1):
            array = (Region * len(regions))(*regions)
            runtime = c.c_void_p()
            status = create(c.byref(opts), array, len(regions), c.byref(runtime))
            if expected:
                assert status == expected and not runtime.value, (status, n.error())
            else:
                n._check(status, "create regions")
                assert runtime.value
            return runtime
        # Negative cases must not leak owned fds, including failures after partial registration.
        r = rows[0]
        count = len(os.listdir("/proc/self/fd"))
        for invalid in (
            Region(r.artifact_path, -1, r.offset, r.size),
            Region(r.artifact_path, fd, r.offset, 0),
            Region(r.artifact_path, fd, 2**64 - 1, r.size),
            Region(r.artifact_path, fd, r.offset, apk.stat().st_size),
            Region(b"../bad.tflite", fd, r.offset, r.size),
            Region(b"not-in-manifest.tflite", fd, r.offset, r.size),
        ):
            attempt([*rows[1:], invalid])
        attempt(rows + [rows[0]])
        attempt(rows[:-1])
        assert len(os.listdir("/proc/self/fd")) == count, "failed create leaked descriptors"
        n.runtime = attempt(rows, 0)
    finally:
        os.close(fd)
    # Native runtime must retain its own descriptors for lazy model opening.
    apk.unlink()
    assert not any((root / rel).exists() for rel in paths)
    baseline = Native(args.library)
    try:
        baseline.open(str(source))
        for text, voice in (
            ("Hello.", "scylla"),
            ("The clock is ticking. Are you ready? We have to go before the rain begins.", "ink"),
        ):
            actual, actual_meta = n.synthesize(text, voice, 5, steps=4, sampler="heun")
            expected, expected_meta = baseline.synthesize(text, voice, 5, steps=4, sampler="heun")
            assert actual.size > 0 and actual.tobytes() == expected.tobytes(), (voice, actual.size, expected.size)
            for key in ("bundle_dir", "first_audio_ms", "elapsed_ms"):
                actual_meta.pop(key, None)
                expected_meta.pop(key, None)
            for meta in (actual_meta, expected_meta):
                for chunk in meta.get("chunks", []):
                    chunk.pop("first_audio_ms", None)
            assert actual_meta == expected_meta, "model region synthesis metadata differs"
            print(voice, "exact PCM", actual.size, flush=True)
    finally:
        n.close()
        baseline.close()
    # All descriptors owned by the runtime must have been released.
    assert len(os.listdir("/proc/self/fd")) == count - 1, "runtime destroy leaked descriptors"
    print(f"{len(paths)} unique models; {sum(r.size for r in rows):,} bytes from uncompressed regions; validation and descriptor ownership passed")

# Persistent native LiteRT CPU packed weights — 2026-12-02

Audit #12, CPU portion. Prior checkpoint c1550af.
Context7 surfaced upstream LiteRT Kotlin CPU option serialization:
https://github.com/google-ai-edge/litert/blob/main/litert/kotlin/src/main/kotlin/com/google/ai/edge/litert/Model.kt
and the opaque-options architecture:
https://github.com/google-ai-edge/litert/blob/main/docs/apis/opaque_options_toml.md

The installed ai-edge-litert 2.3.0 Linux binary lacks the typed cache
setters but accepts the documented weight_cache_file_path key under its
existing xnnpack identifier. The newer upstream cpu_options identifier
compiled normally but created no cache. An isolated real
LiteRtCreateCompiledModel probe wrote 10,440,088 bytes for the duration
predictor and reused that file in another process (16.51 ms first compile,
2.28 ms second; exploratory single measurements). All five actual graph
files created persistent files. No SDK replacement or private runtime API.

## Implementation

Opt-in additive scyllasband_runtime_create_with_cache + --cache-dir CLI.
Linux x86-64 LiteRT CPU, immutable regular-file models only. NULL/no option
keeps the existing behavior. No ABI struct changes; no new dependencies.
Use the existing xnnpack TOML options and LiteRtCreateModelFromFd for a
leased cache's exact opened model inode. Cache directory must be private
and owned by the caller. Key by exact local file identity (device, inode,
size, mtime and ctime) for model and loaded SDK, CPU feature sets, and
thread count. Lookup hash collision cannot authorize reuse: check an exact
sidecar. This is conservative local filesystem invalidation, not a
cryptographic model hash or a portable cache format. Models and SDK remain
immutable while in use. No automatic pruning.

Per-model nonblocking advisory exclusive lock retained through compiled
model destruction; contention uses uncached loading. Only publish a
completion marker after successful compile. Marker compares the actual
packed-file identity, so incomplete publication or ordinary external
edits are rejected, even with preserved mtime/size. Identity mismatch
does not delete or overwrite the suspect entry. Compilation failure with
a cache retries without cache. No durability guarantee against filesystem
corruption or power loss; user can discard a private cache after stopping
all its runtimes. No GPU shader cache, Android/APK cache, ONNX or Apple
implementation.

## Real-bundle regression and controlled benchmark

Red: missing additive public symbol, then missing completion marker.
Green: separate child processes, same seed and waveform; all five model
files cached, no warm-process rewrite; lock contention, mismatched identity,
missing completion marker and changed packed-file identity preserve exact
PCM and avoid touching existing packed bytes. Copied model file identity
causes a new entry even with identical content. Insecure directory and GPU/
AUTO rejected. Test source: libscyllasband/tests/cache_harness.py.
No fixture-only claim.

Six process-cold comparisons per mode (rotating order), warmed OS file
pages, CPU LiteRT on the Linux qualification host, 2 threads per graph, Scylla seed 5, 4 Heun
steps, passage "Hello. Are you ready? The clock is ticking."
Timer begins before runtime creation and ends after synthesis; no Python
import/process startup included. 87,040 mono samples at 24 kHz across all
modes, SHA-256:
c3a790516605bd3462965333a6da553228e240269a1b98b61fc2f28ace4c0fe0

| Mode | Median ms |
| --- | ---: |
| Ordinary file, no persistent cache | 1388.60 |
| Uncached descriptor-based load | 1409.96 |
| Populated persistent cache | 775.52 |

44.15% less elapsed time vs ordinary file, 45.00% less vs FD control.
First cache creation measured 910.45 ms in this run (single observation).
Packed-weight storage 132,193,904 bytes across five files (126.07 MiB).
No memory, battery, thermals or other hardware claims. This is one workload;
does not imply equivalent improvement for an already-loaded runtime.

To reproduce: PYTHONPATH=. .venv/bin/python libscyllasband/tests/cache_harness.py
--library <native library> --bundle scyllasband/models/litert
--sdk-library <loaded Linux libLiteRt.so> --pairs 6.

No downstream install, app restart, model change, or push.

Final qualification: native CTest 16/16, including full real-model
reference parity and the cache regression. A separate byte-identical
copy of libLiteRt.so was actually loaded in a subprocess (verified
against /proc/self/maps) and created five fresh cache entries, proving
loaded SDK file identity invalidation. Python unittest 78 passed/1 skip.
An independent CLI run with both --cache-dir and --pipeline produced
byte-identical PCM16 WAV to ordinary sequential synthesis, cold and warm.
strace confirmed read-only MAP_SHARED mappings of all five populated
packed-weight cache files in the warm process. Android ARM64 engine and
JNI cross-build passed (cache feature deliberately unavailable there).
Temporary qualification caches removed; no user cache installed.

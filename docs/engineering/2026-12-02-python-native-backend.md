# Python native C ABI backend — 2026-12-02

Audit #15; extends #43/44 without duplicating native alignment or graph
cancellation. Prior checkpoint c7009c7. No changes to native graph
implementation or C ABI. The new scyllasband.native module binds the
public ABI using ctypes, including version 2.0.0 and all required
additive V3 timing/record/group/cache/pipeline symbols. Explicit
trusted library path, no automatic discovery, model downloads, library
downloads or fallback. NativeScyllasBandRuntime is a separate facade,
also selected by ScyllasBandRuntime.from_bundle(native_library=...).
Backend still denotes the actual graph backend; requested backend or
preference list must include the native backend. Python compute_units
is rejected on native path; select native_accelerator instead.
Native options without library rejected. Existing Python default and
CLI graph backend selection unchanged. The native facade is not an
Engine replacement for clients that directly use Python graph/session
internals. Caller must provide matching shared library and dependencies.

## Ownership and contract

SynthesisRequest, SynthesisResult, SynthesisPlan and StreamingEvent
remain the public value types. One-shot text uses the native record
entry point with one record; records and tagged group planning/render/
streaming supported. Shared Python quality option validation, explicit
native sampler/speed/steps/temperature/seed and per-record delivery
range conversion. Reject invalid options, NUL strings, seed outside
nonnegative signed metadata range with int32 index headroom, and float32
overflow. Native RNG differs from NumPy's; do not expect the same seeded
PCM across different implementations. Alignment/profiles are opt-in on
the Python facade. Native result metadata adds implementation=native.
Progress output is available through stream events, not progress= text
stream. No Python test hooks used by the implementation.

Public ctypes signatures explicitly typed; retain request/timing/
record owners until call returns. Copy native JSON and PCM before free
or callback return. Always free allocated plan/audio with matching
library; close destroys native handle. Context manager recommended.
One operation per runtime, busy raises RuntimeError; no callback
reentrancy or deadlock on concurrent close. Cancellation uses state lock
and optional stream-specific threading.Event token to prevent affecting
a later request. A pre-cancelled stream aborts before synthesis, callback
checks cancellation even if it raced native entry; one-shot discards a
result if cancellation was requested during execution. In-flight LiteRT
CPU cancellation depends on the SDK support previously qualified.
Closing the runtime while busy is rejected; cancel/exhaust/close stream
first. Finalizer is a backup, not a substitute for explicit close.

For generator streaming, a dedicated worker owns the native call
through termination. One event in a bounded queue and acknowledgement
before advancing the callback; no unbounded PCM producer or queue.
Native optional lookahead may already be computing one target, as
documented in #2. Native pointers copied within callback, exceptions
captured and re-raised on consumer thread. Early generator close marks
abandoned, requests cancellation, wakes callback and joins worker before
releasing lifetime. Always exhaust or explicitly close iterators,
including when breaking from a loop; a retained suspended iterator
can keep the worker/runtime alive. Cancel from another thread via
runtime.cancel() or cancel(cancel_event=token) when supplying that token
to synthesis_stream. Merely setting the event stops on callback/entry,
not necessarily during a running C graph. Cancellation is cooperative,
not a hard deadline.

## API-only integration

SCYLLASBAND_NATIVE_LIBRARY selects native in create_api_app only;
SCYLLASBAND_NATIVE_CACHE_DIR and SCYLLASBAND_NATIVE_PIPELINE=1 optional.
Cache/pipeline without library or malformed pipeline flag rejected.
The existing Lab app's default runtime and live settings unchanged.
Explicit invalid library returns generic error, never Python fallback.
Native HTTP and WS both use same PCM16 conversion as original API.
WS start can include viseme_profiles list (ovr, arkit, live2d); rejected
when using Python backend, never silently ignored. Native audio headers
include alignment (phone/word/VRM/requested profile tracks) and retain
the top-level vrm1 field. Native sample offsets checked against emitted
PCM. Watcher sets request cancellation event and calls native cancel
for that exact token. Handler retains shared lock through worker
cleanup; no overlapping requests while inference is still active.
No in-flight HTTP disconnect cancellation added; WebSocket cancellation
is cooperative, not instant. Still commit-buffered text, not token
synthesis before commit; no new response formats or service exposure.

## Evidence

Red: missing facade imports; initial CLI PCM test incorrectly assumed
truncation (CLI uses lrint round-to-nearest, Lab uses truncation);
corrected test matches existing CLI encoding, not changed audio.
Real native CTest scyllasband_python_native: actual CPU LiteRT bundle,
seed 5, 4 Heun steps, 260ms punctuation floor, 100.1ms between chains.
132,804 dialogue samples with 4,804 zero transition samples. Exact
one-shot vs stream PCM, native tagged vs records, pipeline on/off and
alignment on/off. Native CLI separate process WAV matches nearest-
rounded PCM; native plans match Python reference. Five cache files
created in temporary private directory. All profiles delivered with
matching metadata. Busy close and busy synthesis rejected, explicit
cancel, pre-cancel, early stream close and exact recovery; successful
stream leaves cancellation event unset. Closed runtime rejected.
Factory red initially silently ignored native_library via **kwargs;
green explicit native selection, PCM matches, incompatible backend
rejected. Focused test registered on Linux x86-64 LiteRT when CLI built.

API red: missing library option silently used Python; native-only
profile request rejected generically. Green factory returns 500 on
invalid library, Python WS explicitly rejects native-only profiles.
Full Python suite 98 cases, 97 passed and one existing skip.
Real TCP qualification on isolated ephemeral localhost servers:
Python default and native opt-in each produced 100,352 PCM samples,
two audio events, ten voices. Within each implementation, WAV decoded
PCM, HTTP raw PCM, direct render and WS concatenation byte-identical.
Native WS alignment (including OVR/ARKit/Live2D) exactly matches direct
native metadata; endpoints checked. Actual WS cancellation acknowledged
and subsequent HTTP PCM exact. Native API factory also passed with
cache and pipeline enabled. Not a claim that native/Python PCM match
each other with independent RNG. No end-to-end poll-count measurement
at the WS boundary; C-level in-flight poll qualification is separate.

Same installed CPU LiteRT 2.3.0 bundle/SDK and local shared library as
previous checkpoints. No package environment changes; test-only HTTP/
WS packages appended from existing local venv. No Apple, Windows,
ONNX or GPU ABI facade qualification, no deployed app/daemon changes.

All 20 native CTest suites passed (150.67 seconds). After adding
explicit selection on the existing runtime factory, the expanded
facade test passed again (8.84 seconds) and the complete Python
suite remained green. No native implementation changed.

# Local diagnostics and graph profiling — 2026-12-02

Audit #48/51. Previous checkpoint 17c1a2a.

## Commands and instrumentation

`python -m scyllasband doctor --bundle PATH` reports local bundle
layout/contract validation, supported voices and buckets, manifest hash,
interpreter and package information. With --native-library it loads the
explicit trusted local library, checks ABI and required exports, backend,
and hashes the library. This is a layout/dependency/ABI inspection, not
proof of successful graph compilation. It does not download or install
anything, and the module entry point bypasses bootstrap for diagnostics.
A failed inspection emits JSON and exits 2.

`benchmark` uses the same runtime factory and streaming API applications
use. It reports construction time, first request separately, optional
warmup after the first measured request, repeated warm requests, plan
latency, externally observed first-audio latency, total request wall time,
audio duration, RTF (processing seconds/audio seconds), sample/event count,
and SHA-256 of canonical little-endian float32 PCM. It immediately
consumes events and does not retain the whole waveform or write WAVs.
The timing includes client-side copying, validation, and hashing;
not playback latency. First request means a fresh runtime, not a
cold OS page cache; doctor may already load the library before the
runtime-creation timer. The report hashes manifest and library, not all
graph artifacts. Record actual settings when comparing reports; omitted
steps/sampler use bundle defaults.

Both engines expose set_profiling(enabled), resetting counters without
unloading graphs, and profile_snapshot(). Native C ABI adds optional
runtime_set_profiling and runtime_profile_json (caller frees JSON); older
libraries still work for ordinary synthesis through the Python facade.
Profiler defaults off; off path avoids timing calls and per-graph
counter locks. Profile between requests, never in native callbacks.
Native runtime mutex protects mode changes from active inference;
lookahead tasks join before snapshot/reset. Separate profile mutex
protects aggregation during concurrent native flow/vocoder calls.
Python counters are protected by its session lock; use between requests.
Successful backend opens and runs counted per named component. SDK
run includes tensor copies, dispatch, deferred setup, and any backend
synchronization. Failed calls not included. Graph durations overlap
in pipeline mode; summing them is not a wall-clock breakdown there.
No kernel-level trace, hardware counters, or energy measurement.
No request text is included in graph profiles. The benchmark reports
input hash and length, not the spoken text.

## Actual CPU LiteRT qualification and baseline

Host Ryzen 7 7700 (16 logical CPUs), Linux x86-64, Python 3.12.3,
NumPy 2.5.4, local LiteRT SDK 2.3.0. Bundle release v2-20261006.
Manifest SHA-256 7462b9d6ee715d8c44400994d4065b8eb635b724b6bc29ed8cbdf668e662a444.
Built library SHA-256 802d30c82404e965c9b87c90d763ba04e3afcfc6293ed9071f521520eb61ef81.
Text "Hello world. Are you ready? The clock is ticking."
Scylla, seed 5, speed 1, 2 threads, 4 Heun steps, profiling enabled.
100352 float samples at 24000 Hz (4.1813 seconds), two audio targets.
Separate process per configuration; no forced page-cache eviction.
Five repeated warm requests for Python/native/pipeline, three for
cache cases. One first request per mode, not a randomized benchmark.
Ordinary machine load not controlled; no significance claims.

| Configuration | Create ms | First audio ms (first) | Total ms (first) | Warm first audio median ms | Warm total median ms | First graph opens ms |
|---|---:|---:|---:|---:|---:|---:|
| Python | 4.2 | 1261.4 | 1664.1 | 272.9 | 671.3 | 14.5 |
| Native | 5.5 | 1290.6 | 1698.6 | 272.1 | 678.2 | 692.4 |
| Native pipeline | 2.6 | 1368.1 | 1794.6 | 282.4 | 672.4 | 726.2 |
| Native cache populate | 2.8 | 851.3 | 1250.1 | 270.7 | 665.6 | 246.2 |
| Native cache reuse | 3.0 | 693.6 | 1093.4 | 270.5 | 666.1 | 89.5 |

All same-implementation repeated PCM hashes stable. All native configs
exact PCM hash; Python's RNG differs. The cache was temporary and
contained five packed graph files. First-request cache reuse versus
ordinary native: 46.3% lower first-audio latency and 35.6% lower total
time in these particular runs. Prior paired cache qualification is
the stronger performance evidence. Warm pipeline difference here
is small, not proof of a speedup or regression. Python session creation
is mostly deferred: first run sums 1638.6ms vs native 1001.0ms; do not
compare creation times alone.

Warm native per-component median graph-call durations (5 runs):
vector_estimator_128 189.73ms (8 invocations);
vector_estimator_256 332.02ms (8 invocations);
duration_predictor 78.56ms (3);
vector_context_encoder 32.92ms (2);
vocoder_128 14.11ms (1); vocoder_256 27.68ms (1).
Flow ~77% of 678.2ms median request. No G2P graph invocations on
repeated warm text, reflecting existing frontend reuse; that is not
a claim about novel text. Next measure a varied-text corpus and
cache behavior before optimizing #5/6/8/9; prioritize flow compute
and graph initialization where measurement supports it. A faster
solver/quality preset is not automatically equivalent quality.

Path-sanitized per-request measurements retained in
`benchmarks/2026-12-02-cpu-litert.json`. Original raw JSON reports in
/tmp/scylla-diag-bench-{python,native,pipeline,
cache-populate,cache-reuse}.json on qualification host; doctor JSON
in /tmp/scylla-diag-doctor*.json. No model/audio files generated.

## Regression evidence

Red: missing diagnostics module and native profile methods. Green:
four Python focused tests (stream PCM/counts/timing, summary,
missing bundle, profile open/run/reset/disabled), native real profile
harness confirms same 100352 float samples with profiling off/on,
cold and warm reset, and with actual lookahead. Graph counts verified,
warm opens zero. All 102 Python unittest cases: 101 passed, one
pre-existing skip. System Python doctor missing bundle returns
structured failure without bootstrap. Real Python and native CLI
benchmark and doctor succeeded. No live services, model bundles or
voice settings modified; no package installs or upstream push.

Final qualification: all 21 native CTest suites passed (154.00s),
including the existing real-model parity suite. Android ARM64 native
engine/JNI cross-build passed; no on-device profiling or other backend
qualification.

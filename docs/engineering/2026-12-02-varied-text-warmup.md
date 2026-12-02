# Varied-text profiling, native hash caches and explicit graph preparation

Audit #5 and partial #8, following 9d64af7. Date 2026-12-02.
#6 speculative prefetch and #9 session eviction remain candidates,
not implemented by this pass.

## Cache policy

The Python G2P frontend already uses OrderedDict caches. Native used
linear list searches for all three caches. Internal BoundedCache<T>
now combines a hash index and recency list. Phrase and segment caches
retain LRU semantics; isolated terminal-word references retain the
existing FIFO semantics (also used by Python). The hash map checks
full keys for equality; collisions do not alias entries. Keep the
256-entry limit for each cache, existing keys and mutex ownership.
No changes to phoneme inference, override logic, cache contents or
eviction choices. Average constant-time entry lookup, with hashing
cost proportional to key size. The index adds key/storage overhead;
the entry limit is not a byte-level memory budget. No persistent
cache, cross-runtime sharing, new language normalization or model
changes. No blanket speedup claim.

Unit test red was missing cache header, green exercises recency,
replacement, FIFO compatibility and zero capacity. Actual pre/post
native corpus comparison checks every output PCM hash and graph call
count. Existing long-form parity suite guards frontend semantics.

## Explicit preparation

Additive C ABI scyllasband_runtime_prepare_graphs(runtime, components,
count) and native Python prepare_graphs(names). Explicit CPU LiteRT
only. Verify all names against manifest and reject duplicates/empty
selection before opening any session. Check request cancellation before
and after each graph open; compilation itself is not guaranteed
interruptible. The normal graph/session cache retains successful opens.
Repeated calls are idempotent. No graph inference performed, no generated
PCM, no eager warmup of unrelated buckets. If backend open fails or
cancellation interrupts a list, previously opened graphs stay cached.
Synchronous, between requests only; do not call from callbacks.
A native runtime's single-operation lease rejects concurrent use.
Other accelerators/backends unqualified and rejected. Existing
short-utterance warmup remains unchanged.

Benchmark supports --prepare-graphs with comma-separated component
names, measures preparation separately and includes its graph profile
if requested. Do not call the first-request metric fully cold after
preparation. This is explicit session setup, not speculative inference
prefetch, a named automatic warmup policy, or a resident-session cap.

## Actual varied corpus

Run libscyllasband/tests/varied_benchmark.py, with PYTHONPATH=.,
the existing local native library and real LiteRT bundle. Twelve
English/French/Vietnamese passages, three voice/language combinations
(Scylla en_us, Ink fr, Scylla vi); overlapping segments and terminal
words, one complete repeated pass. Native seed 5, 2 CPU threads,
4 Heun steps, Ryzen 7 7700. One new runtime/process per configuration;
no forced OS page cache eviction, randomized pairing or isolation from
ordinary machine load. Profile enabled. Exact all 24 PCM hashes before
vs after and with preparation. 30 G2P calls on novel pass, zero on
repeat pass for each config. Seven graph sessions opened across novel
pass without preparation; no additional opens on repeat.

| Mode | Prep ms | First novel audio ms | Novel median total ms | Repeat median total ms | Novel G2P total ms |
|---|---:|---:|---:|---:|---:|
| Original list caches | 0 | 1335.50 | 396.85 | 263.90 | 1489.85 |
| Hash caches | 0 | 1321.41 | 377.83 | 250.89 | 1429.26 |
| Hash caches + prepare seven | 772.16 | 652.65 | 373.31 | 249.56 | 1470.48 |

Novel G2P timing includes initial invocation/setup; repeat pass uses
actual cache hits. Difference in observed median before/after is not
attributable to the hash change without a controlled benchmark;
graph execution itself varied. Main evidence is lookup complexity,
preserved graph call counts and PCM. Seven prepared components:
g2p, duration_predictor, vector_context_encoder,
vector_estimator_128, vocoder_128, vector_estimator_256, vocoder_256.
All seven opens happen during preparation; zero opens during both
subsequent corpus passes. First audio measured after preparation
~50.6% lower than unprepared hash-cache run, but prep + first audio
1424.81ms versus 1321.41ms. No net cold startup speedup claimed.
Session preparation may increase resident memory before it is needed;
see separate Linux process residency probe below. Prefer explicit idle-time
preparation for known workloads. Existing persistent packed-weight
cache is a separate mechanism that can reduce actual graph-open cost.

Raw per-request profiles/PCM hashes preserved at
benchmarks/2026-12-02-varied-cpu-litert.json; corpus source in
libscyllasband/tests/varied_benchmark.py.
Focused native test: explicit invalid component lists do not open any
graphs, selected graph opens once without invokes, repeated preparation
no-op, subsequent inference uses prepared sessions and opens missing
sessions normally, fresh-runtime PCM identical (100352 samples).
Benchmark CLI with five selected graphs also passed; real generated
PCM hashes stable. Full Python suite 101 passed, one existing skip.
No model replacement, environment modification, live TTS or downstream
app update. No upstream push.

Next: quantify actual novel G2P pressure and memory pressure on the
target device before introducing #6 or #9. Repeated corpus fits current caches; no evidence
yet that speculative G2P prefetch or evicting compiled graph sessions
would improve latency. Prior profiling identifies flow as the dominant
warm cost; investigate quality-preserving flow optimizations/optional
fused graph support before adding speculative complexity.


## Separate Linux residency probe

Read /proc/self/smaps_rollup in a separate 2-thread native process
before runtime creation, after opening the three frontend components,
then after adding the estimator/vocoder pairs for buckets 128, 256,
512, then after runtime close. No synthesis, no persistent weight
cache. Process-wide resident memory in MiB (one snapshot per stage):

| Stage | RSS | PSS |
|---|---:|---:|
| Before runtime | 31.2 | 17.9 |
| Runtime created | 34.1 | 19.5 |
| Frontend | 127.1 | 84.3 |
| Plus 128 pair | 771.0 | 666.8 |
| Plus 256 pair | 771.0 | 666.8 |
| Plus 512 pair | 771.0 | 666.9 |
| After close | 145.9 | 129.5 |

First pair dominates the observed incremental resident memory.
Subsequent signatures barely changed residency before inference.
This fits the existing LiteRT backend's Model sharing by artifact path:
estimator and vocoder each compile one file containing all signatures;
the backend retains shared models independently of graph wrappers.
Evicting individual graph wrappers alone will not evict those compiled
models. Do not introduce generic bucket LRU as a presumed memory fix.
Buffer allocation/touching during actual inference, allocator retention,
device-specific memory, and cache-enabled RSS require separate tests.
Probe is a process snapshot, not a precise allocation attribution.
Raw KiB values saved with varied-corpus reports under residency.

Final verification: 23/23 native CTest suites passed (162.56s),
including full real-model parity; ARM64 Android engine/JNI cross-build
passed. No on-device preparation or memory qualification.

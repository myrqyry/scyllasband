# Bounded native flow/vocoder pipeline — 2026-12-02

Audit #2. Prior checkpoint d26bea4. Implemented opt-in Linux x86-64
LiteRT CPU execution via additive runtime setter and CLI --pipeline.
Sequential remains default. No C ABI structure or ABI version changes.

The producer runs one speculative target's planning/G2P/durations/flow
while the calling thread decodes the preceding target with an owned
latent and left-context snapshot. No audio samples feed the next flow;
only the preceding latents do. The chain/tail has one owner at a time.
No detached thread, no unbounded queue, no cross-chain speculation.
Single targets and injected test-noise callbacks are sequential.
All application callbacks stay on the calling thread in the original
event order. A speculative chunk-started event is notification of
imminent audio delivery, not the exact start of its flow evaluation.

Graph creation is serialized by Engine's graph-map mutex; per-model
mutexes protect signature buffers and compiled model invocation. Separate
models can run concurrently on the qualified CPU configuration. The
request owner stops and joins the speculative future on every exception
or callback cancellation before destroying any captured state. The
local stop flag does not invalidate queued requests; global cancellation
retains its generation semantics. In-flight native graph calls still
finish before cancellation is observed at the next graph boundary.

## Real qualification

The initial real-model test failed on the sequential implementation
("no speculative flow on worker"). After implementation, four target
PCM and callback event ordering matched byte-for-byte; 32 background
graph calls and six naturally overlapping graph-call intervals were
observed. A deterministic gated test pauses a speculative estimator
until the first audio callback, proving the callback is not held until
the next flow finishes. Callback cancellation, generation cancellation,
worker exception propagation, subsequent-request recovery, test-noise
thread preservation and single-target fallback passed.

Native CTest: 12/12 (9 existing unit suites, scoped binding test,
new pipeline test, full existing real-model parity harness).
Python unittest: 78 passed, 1 existing skip.
The parity harness uses the sequential reference path when injecting
noise; pipeline-specific qualification instead compares seeded native
PCM with the same runtime in sequential mode.

## Public C ABI paired benchmark

Existing local LiteRT bundle; Linux x86-64; voice Scylla, seed 5,
four Heun steps, 4 targets, 432128 samples (18.005 s at 24 kHz).
The complete test passage is in tests/pipeline_harness.py.
Same runtime per thread count, warm both modes, four paired requests
in AB/BA order. Cold pipelined execution, one-shot ABI synthesis,
stream cancellation and subsequent-request recovery also passed.
All PCM hashes across modes and thread counts:
298f093880ca38b1c8ed8861a6411ca21a9b8806cb54c79f3e2fe5b4d0e8227f.

| Threads per graph | Sequential median total ms | Pipeline median total ms | Sequential first-audio ms | Pipeline first-audio ms |
| --- | ---: | ---: | ---: | ---: |
| 2 | 1926.57 | 1796.18 | 436.97 | 437.97 |
| 4 | 1085.62 | 1018.19 | 252.39 | 248.41 |

Total latency reduction 6.77% and 6.21%, respectively. First audio
effect was small and within run variability. This is one workload
on one machine, not a general performance guarantee. Concurrent graph
execution can increase peak CPU utilization and memory; neither
energy nor mobile thermals have been qualified.

Reproduce with PYTHONPATH=. .venv/bin/python
libscyllasband/tests/pipeline_harness.py --library <library>
--bundle scyllasband/models/litert --threads 2 4 --pairs 4.

No downstream installation, service restart, push, model replacement,
or live voice configuration change. GPU, auto, Android and Apple
remain sequential. No Python backend pipeline has been implemented.

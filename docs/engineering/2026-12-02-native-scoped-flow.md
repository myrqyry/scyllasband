# Native scoped flow input binding — 2026-12-02

Audit #1, native LiteRT CPU slice. Previous verified revision: c921da4.

The unfused vector estimator has 16 inputs. State (noise) and time vary
between synchronous evaluations; the remaining 14 are invariant for one
target. Construct tensor views once and use a distinct binding scope per
target. The signature owns a weak reference to its last successful scope.
Ordinary invocations, a new scope or any failed call force a complete
write. The model mutex covers validation, writes, invocation and output
copy. No caller input pointer is retained by the backend. Cancellation
generation checks still run before every estimator evaluation.

Reuse a single stage-state scratch buffer, with unchanged solver operation
order. Fused graphs and other backend implementations use normal invocation.
GPU/auto LiteRT do not skip transfers until qualified on actual hardware.
Python LiteRT's public SignatureRunner resizes, allocates and calls
SetTensor for every input; its per-signature partial binding path would
require private APIs. It was deliberately not changed.

## Arithmetic and measured writes

For N estimator evaluations, old writes = 16N, scoped writes = 14 + 2N.
Wolfram independently evaluated the linear test-equation stability
polynomials for Euler, Heun, midpoint and classical RK4 and the write
counts. With 16 solver steps: Euler 256 -> 46; Heun/midpoint 512 -> 78;
RK4 1024 -> 142. This is input buffer write count, not inference speed.

The real CPU model regression ran 54 evaluations over 12 targets across
all four solvers (two steps each, Scylla and Ink with different delivery
conditioning). Observed writes: 276 vs 864 full writes (68.06% fewer).
PCM was byte-identical to the full-write path. The test failed before
wiring the scope into the real engine. Additional real model tests cover
ordinary-call invalidation, a failed dynamic input write and subsequent
full rebinding, cancellation between estimator evaluations, and a new
request after cancellation. All passed.

## Independent pre/post comparison

Built c921da4 from git archive separately with the same Release build,
LiteRT library and local bundle. Via the native C ABI, four-step
Euler, Heun, midpoint and RK4 produced byte-identical 52,224-sample
outputs for "Hello. Are you ready?", Scylla, seed 5.

Warm benchmark: same two compiled versions, same CPU device, Ink,
"The clock is ticking. Are you ready?", seed 5, RK4 16 steps, 66,048
samples. One warm-up per version and six paired requests, alternating
AB/BA ordering. All PCM hashes matched.

Baseline times ms: 1499.40, 1467.97, 1474.02, 1561.11, 1611.34, 1494.80.
Scoped times ms: 1454.05, 1497.71, 1461.57, 1511.26, 1509.85, 1643.34.
Medians: 1497.10 vs 1503.78 ms (+0.45%). No meaningful wall-clock
speedup established on this CPU/workload. Model evaluation dominates.
The reduction in actual input writes and stage allocations is verified,
but device-specific latency/energy gains require measurement.

## Full verification

Linux Mint, existing local LiteRT CPU bundle, CPython 3.12.
CTest 11/11 passed (9 unit suites, real binding test, full real-bundle
parity harness). Parity: zero failures, 180 frontend cases, 24 sentence
targets across Scylla/Ink/Max, 13 long-form targets and 1,912,832 samples;
zero relative latent error, identical injected-noise waveform and durations.
Python unittest discovery: 79 run, 78 passed, 1 skipped.

No downstream service restart, installation, model or configuration change.
No push. Continue with vocoder/flow overlap and native cancellation only
after verifying ownership and per-backend concurrency.

# v2 hardening pass — 2026-12-02

Scope: first measured slice of the 100-item external architectural assessment.
Keep the measured-delivery v2 model contract, frozen C ABI, current bundles,
default voice/delivery/pacing and RNG behavior intact. Do not change the live
Aster service configuration or automatically substitute a backend.

## Verified changes

- 70399a8: #3 reuse measured durations only at the exact same boundary;
  #4 reuse a single-word prediction when graph input and override matching
  are equivalent, retaining the reference cache; #21 strip decorative stars
  before dash normalization in native code. Added graph invocation regressions
  and 21 multilingual normalizer fixtures.
- cd38f81: #17 validate declared optional G2P and fused-flow components
  (missing component, wrong inputs, missing artifact) in the native loader.
- c5f8506: expose actual expanded-range flag in native plan JSON, matching
  Python; no control or acoustic behavior changed.

## Verification

Linux Mint, Python 3.12, local LiteRT CPU bundle (existing Oct 12 assets).
Python unittest discovery: 79 tests run, 1 skipped, 78 passed.
Native Release build and CTest: 9/9 suites passed. New focused regressions
were observed failing before implementation. No model files changed.

A pre/post fixed-seed Python synthesis comparison (voice scylla, seed 5,
260 ms punctuation floor, 4 scripts x Standard/High) matched SHA-256 of all
8 raw float PCM buffers and all durations exactly. Timing samples were not
a controlled latency benchmark.

Real native/Python parity harness, voice scylla, existing bundle: 8 sentence
targets and 13 long-form targets had identical durations, injected-noise
latents and waveform (zero relative latent error, infinite audio SNR).
Long-form had 1,912,832 samples, identical target metadata and reproducible
native synthesis. 180 frontend cases had zero normalizer/segment mismatches.

The full harness initially exited nonzero: 5 plan JSON discrepancies and
one Unicode NFC discrepancy. An isolated build of 717aedd reproduced both.
The plan discrepancy was the missing expand_delivery_range field; after
c5f8506 all five real plan comparisons pass. The full acoustic harness was
not rerun after the metadata-only commit. Remaining NFC divergence comes
from native generated Unicode 14.0.0 tables versus Python 3.12 Unicode
15.0.0, reproducible with Nag Mundari combining marks U+1E4EC..U+1E4EF.
Do not silently change the comparator or Unicode baseline without deciding
supported Python/Unicode compatibility and qualifying multilingual behavior.

### Follow-up: Unicode parity resolved

The native baseline is now Unicode 15.0.0, matching the active CPython 3.12
runtime. Regenerated tables with the existing generator, pinned the version
for both generators, and added three Nag Mundari NFC regression fixtures
that failed against the original tables. Regeneration is byte-identical;
both generators reject incompatible Unicode versions before writing.
Python's supported version range is unchanged; exhaustive parity is qualified
against the pinned Unicode database, not every possible Python version.

Fresh full real-bundle harness after all previous changes and this fix:
- 180 frontend cases, zero normalization/segmentation,
  lowercase or NFC mismatches.
- 24 sentence targets across Scylla, Ink and Max;
  matching G2P and durations, zero relative latent error, identical injected-noise audio.
- 13 long-form targets, 1,912,832 samples,
  matching metadata and waveform, reproducible native synthesis.
- Harness exit 0, zero failures. Native CTest 9/9, Python 78 passed/1 skipped.


## Continuation

#1 native LiteRT CPU invariant binding is implemented and qualified; see
`2026-12-02-native-scoped-flow.md` for measurement and limits. Python's
public signature runner still rewrites inputs; do not use private LiteRT
wrapper APIs as a silent substitute. GPU/auto and other backends retain
the full-write behavior.

#2 native bounded flow/vocoder overlap is implemented and qualified as an
opt-in Linux x86-64 LiteRT CPU mode; see
`2026-12-02-native-flow-vocoder-pipeline.md`. Android, GPU/auto and other
backends are not qualified; default execution is sequential.

#13 cooperative cancellation is implemented (417829f); #11 native file
regions and opt-in Android APK loading are implemented and physically qualified.
See the follow-up below and `2026-12-02-native-model-regions.md`.
#12 persistent CPU packed weights are implemented and qualified on Linux
x86-64 with the existing LiteRT 2.3.0 binary via its xnnpack opaque options.
See `2026-12-02-native-persistent-weights.md`. Default remains off.
GPU serialization, Android/APK caching, and bounded cache eviction remain
unqualified. #19 punctuation-duration floor has a size-tagged per-request
C ABI and CLI option, with real CPU LiteRT Python/native PCM parity.
See `2026-12-02-native-punctuation-timing.md`. #18 public multi-record
and tagged group-speak planning, plus the remaining #19 inter-chain
timing control, are implemented in the additive native ABI and CLI.
See `2026-12-02-native-dialogue.md`. #33/35 native model-duration
phone/G2P-word alignment, synchronized audio-event metadata, and
offline SRT/VTT/Audacity exports are implemented. #34 includes the
VRM-1 vowel profile, with sample-indexed Vietnamese tone support.
See `2026-12-02-native-alignment.md`. #34 additional OVR/ARKit/Live2D
profiles are implemented as opt-in sample-indexed heuristic pose
tracks with documented channel names/ranges; see
`2026-12-02-native-viseme-profiles.md`. No claim of anatomically exact
articulation or actual SDK facial tracking. Android detailed text,
records and tagged dialogue wrappers now expose timing and animation
metadata, qualified on physical Pixel 10 Pro with exact PCM, profile
endpoints and cancellation recovery. Apple wrapper source implements
the same controls but requires Apple SDK/device qualification.
See `2026-12-02-mobile-dialogue-alignment.md`. #43/44 local
OpenAI-style WAV/PCM HTTP subset, voice discovery and commit-buffered
WebSocket PCM/VRM streaming are implemented and real-model TCP tested.
#99 new API boundary has opt-in bearer auth, loopback restrictions,
bounded input/admission/audio, serialized worker ownership and
cancellation cleanup. API-only factory excludes legacy Lab/RVC routes.
See `2026-12-02-local-speech-api.md`. #15 explicit Python native C ABI
facade with bounded streaming, native cache/pipeline, alignment and
cancellation is implemented and real CPU LiteRT/CLI tested. API-only
factory can opt in to native, including OVR/ARKit/Live2D tracks and
request-specific cooperative cancellation; verified over real TCP.
See `2026-12-02-python-native-backend.md`. Remaining: pre-commit token
synthesis, Python graph in-flight cancellation on the old backend,
additional audio formats, HTTP disconnect cancellation, full legacy
Lab security audit and Apple qualification. #48/51 local doctor,
streaming benchmark and opt-in per-component graph profiles implemented
for Python and native. Actual CPU LiteRT baseline shows warm flow
estimation dominates; persistent cache helps first request, not warm
throughput. See `2026-12-02-benchmark-profiling.md`.
Varied text and G2P/cache/prefetch/warmup policies (#5/6/8/9):
#5 hash-indexed native caches preserve 256-entry bounds and eviction
semantics. Explicit selective CPU LiteRT graph preparation covers
the controllable startup portion of #8. Twelve novel passages plus
repeat pass verify exact native PCM and identical graph call counts;
preparation shifts startup cost earlier without reducing combined
cold latency. See `2026-12-02-varied-text-warmup.md`. Remaining #6/9
speculative prefetch and memory pressure require further measurements.
Linux residency snapshots show compiled model sharing dominates over
individual bucket wrappers; do not add wrapper eviction as a presumed
memory fix. Prioritize quality-preserving flow improvements and
initialization where evidence supports them.
Keep the existing live Aster/RikkaHub bundle and settings unchanged.
The remaining audit proposals are candidates, not implemented requirements.
No downstream app reinstall, service restart, model replacement or push
was performed in this pass.

### #13: cooperative native cancellation

LiteRT CPU registers LiteRtSetCompiledModelCancellationFunction when
supported. Compiled models retain shared atomic cancellation state, never
an Engine pointer. The callback observes both request-generation cancellation
and the pipeline's request-local speculative stop. A cancellation observed
by the callback maps the SDK's generic invoke failure to CancelledError;
no failed/cancelled output or cached scope is published. All backends now
check cancellation before and after graph creation/invocation. Existing
request generation semantics and ABI layout remain unchanged.

Real vocoder_128 test initially failed (no SDK polls). After implementation
it cancels on the third SDK poll of a single invocation (two prior polls
allowed), reports CancelledError, and resumes with byte-identical PCM.
67 SDK polls across baseline, aborted invocation and recovery. Full CTest
13/13 passed including prior real binding/pipeline/parity tests. Python
78 passed/1 existing skip. Linux x86-64 installed ai-edge-litert 2.3.0,
staged C headers 2.2.0. Android arm64/x86_64 libraries in RikkaHub export
the cancellation symbol; actual Android execution not yet qualified.
Delegated kernels may not poll internally; cancellation is cooperative,
not a guaranteed immediate interruption.

Historical cache blocker (#12): typed CPU/GPU configuration symbols
are absent from the installed Linux and inspected Android SDKs.
Resolved for Linux x86-64 CPU by qualifying the existing xnnpack
opaque options payload with the upstream-documented weight_cache_file_path
key. See the persistent-weights report. GPU/Android cache paths remain
separate unqualified work.

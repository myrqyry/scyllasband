# Reusable native voice preview — 2026-12-02

Continuation of 3cac9ef. The prior GUI rebuilt a full derived model and
created a new native runtime for every A/B or sweep. This pass replaces
that workflow with one private preview-only model and runtime, leaving
static speaker-table export unchanged.

## Graph export and payload

The builder scyllasband.dynamic_conditioning verifies the exact pinned
14-voice v2 manifest, three source graph hashes and voice/language
indices. Inspect all signatures, locate the five GATHER_ND reference
lookups in duration and flow and the independent speaker lookup in each
conditioned graph. Their outputs are float32, produced only by those
operators; remove the producers and make their output tensors ordinary
signature inputs. All unrelated operators and external weight bytes
remain. Repack metadata and relocate external weight offsets once;
do not patch mapped or compiled weights. Check table data equality
across bucket signatures. The private preview bundle carries the
distinct graph contract scyllasband_preview_conditioning_v1, extended
manifest input lists and extracted table NPZ. Ordinary Python runtime
validation rejects this contract. It is not a deployable static voice
bundle and does not change the source. The original maximum bucket uses
unsuffixed component names, included after the first validation failure.

For a design and shared locale, compute exactly the previous reference
interpolation and per-row quantized embedding interpolation on the
host. Dequantize the resulting quantized row using its scale (including
the original scale for endpoint copies) before passing float inputs.
Layout: duration 512+32+32+32+1+320 = 929; estimator
512+32+32+32+1+640 = 1249; vocoder 384. Total 2562 float32
values, 10248 bytes per render. Same identity/prosody/vocoder groups.
Not a new model trained for independent controls.

Additive scyllasband_synthesize_dynamic C ABI (one-shot) and Python
synthesize_conditioned wrapper. Explicit CPU LiteRT preview contract
only; ordinary bundles reject payload, preview renders without payload
fail. Require exactly 2562 finite floats, copy at C entry, borrow the
owned vector under serialized runtime lock and clear pointer on exit
including exceptions. Graph inputs appended in contract order;
flow binding scope keeps conditioning invariant within solver sequence.
Lookahead joins before the payload lifetime ends. No new service route,
arbitrary file download, persistent cache policy, or public streaming
protocol. Trusted local preview caller only. DynamicPreview validates
blend and shared locale; uses parent A as frontend voice ID and records
preview_blend in result metadata; no claim that raw C API independently
knows the provenance of caller-supplied tensors. Model selection remains
explicit. Existing Python/native ordinary paths and static export
unchanged. Preview path has its own graph contract; old libraries
will reject it rather than silently render with the old engine.

## GUI behavior

One private temporary preview bundle built lazily on first compare/sweep,
one native runtime retained on the existing single Studio worker.
Each subsequent comparison/sweep supplies new payloads; graph sessions
reused unless a new bucket is needed. Both parents are rendered via
the exact endpoint conditioning of a design containing that parent.
The output gallery remains separate and publishes only on success.
The previous headless static audition path remains available; GUI does
not silently fall back on preview failure. Export button still uses
the static graph builder, so an exported voice uses the ordinary
native/Python runtime. On exit close the retained native runtime before
deleting temporary files. Temporary output grows with saved session
galleries as before, but no per-preview model copy. Preview runtime
keeps compiled graph memory resident until close; no memory reduction
claim, no hard cancel or continuous slider synthesis. Playback remains
offline WAV gallery. New local launcher library is separate from the
prior binary and only used by Voice Studio.

## Evidence

Red: missing dynamic module; initial converted bundle rejected because
the 1024-frame bucket has unsuffixed graph names; fixed. GUI regression
initially failed because no retained runtime existed. Green: actual
native CPU LiteRT (2 threads) pinned-source qualification. Eight
English/French static-vs-dynamic renders, including endpoints,
independent .25/.75/.5 and vocoder-only. Exact float32 samples
(max absolute error 0.0), phone durations and sample counts. Seven
requests after first: zero graph opens. Separate long Felix/Kincade
blend with native lookahead, 279552 samples in 3 targets, bit-identical
to static export. Invalid length/nonfinite payloads rejected; ordinary
bundle rejects explicit payload; invalid voice in scoped render fails
and next render exact; ordinary synthesize on preview bundle rejects
missing payload. No listening/subjective quality evaluation.

Initial isolated benchmark (not a paired performance comparison):
one-time export + runtime construction 2005ms; first render 1486ms,
5 graph opens; subsequent same-bucket requests 433–538ms, 0 opens.
The follow-up long-form and error qualification ran alongside
regression tests, so its timings are not directly comparable.
Actual graph-session reuse is the primary result, not a realtime
playback claim. All six signature transforms validated structurally;
only exercised buckets are inference-qualified.

Real Tk/Xvfb qualification: initial preview, independent collection
edit, static export comparison exact PCM16, then vocoder sweep on same
retained native runtime, unchanged estimator file mtime and zero new
graph opens. Seven WAVs with fixed identity/prosody and swept vocoder.
GUI test uses real model, not stub inference; no sound-device playback.
113 Python unittest cases, 112 passed, one pre-existing skip.
Tests: tests/qualify_dynamic_conditioning.py and
tests/qualify_voice_studio.py. Linux x86-64 CPU LiteRT only;
no mobile/GPU/Apple qualification or downstream assistant changes.

Final: 23/23 native CTest suites passed (170.33s). Retained
repo-local libscyllasband_preview.so is byte-identical to qualified
build and passed the actual GUI test again. Existing launch-studio.sh
now points to this new library, preserving the earlier binary.

Continuation: local playback, latest-only slider preview and bounded
recording reuse are documented in `2026-12-03-studio-interactive-preview.md`.

# Native phoneme-timed punctuation pauses — 2026-12-02

Audit #19 (punctuation floor portion). Prior checkpoint c5c5716.
Python reference: scyllasband/events.py enforce_punctuation_pause_floor,
engine.py durations, streaming.py _next_target.
Ported exact nominal punctuation table, consecutive-mark maximum,
inverse-speed scaling, half-even frame rounding, max(predicted,floor).
Only punctuation-following silence phones are changed. The floor is
applied during every duration measurement, including candidate target
selection and exact-boundary reuse; the selected durations then drive
flow/frame events and vocoder. No PCM padding for punctuation.
Native uses manifest sample rate/hop (the tested model uses 24000/512).
Validated finite 0..500 and safe frame conversion. Zero is unchanged.

Additive public ScyllasBandTiming v1 size-tagged extension (zero reserved
field), timing_init and synthesize[_stream]_with_timing. Existing request
struct and entry points unchanged; NULL means default. Per-request options
are local, not a mutable runtime-global setter. The current initializer is
a fixed v1 prefix writer; do not grow its write size in future releases.
CLI --punctuation-pause-ms for all synthesis modes. Positive settings
reported in result and chunk metadata. No Android/Apple wrapper changes.

## Verification

Red: new real-model public entry point initially absent. Green: injected
identical noise from NumPy, same float32 speed, four Heun steps, real local
CPU LiteRT bundle. Passage: "Wait, I heard it too; listen: are you sure?
Yes! Well... maybe. We should go now."

| Voice | Speed | Floor ms | Targets | Samples |
| --- | --- | --- | --- | --- |
| scylla | 1 | 0 | 2 | 184832 |
| scylla | 1 | 260 | 2 | 190976 |
| scylla | 0.85 (float32) | 500 | 2 | 260096 |
| ink | 1.5 | 260 | 2 | 125440 |
| max | 1 | 43 | 2 | 179712 |

All exact PCM, phone durations and target metadata matched reference.
At normal speed 260 ms floor added 6144 samples (256 ms total) across
this passage compared with zero; not a promise of 260 ms of actual
silence at every punctuation mark. Legacy calls before/after timed
requests were byte-identical. Streaming and one-shot matched with
shared injected noise. Invalid values, too-small size tags and
nonzero reserved fields rejected before synthesis. Native duration
unit cases cover every nominal punctuation mark, zero, longer
predictions, consecutive marks, modifiers, half-even ties and overflow.
Python unittest: 78 passed, one existing skip.

Inter-chain PCM padding is not implemented here. The native public
text planner generates one chain, unlike Python's multi-record API;
implement #18 before exposing the separate chain pause control.
No downstream installation, model or live voice setting changes.

Final CTest: 15/15 passed, including the real-bundle reference parity harness.
CLI smoke: 52,224 samples, timing metadata confirmed.

Follow-up: #18 and independent inter-chain pauses are implemented in
2026-12-02-native-dialogue.md; the limitations above describe the earlier checkpoint.

# Independent speaker conditioning — 2026-12-02

Continuation of b15c0d1 and 95d900c. Goal: give the local voice designer
separate controls instead of a single ratio for all speaker tables.

## Evidence for the groups

The pinned v2-20261020 14-voice LiteRT export has 98 voice/locale
rows, with 84 reference records in assets/fixed_references.json.
A local schema audit compared every available asset row in both
duration_predictor and vector_estimator: maximum absolute difference
0.0 after conversion to float32 for each of these five tables:

| GATHER_ND operator | Asset field | Shape |
|---|---|---|
| 9 | identity | 98 x 512 |
| 10 | prosody_baseline | 98 x 32 |
| 11 | prosody_delta | 98 x 32 |
| 12 | prosody_feature_mask | 98 x 32 |
| 13 | prosody_confidence | 98 |

The independent direct row-quantized speaker embeddings in the
duration predictor (320) and estimator (640) are grouped with the
identity table; vocoder embedding (384) is separate. This grouping
reflects the graph contract, not a measured perceptual disentanglement.
The locale-specific prosody group includes mask and confidence so
their blend remains coherent with baseline and delta; intermediate
mask values may be fractional, as in previous linked interpolation.
No evidence establishes that these are ideal learned-manifold points.

## Implementation

Blend gains optional identity, prosody and vocoder fractions of parent B.
Each falls back to the original weight if unspecified. Same linear
float32 interpolation and real-space dequantize/requantize of appended
rows; exact endpoints copy the parent's existing rows/scales. Original
trained rows untouched. No new graph format or runtime ABI. Source
manifest/graph fingerprints, shared buffer shape checks, locale
intersection, separate destination and 32-design limit unchanged.
All ratios validated as finite numeric [0,1]; bool and strings rejected.

Recipe/provenance schema 1 retained for linked designs (omits unset
overrides). New schema 2 records optional per-group weights; loader
supports both. Existing schema-1 recipe files remain readable and
linked designs produce the previous outputs. No overwrite behavior
change. Gallery captions display effective group weights. CLI accepts
NAME:A:B:WEIGHT:IDENTITY:PROSODY:VOCODER in addition to legacy format.

GUI adds opt-in Independent ratios, three sliders and a sweep-axis
selector. Linked remains default and disables group sliders; independent
mode disables the master slider. Linked sweep moves all groups together;
axis sweep varies only the selected group with other effective ratios
fixed. Collection edit restores settings. No live model replacement,
online interpolation, hard cancellation, or direct calibrated
pitch/formant/breathiness controls. No extra inference dependencies.

## Actual qualification

Red: unit tests initially fail because overrides and conditioning_weight
are absent. Green: test_voice_studio verifies linked fallback, mixed
recipe roundtrip/schema, invalid overrides and isolated sweep.
Full Python unittest discovery: 113 cases, 112 passed, one existing skip.

Real pinned-source CPU LiteRT test (two threads, seed 5, four Heun
steps) expands seven designs, synthesizes both parents and all seven
designs for two passages (English and French). All ratios 0 reproduce
Scylla exactly; all 1 reproduce Gwen exactly; explicit all .5 overrides
with base .1 reproduce the legacy linked .5 exactly. Each isolated
axis swap changes audio bytes relative to Scylla. Vocoder-only swap
keeps exact phone durations and total sample count, but PCM differs.

| Design | English samples | French samples |
|---|---:|---:|
| Scylla | 64512 | 39936 |
| Gwen | 61952 | 36864 |
| Linked .5 / explicit .5 | 64000 | 38400 |
| Identity B only | 61952 | 36352 |
| Prosody B only | 65024 | 39936 |
| Vocoder B only | 64512 | 39936 |

The real Tk qualification under Xvfb exercises independent ratios
25/75/50, linked/independent mode state, adding/editing collection,
actual preview, separately exported 15-voice bundle PCM16 exact to
preview, and five-point vocoder sweep with identity/prosody held
constant. Seven WAVs produced in sweep (two parents + five points).
No audible naturalness/identity score or sound-device qualification.

Local conditioning-audition/index.html under
scyllasband/models/voice-design-v2 has five clips (Scylla/Gwen and
three isolated changes) and recipe/preview files. Existing launcher
loads updated Python GUI without rebuilding the native library.
No changes to original model, prior derived bundles or live
TTS configuration. No upstream push. Native graph code unchanged,
no redundant native CTest run.

Linked-design regression rerun: all fourteen trained voices and
both endpoints exact, all six legacy hybrid float32 hashes and sample
counts match the prior qualification.

Continuation: private reusable graph inputs and GUI runtime reuse are
implemented and qualified in `2026-12-02-dynamic-conditioning.md`.

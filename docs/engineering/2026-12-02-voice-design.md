# Experimental speaker expansion — 2026-12-02

Previous checkpoint b42c1f8. User goal: increase the variety of actual
speaker identities, not just delivery presets. Existing local ten-voice
v2-20261006 bundle and downstream assistant configuration unchanged.

## Official upgrade

Downloaded the pinned spybyscript/scyllasband v2-20261020-apple LiteRT
bundle into scyllasband/models/qualification-v2-20261020/litert.
228 MiB. Manifest declares the same measured_delivery_v2 graph contract
and fourteen voices, including Thistle, Kincade, Poppy and Priya.
Native doctor passed; all fourteen produced finite, non-silent audio
using our existing native library. Newer v3/v4 remote manifests have
different input contracts and were not downloaded or installed.

## Graph-level experiment

The fixed_references.json asset is not an exposed speaker input. Actual
graph inspection showed:

- Duration and estimator: flattened index voice_id * 7 + language_id
  selects five float32 locale-conditioned tables, dimensions 512,
  32, 32, 32, scalar. Also a separate per-speaker row-quantized int8
  embedding of width 320 (duration) or 640 (estimator).
- Vocoder: a per-speaker row-quantized int8 embedding of width 384.
- Estimator/vocoder signatures share external weight buffers across
  six buckets; all references must be updated consistently.

Wolfram evaluated (1-t)a+tb at t=0 and t=1, yielding a and b,
and derivative b-a. This is linear interpolation, not a claim that
the learned speaker manifold is perceptually linear. We do not normalize
vectors or use slerp without evidence that their norms are irrelevant.
For quantized embeddings, dequantize each parent's row using its own
scale, interpolate in real space, then quantize each appended row
symmetrically with max(abs(row))/127. Original rows, scales and zero
points retained. Endpoints copy exact source rows and scales.

The experimental offline builder scyllasband.voice_blend checks exact
SHA-256 fingerprints of the audited 14-voice manifest and all three
edited graphs, exact voice/language indices, and expected operator/
table contracts. It rejects other revisions, duplicate names, invalid
weights, existing destinations and parents without a shared locale.
Only appends rows; no retraining or waveform mixing. Preserves external
weight bytes and relocates external buffer offsets by aligned shifts;
repackages metadata, appends updated external table buffers, resizes
all shared references, extends negative-index correction constants
and quantization metadata. Original voice IDs stable. New voices
support intersection of parents' advertised locales. Fixed reference
asset remains unchanged/disabled, since those vectors are not runtime
inputs. Voice provenance and output hashes are in voice_blends.json.
No new runtime ABI or model inference dependency; builder requires
NumPy and the installed LiteRT FlatBuffer schema plus flatbuffers.
Not a generic graph editor, arbitrary-speaker cloning or online mixer.

## Reproduce

From repository root, with the 14-voice bundle already present:

    python -m scyllasband.voice_blend \
      --bundle scyllasband/models/qualification-v2-20261020/litert \
      --output scyllasband/models/voice-design-v2/litert \
      --blend silk:scylla:gwen:0.5 \
      --blend ember:scylla:poppy:0.35 \
      --blend dusk:felix:kincade:0.5

Weight specifies fraction of the second parent. 1..32 new entries per
derived bundle; destination must not exist. No automatic installation.
Use the new bundle path explicitly with native or Python runtime.
Experimental voice IDs silk, ember, dusk are local design choices.

## Qualification

Red: missing builder module. First isolated graph expansion rendered
the original speaker but failed for new speaker ID 14 due to an
additional direct embedding lookup in duration/flow. Corrected by
auditing those direct speaker casts and extending the independent
embeddings as well. Qualification script tests/qualify_voice_blends.py
built a 19-entry bundle (14 originals + two endpoint controls + three
intermediates). All fourteen original float32 renders byte-identical
to official 14-voice bundle. Both endpoint controls exact float32 PCM
to parent on English and French passages. Three intermediates produce
deterministic non-silent finite speech, different from both parents;
alignment sample count matches. Actual English/French sample counts:

| Voice | English | French |
|---|---:|---:|
| Silk | 92672 | 38400 |
| Ember | 91136 | 39936 |
| Dusk | 88576 | 37888 |

Built separate practical 17-voice bundle without control aliases,
scyllasband/models/voice-design-v2/litert. Rendered all seventeen
with identical seed 5, 4 Heun steps, native CPU LiteRT (2 threads).
All WAV PCM16 samples match corresponding previous qualification
renders; three French hybrid renders also match. Audition gallery
at scyllasband/models/voice-design-v2/audition/index.html on local
machine includes fourteen trained and three experimental voices,
same English passage and three French samples. No network or autoplay.
105 Python tests passed, one existing skip (106 total); four new
unit tests check exact endpoints, dequantized interpolation error,
and rejection of invalid source/existing output. Native code unchanged
from prior 23/23 CTest checkpoint, not rerun. This is Linux CPU LiteRT
qualification only. No perceptual listening score, speaker recognition
evaluation, arbitrary voice-clone training, GPU/mobile or other
export revision claims. No production installation, model replacement,
distribution or push. User should audition before choosing a live voice.

Continuation: the standalone Voice Studio workflow, recipe files,
A/B and sweep auditions and bundle export are documented in
`2026-12-02-voice-studio.md`.

# Voice Studio: local speaker design

Voice Studio creates experimental speaker identities from two trained
parents. It interpolates the actual model conditioning, not recorded
waveforms. It is not arbitrary-speaker cloning, training, or a calibrated
pitch/formant editor. A numerical parity test does not establish naturalness.

## Requirements and setup

Use Linux x86-64 with Tk, NumPy, LiteRT's FlatBuffer schema and
flatbuffers available in your Python environment, and a native CPU
LiteRT library built from this branch. Install an appropriate local
audio player (paplay, pw-play or aplay) if direct playback is desired.
No server, account, cloud inference or extra model downloads occur
during audition. Download the exact pinned source **once** into a
separate path; follow the [build instructions](integration.md#build-and-smoke-test-a-native-linux-library).

```bash
BUNDLE="$PWD/models-v2-14/litert"
LIB="$PWD/build/native/libscyllasband_native.so"
python -m scyllasband.voice_studio --bundle "$BUNDLE" --library "$LIB" gui
```

The source must match the qualified fourteen-voice
`v2-20261020-apple` LiteRT manifest and conditioned graph fingerprints.
An older ten-voice bundle, derived bundle, or v3/v4 export is rejected.
The source remains unchanged.

## Design and audition

1. Choose two distinct trained parents, a new lowercase voice ID, and
   their shared locale. English dialects may differ, so choose another
   shared language when needed.
2. Set the linked blend (percentage of parent B) or enable independent
   ratios. Identity blends speaker embeddings and locale identity;
   prosody blends reference baseline, delta, feature mask and confidence;
   vocoder blends the waveform decoder's speaker embedding. The groups
   are not guaranteed perceptually independent.
3. Set audition text (1–500 characters), seed, Heun steps (1–16), speed
   (0.5–2). The UI defaults to seed 5, four steps, speed 1.
4. Use **Play current blend**, **Compare A / Blend / B**, or a five-point
   sweep. Select linked or one independent sweep axis. Compare and sweep
   save WAVs to an offline gallery; choose a clip to play directly.
5. Optionally enable **Preview after slider changes**. A 300 ms debounce
   and a latest-only scheduler prevent outdated results from playing.
   Stop cancels pending playback and stops the owned player; an in-flight
   native render may finish silently.
6. Add preferred designs to the collection, save a recipe, and export
   a separate static model. Save galleries explicitly before closing.

The initial audition constructs one private preview-only model and keeps
its compiled sessions resident. Changing a ratio passes 2,562 float32
values (10,248 bytes) rather than rebuilding model weights. Previously
unused buckets may still require setup. The session caches up to 48
clips / 16 MiB of exact WAV bytes, keyed by all effective settings.
Changing only the blend normally regenerates the candidate, not the
cached parents. Closing Studio releases the runtime and temporary
previews. The cache is not persistent storage.

## Portable recipes and static exports

A recipe contains no weights or audio. Schema 1 uses linked weights;
schema 2 allows independent overrides, each falling back to weight.
Each ratio is a finite fraction of parent B in [0,1]; 0 and 1 are exact
parent endpoints when every group matches. Example `designs.json`:

```json
{
  "schema": 2,
  "blends": [
    {"name": "silk", "a": "scylla", "b": "gwen", "weight": 0.5},
    {"name": "ember", "a": "scylla", "b": "poppy", "weight": 0.35},
    {"name": "dusk", "a": "felix", "b": "kincade", "weight": 0.5,
     "identity": 0.25, "prosody": 0.75, "vocoder": 0.5}
  ]
}
```

Headless audition builds a disposable static bundle and saves a
gallery. Export creates a separate ordinary bundle retaining the
fourteen trained identities plus up to 32 custom entries.

```bash
python -m scyllasband.voice_studio --bundle "$BUNDLE" --library "$LIB" \
  audition --recipe designs.json --output audition-new --language en_us \
  --text "Hello there. I have something wonderful to tell you."
python -m scyllasband.voice_studio --bundle "$BUNDLE" --library "$LIB" \
  export --recipe designs.json --output custom-litert
python -m scyllasband speak --bundle custom-litert --voice silk \
  --seed 5 --steps 4 --sampler heun -o silk.wav "Hello world."
```

Recipe and export destinations must be new. The direct builder also
accepts `--blend NAME:A:B:WEIGHT[:IDENTITY:PROSODY:VOCODER]`. Export
writes `voice_blends.json` with provenance; new voices support the
intersection of parent locales. The ordinary runtime consumes static
exports; the experimental private preview graph contract requires the
new explicit native API and is not a distribution format.

## Verification and limitations

All fourteen trained voices and both blend endpoints matched their
original float32 PCM in real-model tests. Three experimental hybrids
rendered reproducibly; split vocoder conditioning preserved durations
on the tested English/French passages. Dynamic vs static conditioning
matched exactly, including a 279,552-sample three-target request with
lookahead. Initial isolated preview setup ~2.01s, first render ~1.49s,
subsequent same-bucket renders ~0.43–0.54s on a Ryzen 7 7700 with
two threads, four Heun steps. These are not universal latency guarantees.

For local qualification (use disposable nonexistent output paths where
required):

```bash
PYTHONPATH=. python tests/qualify_dynamic_conditioning.py --bundle "$BUNDLE" --library "$LIB"
PYTHONPATH=. xvfb-run -a python tests/qualify_voice_studio.py --bundle "$BUNDLE" --library "$LIB"
```

The GUI test uses actual inference and records the playback boundary;
a separate silent WAV tests the real local player. No audible naturalness
score, mobile/GPU/Windows/macOS Studio qualification, continuous
real-time slider synthesis, or arbitrary voice cloning. See the
[engineering index](engineering/README.md) for detailed evidence.

## Multi-parent mixtures and discovery

Use **Multi-parent voice…** to design a two-, three- or four-parent
mixture with linked or independent conditioning groups. Enter relative
weights; each group is normalized to a convex sum of one. Select a
shared audition locale. Save the design to your collection or audition
it first. Double-click a saved mixture to edit it.

**Discover voices…** generates 1–12 seeded candidates using 2–4 trained
parents compatible with the selected language. Familiar, Exploratory
and Balanced use symmetric Dirichlet concentrations 0.25, 1 and 4.
The discovery seed is separate from the synthesis seed. Listen to the
gallery, select a candidate, and use **Add selected design** to retain
it. Edit its independent conditioning later. Candidates are randomly
sampled, not ranked by naturalness or acoustic similarity.

Multi-parent recipes use schema 3; legacy schemas 1 and 2 still work.
For example:

```json
{
  "schema": 3,
  "blends": [
    {
      "name": "trio",
      "parents": ["scylla", "gwen", "poppy"],
      "weights": [0.2, 0.3, 0.5],
      "vocoder": [0.5, 0.25, 0.25]
    }
  ]
}
```

All weight vectors must be nonnegative, finite and sum to one.
Unset group vectors inherit linked weights. Headless audition and
export accept these recipes without a separate command. The existing
two-parent direct builder syntax is unchanged. See
[real-model qualification](engineering/2026-12-03-multi-parent-discovery.md).

## Explore favorites and compare acoustics

After an audition, estimated median pitch, spectral centroid, duration
and voiced-frame fraction appear beside the selected clip and in the
offline gallery. The full descriptive measurements and listening order
are saved as acoustics.json. Discovery places contrasting candidates
earlier, using a fixed acoustic-distance heuristic; it retains all
candidates and does not rank speech quality.

Select a saved collection design (or a custom audition candidate if
nothing is selected in the collection), then choose **Explore selected
favorite…**. Select a common locale, seed, count and neighborhood
strength. This varies the existing parents' convex weights; stronger
values move farther toward random targets, and zero preserves the
source. Independent groups vary separately. Listen and add preferred
variants to the collection, then save/export as usual.

Measurements are estimates of the rendered passage, not speaker
recognition or intelligibility tests. Compare the same text, locale,
seed, steps and speed. See
[measurement method and qualification](engineering/2026-12-03-voice-explorer.md).

## Preference profiles and guided discovery

Select a custom audition clip and open **Voice preferences…**. Mark
Like or Reject, or clear its rating. Review/remove previous ratings in
the dialog. Save a profile to a new JSON file to reuse feedback across
sessions; reopen it in a later session. Listening or collecting a voice
does not implicitly rate it. Profiles store explicit recipe feedback
by locale, not audio or audition text. They are local and portable
between copies of the same qualified source model.

In **Discover voices…**, enable **Use profile likes / rejects**.
Discovery samples a larger pool of recipes, favors mixtures near
liked conditioning and away from rejected conditioning, and keeps
some unbiased exploration. Same-locale feedback only; without relevant
feedback normal seeded discovery is unchanged. It does not change
synthesis parameters or the sound of a rated voice. After rendering,
the acoustic contrast order still helps compare the selected clips.
The guidance is a recipe-space similarity heuristic, not a learned
naturalness score or a guarantee of your taste. See
[algorithm and qualification](engineering/2026-12-03-voice-preferences.md).

## Expressive audition styles

Use **Expression** beside Speed to select Neutral, Soft, Assertive,
Warm, Bright, Lower pitch or Higher pitch. Edit the four native
delivery sliders or optional audio effects. Pitch uses semitones
(-4 to +4); weight, resonance and air are spectral EQ (-6 to +6 dB).
Effects require local FFmpeg; pitch additionally requires its Rubber
Band filter. Neutral and model delivery alone need no FFmpeg.
Air is not breath simulation, and the EQ is not learned formant control.
Save/open a separate style JSON file to retain settings. All clips
in the audition use the same style; the saved preview metadata
records it. Rate custom voices with Neutral to avoid confusing
speaker-conditioning feedback with delivery/effect preferences.

Headless audition accepts `--style STYLE.json`. A static export
contains speaker conditioning only, not a baked effect or default
delivery. To reproduce a styled render programmatically, load the
style and pass its delivery to the ordinary synthesis request,
then apply its optional audio effects:

```python
from scyllasband import SynthesisRequest
from scyllasband.voice_style import load_style, apply_style

style = load_style("style.json")
result = runtime.synthesize(SynthesisRequest(
    "Hello there.", "silk", language="en_us", seed=5,
    steps=4, sampler="heun", delivery=style.delivery()))
audio = apply_style(result.audio, result.sample_rate, style)
```

See [real-model measurements and limits](engineering/2026-12-03-expressive-styles.md).

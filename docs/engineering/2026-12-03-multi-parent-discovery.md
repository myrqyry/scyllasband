# Multi-parent voice design and seeded discovery — 2026-12-03

Continuation of ee752d5 / 7e0605e and the documentation checkpoint
44e9e6b. Adds two-to-four-parent conditioning mixtures and a seeded
local discovery workflow. No native graph, ABI, model download or
runtime-library change.

## Model and compatibility

For each conditioning group, a design specifies a convex weight vector:
finite nonnegative entries summing to one (absolute validation tolerance
1e-12). Every parent is a distinct trained source speaker. Use the
intersection of advertised parent locales, including parents with
zero weights, as the derived voice's supported locale set. The dialog
explicitly displays/selects a shared audition locale. Independent
identity, prosody and vocoder vectors override linked weights; missing
vectors inherit linked values.

Float tables are accumulated in float64 then converted to float32.
One-hot copies retain the exact original representation. With two
nonzero entries the existing interpolation arithmetic is used,
preserving the prior two-parent path. Quantized rows are individually
dequantized with their original scale, mixed, then quantized once.
One-hot rows retain their original quantized bytes and scales.
Dynamic preview and static export use the same shared row mixers;
no chaining of already-quantized intermediate voices. No extrapolation,
norm rescaling, or perceptual disentanglement claim.

Recipe schema 3 supports multi-parent records (parents, weights and
optional group vectors) alongside legacy Blend records. Schema 1 and
2 remain readable and continue to be emitted for legacy-only books.
Static export preserves all original trained voices and the existing
32-design cap. Provenance identifies the exact source graphs and recipes.
Ordinary and dynamic contracts unchanged. Cache keys include actual
parents and effective vectors; exact all-group one-hot aliases reuse
the corresponding trained parent recording.

## User workflow

Multi-parent voice opens a dedicated dialog, separate from the existing
two-parent editor. Choose two, three or four original voices and relative
nonnegative weights. The dialog normalizes each group to 100% (already
normalized recipe values are preserved); all-zero groups are rejected.
Independent mode exposes all three group vectors. Audition creates a
comparison with trained parents. Add/update collection saves the design.
Double-click a collection mixture to reopen its editor.

Discover voices samples 1–12 candidates using 2–4 distinct compatible
trained parents, chosen without replacement within each candidate.
NumPy Generator/PCG64 with the discovery seed provides reproducibility
in the qualified environment. Symmetric Dirichlet concentrations
0.25 / 1 / 4 give Familiar / Exploratory / Balanced exploration.
Candidates are linked by default; edit saved mixtures for independent
groups. A separate synthesis seed controls the audio. Candidate IDs
include the discovery seed and ordinal; replacing a saved ID requires
confirmation. Generate an audition gallery with the candidates and
their original parents; use the clip selector and Add selected design
to retain a favorite. Discovery does not automatically fill the book.
The existing bounded cache and reusable preview sessions are used.
No perceptual ranking, audio embedding model, guaranteed acoustic
diversity, or live slider playback in the multi-parent dialog.

## Qualification

Red: new mixture tests initially failed to import the unimplemented
Mixture type. Four unit tests cover convex interpolation, quantized
endpoint copies, validation, mixed legacy/new recipe roundtrip,
seeded compatible-parent sampling and cache keys.

Actual CPU LiteRT test on qualified 14-voice source and retained native
preview library, 2 threads, seed 5, 4 Heun steps:

| Design | English samples | French samples |
| --- | ---: | ---: |
| 3-parent linked | 58880 | 39424 |
| 4-parent independent | 61440 | 39424 |
| One-hot Gwen | 61952 | 36864 |
| Pair with zero third weight | 64000 | 38400 |
| Legacy pair | 64000 | 38400 |

All five static vs dynamic float32 buffers and phone durations match
exactly in both languages. One-hot Gwen matches trained Gwen; zero-third
pair matches legacy pair. Three/four-parent samples differ from the
tested trio of parent samples and are finite/non-silent.

Real Xvfb GUI qualification constructs and edits a four-parent design,
generates three seeded discovery candidates, renders actual WAVs,
favorites one, exports the collection and independently verifies exact
PCM16 to the audition. Existing GUI regression suite (parent reuse,
latest-only/debounce/Stop, silent local playback, sweep and export)
also passed after shared mixture code changes. Full Python suite:
121 cases, 120 passed and one existing skip. Native code unchanged;
previous native regression checkpoint remains applicable.

No subjective listening claims or new cross-platform qualification.
Existing launcher loads the updated Python modules and retained native
preview library. No changes to live assistant or existing models.

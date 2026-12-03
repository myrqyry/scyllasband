# Acoustic voice exploration — 2026-12-03

Continuation of acd81d7. Add descriptive recording measurements,
contrast-first audition order and seeded variations around a favorite.
No new native model or inference dependencies; NumPy only.

## Acoustic measurements

Analyze the actual stored mono PCM16 WAV at 24 kHz. 60 ms frames,
30 ms hop; active frame RMS >= max(0.001, 5% of maximum frame RMS).
Estimate pitch using overlap-normalized autocorrelation after mean
removal, search lags corresponding to 60–500 Hz, first local peak
above max(0.65, 90% of best local peak), and parabolic refinement.
Median and interquartile range of accepted frame pitch estimates;
unavailable when no pitch frame accepted. Spectral centroid uses
Hann-windowed power spectra of active frames, then median across
frames. Also duration, accepted pitch-frame fraction, active fraction,
RMS dBFS and near-full-scale sample fraction. Silence has null pitch
and centroid. Short clips padded for analysis, not for playback.
Analysis accepts up to 120 seconds per mono 24 kHz WAV.

These are heuristic waveform descriptors, not speaker embeddings,
calibrated vocal attributes, ASR accuracy, naturalness, or a learned
distance model. F0 can exhibit octave errors, and descriptors depend
on passage, synthesis settings, recording quantization and language.
No raw voice identity inference or external service.

All completed galleries contain acoustics.json and descriptive
captions in HTML. The local clip selector displays matching metrics.
Ordinary comparisons preserve their previous order. Discovery and
favorite variations retain every candidate, put candidates before
trained-parent references, and arrange candidates by greedy max-min
Euclidean distance. Deterministic name-ordered ties; initial medoid.
Feature scales are 3*log2(pitch), 2*log2(centroid),
4*log2(duration), 4*voiced_fraction. Missing dimensions are omitted
across the batch, not zero-filled. This is a hand-chosen contrast
heuristic, not quality ranking. All clips already synthesized;
ordering does not reduce that batch's synthesis cost.

## Favorite neighborhood

Explore selected favorite opens a locale, count (1–12), seed and
radius dialog. A selected collection entry takes precedence; otherwise
use the selected custom audition clip. Same distinct trained parents
and common locales as the source. Each linked or independent group
moves from its original vector w toward a seeded Dirichlet(1) target u:
(1-r)w + r*u, r in [0,1]. The L1 change is bounded by 2r, and r=0
preserves the effective weights. Independent groups get independent
targets, linked stays linked. Existing recipe schema 3 and the static
export mechanism work unchanged. This is local, user-directed
exploration, not automatic learning of preferences across sessions.
Save chosen candidates to a recipe to retain them.

## Qualification

Red: test_voice_explorer initially failed to import new module.
Three new unit tests cover 180 Hz tone and silence, deterministic
contrast ordering without discarding voices, and reproducible bounded
favorite variations for all groups. Full Python discovery: 124 tests,
123 passed, one existing skip.

Real native CPU LiteRT + Xvfb test extends existing mixture
qualification: ten English/French static/dynamic renders still exact,
seeded three-candidate audition, recompute descriptors directly from
all actual WAVs, compare gallery/UI contrast order, favorite one,
export exact PCM16, and generate/favorite three nearby variations.
Example discovery candidate metrics on "Hello world.", en_us,
seed 5, four Heun steps:

| Candidate | Estimated pitch Hz | Centroid Hz | Seconds |
| --- | ---: | ---: | ---: |
| discover-13-01 | 193.7 | 412.8 | 1.280 |
| discover-13-02 | 196.2 | 388.8 | 1.280 |
| discover-13-03 | 141.7 | 477.0 | 1.216 |

No perceptual evaluation. Existing pair GUI regression (cache, direct
player silent test, latest-only preview, static export and sweep)
passed. A retained local demo gallery contains Silk, five seed-21
40% neighborhood variants and both parents, with measured descriptors.
No native code changes, no live TTS changes, no push.

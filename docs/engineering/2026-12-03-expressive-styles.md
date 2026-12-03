# Expressive audition styles — 2026-12-03

Continuation of 2420502. Add reusable, user-editable speech delivery
and optional post-synthesis audio effects. The pinned v2 manifest
contains legacy pitch/energy metadata but the ordinary measured-delivery
graph inputs do not expose an independently calibrated pitch or
breathiness tensor. Do not reinterpret the 32-dimensional prosody
reference vectors as known acoustic axes.

## Model delivery and audio effects

VoiceStyle is an immutable validated record. Four native delivery
axes use the already supported model ranges: energy 1.4–2.3, tension
1.0–2.4, valence 1.4–2.2, assertiveness 1.8–2.4 (2 neutral).
No expanded-range override. The Soft and Assertive combinations follow
the upstream model card; Warm and Bright are experimental combinations,
not calibrated perceptual categories.

Post-processing uses the existing local FFmpeg executable, with fixed
numeric filter arguments and no shell, network or downloaded assets.
Pitch is a -4 to +4 semitone control (ratio 2^(semitones/12)), Rubber
Band tempo 1 with formant-preservation mode and quality setting.
Weight is a 220 Hz bass shelf, resonance a 1200 Hz peaking EQ (Q=1),
air a 3500 Hz treble shelf. Each EQ ranges -6 to +6 dB. These names
describe spectral shaping; air is not learned breathiness and resonance
EQ is not vocal-tract/formant synthesis. Formant preservation is a DSP
setting, not proof of unchanged formants.

No effects means exact float32 pass-through and no FFmpeg subprocess.
Effects require installed FFmpeg (Rubber Band support for pitch); missing
capability fails explicitly rather than silently substituting an effect.
Mono 24 kHz float PCM, max 120 seconds input, 30 second process timeout,
finite output, peak attenuation only if peak exceeds 0.99. No loudness
normalization or forced duration padding. Pitch duration is approximately
preserved; sample equality of length is observed for tested audio only.

## Studio and compatibility

Expression button beside Speed opens a compact preset/editor dialog.
Neutral, Soft, Assertive, Warm, Bright, Lower pitch and Higher pitch
presets, independent sliders, custom local schema-1 JSON style save/load.
New file saves are exclusive, old presets are not overwritten.
Current style is applied to all clips in an audition and quick preview;
cache keys include the entire immutable style, so different settings
cannot accidentally play earlier audio. Gallery/preview.json records
the settings; headless audition accepts --style PATH. Existing callers
without a style retain neutral behavior. No per-voice baked style:
ordinary static export still exports only the conditioning recipe.
For reproduction use the same delivery request plus apply_style on
the result; no style is silently applied to exported models or live TTS.
A styled audition cannot be rated into the recipe-only preference
profile; re-audition with Neutral to isolate speaker conditioning.
No changes to native ABI or preview graph format.

## Qualification

Red: test_voice_style failed to import the unimplemented module.
Three unit cases cover neutral exact bypass, range validation, portable
preset roundtrip/exclusive save, cache separation, and real FFmpeg
spectral-shaping direction (skipped if executable unavailable).
Full Python suite: 131 cases, 130 passed, one pre-existing skip.

Real Tk/Xvfb + pinned native CPU LiteRT + existing local FFmpeg:
Silk (Scylla/Gwen 50/50), same English passage, seed 5, 4 Heun steps,
two threads. Neutral WAV matches direct prior synthesis exactly.
Each style differs from neutral, and repeats hit the cache.

| Style | Median pitch estimate Hz | Spectral centroid Hz | Duration s |
| --- | ---: | ---: | ---: |
| Neutral | 215.94 | 576.53 | 3.8613 |
| Native Soft | 192.13 | 544.99 | 3.9040 |
| -3 semitones | 185.16 | 507.11 | 3.8613 |
| +3 semitones | 256.27 | 557.11 | 3.8613 |
| Weight +6 dB | 215.89 | 453.22 | 3.8613 |
| Resonance +6 dB | 217.16 | 686.45 | 3.8613 |
| Air +6 dB | 215.76 | 623.04 | 3.8613 |

F0 estimator may have octave errors; these are descriptive results
for one passage, not accuracy guarantees. No subjective listening
or breathiness/formant calibration. Combined native delivery + pitch
+ air preview matches independently synthesized static export with
the identical DSP settings, byte-for-byte WAV. Gallery metadata and
neutral-only feedback guard tested. Native code unchanged. No live
model replacement or automatic package install.

Existing real pair GUI (cache, playback, sweep and export) and
preference profile/guided discovery regression workflows also passed.

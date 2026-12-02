# Native sample-indexed alignment — 2026-12-02

Audit #33/35 and VRM portion of #34. Previous checkpoint 80c221d.
Reference scyllasband/viseme_alignment.py and planner/streaming.py.
ScyllasBandTimingV2 contains the original timing prefix plus opt-in
alignment and zero reserved2; its separate initializer sets the size.
Original initializer, ABI request/event/audio layouts and defaults
unchanged. Existing timed text, structured-record and tagged-group
entry points accept &timing.base. CLI --alignment.

Phone intervals derive solely from the actual selected integer durations
and manifest latent hop, on the absolute sample clock including chain
padding. Check decoded length exactly; never rescale durations.
Preserve zero-length punctuation/modifier entries. G2P word spans are
derived from each target's Piece.word_phones before the lookahead worker
advances mutable chain state. Owned word/phone snapshots travel with
the prepared target; no concurrent reads of mutable pieces. End trims
trailing punctuation and silence. Carry original record/sentence ID.
Normalized text labels are associated in order if the G2P and normalized
whitespace word counts match. Count agreement is not independently
verified linguistic alignment; count mismatch emits null labels.
No proportional approximation for alignment.

VRM vowel codes match existing Python _code. New per-audio-event
[end_sample, code] events use the actual PCM timeline, including
arbitrary-sample inter-chain padding. Consecutive equal codes merge
within an event. Unsupported mappings yield a null VRM track while
phone/word data remain available. The new representation retains
acoustic tone durations as neutral intervals, unlike the legacy
frame-only Python header's rejection of nonzero tone durations.
Legacy HTTP header unchanged. No claimed exact consonant articulation.

Synchronized alignment is embedded in AUDIO event metadata so it
cannot be delivered out of order relative to the corresponding PCM.
Existing callback thread, cancel semantics and default metadata remain
unchanged. Done sample_count gives exact output length. Optional
one-shot metadata exposes all intervals as JSON.

Offline stdlib module scyllasband.alignment_export validates offsets,
duration-derived intervals and word positions; outputs SRT, WebVTT,
Audacity labels at sentence, word or phone granularity. Requires the
rendered WAV or explicit sample rate; WAV header length/mono check
cannot prove waveform identity. Subtitle times independently rounded
to milliseconds; Audacity nine decimal seconds. Zero-length controls
not exported as cues, and text export refuses null word labels.
No resynthesis, new model dependencies or service.

## Verification

Real model red: missing timing_v2_init. First new integration check
had an incorrect test expectation (12 words for an 11-word dialogue);
corrected to exact expected label list, not a relaxed threshold.
Green: 153,796 PCM samples, Scylla/Ink English/French dialogue,
four targets, two independent 100.1ms transitions, 260ms punctuation
floor, 4 Heun steps and native seed 5. All absolute phone intervals,
11 G2P words, 11 labels and VRM intervals validated against actual
durations and Python _code. One-shot and streaming metadata/PCM exact;
alignment enabled/disabled byte-identical; v1 and v2 disabled behavior
unchanged; invalid extension flags rejected. Single-text labels exact.
Unnormalized Mother-in-law. has three G2P words, all labels null,
audio unchanged. Actual lookahead same PCM/alignment and callback
cancellation recovery. Vietnamese reference has positive-duration tone
tokens; native test validates neutral sample coverage and unchanged PCM.

Export red: missing module; green: six deterministic unittest cases
including fractional-sample boundaries, label escaping, zero-duration
controls, sentence spanning targets, null label rejection and malformed
metadata. Native CLI generated 67,426 samples (24kHz) with two chains;
actual WAV + JSON exported SRT, VTT, Audacity sentence and phone tracks.
SRT example 00:00:00,171–00:00:01,173 Hello world.;
00:00:01,764–00:00:02,511 Are you ready?
All exports derived from the generated metadata and actual WAV.

Native CTest 18/18 passed (149.31 sec), including original full parity
suite and the new alignment test (5.82 sec before adding Vietnamese).
Python unittest 84 passed/1 existing skip (85 total).
Remaining: OVR, ARKit and Live2D profiles; native Android/Apple wrapper
integration and actual downstream animation/playback qualification.
No latency or listener quality claims. No install or push.

Final extended alignment harness (including Vietnamese) passed in 6.24s.
Android ARM64 native engine and JNI cross-build passed; no on-device
alignment wrapper verification. Real CLI sample files retained in the
qualification directory recorded by /tmp/scylla-alignment-cli-dir.

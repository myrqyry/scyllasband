# Additional native animation profiles — 2026-12-02

Audit #34, remaining profiles. Prior checkpoint 7320136.
External interface references:
- Meta native LipSync guide:
  https://developers.meta.com/vr/documentation/native/audio-ovrlipsync-native/
- Meta Voice SDK viseme enum and English phoneme examples:
  https://developers.meta.com/vr/reference/voice/v67/enum_meta_wit_ai_t_t_s_data_viseme/
- Apple ARFaceAnchor.BlendShapeLocation:
  https://developer.apple.com/documentation/arkit/arfaceanchor/blendshapelocation
- Cubism standard parameter names/ranges:
  https://docs.live2d.com/en/cubism-editor-manual/standard-parameter-list/

V3 timing extension appends a three-bit mask and reserved3=0 to the
existing V2 prefix. New fixed-prefix initializer; no existing ABI layout
or initializer changes. Nonzero mask requires alignment. Unknown flags
and nonzero reserved fields rejected. CLI repeatable --viseme-profile
ovr|arkit|live2d|all automatically selects alignment. Default no extra
tracks, original VRM metadata unchanged.

All profiles use the same emitted PCM intervals as the existing
phone alignment. OVR channel order follows the documented 15-viseme
interface. IPA consonants assigned to one-hot viseme classes; vowels
assigned approximately to corresponding mouth shapes. Extended IPA
and acoustic Vietnamese tone choices are local heuristics, not official
SDK prediction. Silence, tone and nonacoustic controls use neutral.
ARKit nine-channel symmetric mouth/jaw pose presets and Live2D two
parameter presets use this class assignment. Fixed coefficients are
local design choices. They do not represent detected facial movement,
coarticulation, a character-specific rig or a trained mouth model.
Live2D form range is [-1,1]; actual geometry depends on the rig.
Full replacement coefficient vectors avoid stale prior pose weights.
Merged events have exclusive absolute end samples; start at audio-event
sample_start; neutral for arbitrary-sample chain padding. Unsupported
phone mapping yields null track. No additional model calls, SDKs or
external inference dependencies. All previous audio and alignment data
stay intact.

## Qualification
Red: public timing_v3_init initially absent.
Real-model CPU LiteRT test: native seed 5, four Heun steps, Scylla/Ink
English/Vietnamese dialogue, 260ms punctuation floor and 100.1ms
inter-chain pause. 141,666 samples. Initial test passed five profile
masks with exact PCM and unchanged V2 alignment, 18 independent
documented phone examples, valid channel names, coefficient ranges,
neutral pauses, merged intervals, and streaming/one-shot agreement.
Expanded test covers all eight masks, representative closure/open/
spread/round presets and real native seeded pipeline/cancellation.

Final expanded profile test passed (7.21s). All eight masks, unchanged
legacy waveform and VRM alignment, full profile timelines, neutral
pauses, seeded native pipeline and cancellation/recovery verified.
A static check of the actual bundle confirmed all 72 single-symbol
phones are assigned exactly one OVR class (not a claim of acoustic
accuracy for every phone). CLI actual 41,984 samples, 15/9/2 channels
and 17/17/16 intervals respectively; WAV length and endpoints agree.
All 19 native CTest suites passed, including original full reference
parity; Python 84 passed/1 existing skip. Android ARM64 native/JNI
cross-build passed. No mobile wrapper changes, actual avatar playback
qualification, downstream installation or push. Temporary CLI
qualification outputs retained in the directory recorded by
/tmp/scylla-viseme-cli-dir.

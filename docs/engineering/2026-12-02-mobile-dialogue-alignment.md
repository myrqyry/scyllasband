# Mobile wrapper dialogue, timing and alignment — 2026-12-02

Previous native checkpoint 5bc488c. No model, native ABI or core graph
changes. Expose existing native V3 timing extensions and record/group
streaming. Android adds ScyllasBandSpeechOptions, ScyllasBandSpeechRecord,
ScyllasBandDetailedAudioChunk, ScyllasBandVisemeProfile and new detailed
text, record and tagged group methods; preserve old API and JNI symbol.
Use same callback bridge with separate detailed listener signature,
owned PCM + parsed JSONObject and original sample rate. Copy record
arrays into owned C++ strings before building borrowed C ABI records;
validate lengths, bounds, and JNI failures. Bound sample count before
conversion to jsize. Keep same cancellation status and caller thread.
Default legacy behavior unchanged. Existing keep rule covers all new
classes. No change to app studio UI or RikkaHub/Aster.

Apple source implementation adds opt-in request controls, copies them in
copyWithZone, supports tagged group requests and structured records
(reusing request objects for per-record fields; common request controls
synthesis). Snapshot request and own record strings through synchronous
native calls. Audio chunks copy corresponding native JSON when detailed.
Existing method signatures preserved. No Apple SDK/compiler/device on
qualification host. Added a source-level qualification program; Apple
build, Swift import and actual audio validation are outstanding.

## Android evidence

Test first: new AlignedDialogueProbe failed Kotlin compilation because
the public APIs were absent. Built all Kotlin library sources and probe
with cached Kotlin 2.3.20 / JVM17 / SDK36; actual JNI cross-built with
installed NDK28.2 and ARM64 LiteRT. Original Gradle/NDK pins unchanged
and full pinned Gradle build not performed. Packaged five existing
uncompressed LiteRT graphs, native engine, JNI, libLiteRt and libc++
into isolated org.scyllasband.dialogueprobe APK. Disposable local signing
key, installed only after checking package absence, no existing app
updated. Native region mode verified. Real device: Pixel 10 Pro.

First probe revealed a test input discrepancy: speaker-only tags inherit
active language. Explicit language on the returning English speaker
made tagged and structured requests semantically identical. Corrected
probe (not altered parser behavior). Real device test then passed
and passed again with supplementary source-character metadata roundtrip:

- 33,280 legacy PCM samples and exact alignment-on PCM parity.
- 107,716 multi-record PCM samples at 24kHz, 4,804 zero-valued samples
  at two chain boundaries (2,402 each); sample offsets and profile
  endpoints checked on all audio callbacks.
- Tagged/structured PCM exact, callback cancellation and exact recovery
  including alignment metadata, caller-thread callback, invalid NaN
  punctuation rejection. Supplementary emoji in source_text roundtripped.
- All three additional animation tracks delivered via real JNI;
  phone/word/VRM metadata follows the existing core schema.
- No actual UI animation/playback scheduling or subjective listening
  test, no GPU/ONNX device claim. No production app install/push.

The unchanged native core's last full run was 19/19 CTest suites at
5bc488c, Python 84 passed and one existing skip. New Android qualification
exercised the actual public wrapper path; Apple source probe not run.

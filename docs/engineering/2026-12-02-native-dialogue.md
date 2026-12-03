# Native dialogue, group-speak and inter-chain timing — 2026-12-02

Audit #18, remaining part of #19, foundation for #33/35.
Prior checkpoint 76360db. Reference: Python planner.py and streaming.py.
Single-text planning delegates to plan_records. Structured record fields
are text, voice, optional language/delivery. Canonical resolved voice,
language and delivery spec (including expanded range) form the chain
key. IDs and source paragraph/record indices match Python, including
empty records that change the chain number but emit no audio. The
existing ChainStream already supports compatible-record boundaries
and retains prefix/vocoder context within each chain. No change to
solver/noise formulas, weights, default delivery or live settings.

Public additive C ABI: ScyllasBandRecord, plan_records_json,
synthesize_records and synthesize_records_stream; plan_group_json,
synthesize_group and synthesize_group_stream (all scyllasband_ prefix).
Structured records use common request speed/steps/sampler/temperature/
seed/normalization, ignoring its text fields. Group uses the same
planner and streamer, with optional defaults and explicit ASCII
tag alphabet matching Python's parser. Per-line default reset, CRLF
and Unicode splitlines semantics. Linear tag scanner avoids recursive
regex stack growth, no repeated copying of the full source per line.
CLI --group and --pause-ms; existing text input remains untagged by default.
ABI request/event/timing structs unchanged. The new inter-chain pause
range is finite 0..60000ms (native safety bound, not an existing Python
limit). No speed scaling. Pad the first audio event in a new spoken chain
with floor(sample_rate * pause_ms / 1000) zero samples, independently
truncating each transition exactly like Python. No leading/trailing
padding. Punctuation-duration floors still affect model conditioning
and are independent. Absolute PCM sample_start, speech_sample_start,
pause_samples and exclusive sample_end in record/group audio metadata;
sample_count in done and render summary. Legacy metadata unchanged.
Every emitted event now checks cancellation, including sequential mode.

## Real-model verification

Red: missing native structured-record symbols, then missing group
symbols. Green: exact plans for normalize on/off, compatible records,
empty input, punctuation-only records, locale aliases, delivery changes,
skipped empty chains, group tags/defaults/inheritance and line resets.
Real bundle CPU LiteRT, Scylla/Ink voices, English/French, four Heun
steps, seed 5, 260ms punctuation floor, identical injected NumPy noise.
Seven input records, five spoken chains, four transitions, eight
synthesis targets. Reference audio and native audio are byte-identical
at each pause setting:

| Inter-chain ms | PCM samples | Added silence samples |
| --- | --- | --- |
| 0 | 297472 | 0 |
| 100.1 | 307080 | 9608 |
| 260 | 322432 | 24960 |

All phone durations and target metadata match, stream and one-shot PCM
match. Each 100.1ms transition = 2402 samples (not a latent frame
multiple). Offsets exactly cover output, added samples are zeros.
Invalid pauses and invalid voice/empty render rejected; cancellation
and recovery tested. Real group rendering and streaming also match
Python exactly. New timing fields are native extensions, not fields
already provided by Python.

No downstream wrapper changes or app install, no push. No word/phone
alignment or viseme output yet, only exact sample offsets for targets.

Final qualification: all 17 native CTest suites passed, including
the original full real-model parity suite and new records/group test.
Native seeded sequential/overlapped multi-record waveforms matched
byte-for-byte, including callback cancellation and recovery. Python
78 passed/1 existing skip. CLI group produced 57,698 samples in two
chains with exactly 2,402 transition samples, WAV length matching
metadata. Android ARM64 native/JNI cross-build passed; no on-device
dialogue wrapper or deployment qualification. Temporary CLI outputs
retained under /tmp/scylla-dialogue*.

# Exact Scylla duration frames → VRM vowel viseme timing

2026-10-23. Additive, bounded metadata to the existing private Scylla Lab
`POST /api/synthesize` WAV response: `X-Scylla-Alignment` is a compact
base64 JSON payload of {v:1,hop:512,total:<frames>,events:[[endFrame,code],...]}.

Code 0 is neutral; 1..5 correspond to VRM `aa,ih,ou,ee,oh`.
The model already predicts integer phone durations, and each decoded duration
frame produces exactly 512 PCM samples at 24 kHz. Intervals are **from the
same actual inference that generated the WAV**, not a second G2P alignment,
not timing inferred by sentence length, and not an audio-spectrum guess.

`scyllasband/viseme_alignment.py` validates the phone/duration contract,
merges adjacent same-viseme intervals, and checks exact total PCM length.
The optional header is omitted if any check fails or exceeds 7200 bytes.
Existing Lab consumers keep receiving the same WAV with no API shape changes.

**Limitations:** The five VRM preset mouth expressions approximate vowel
shapes; for consonants there is no true tongue/lip/jaw rig control (neutral
closes the vowel layer). Fine coarticulation remains an animation problem.
Even accurate predicted phone boundaries do not imply exact physical lip
motion or externally measured acoustic phone onset.

Tested `python3 -m pytest -q tests` and real 24-kHz WAV + metadata through
the isolated Character Stage, with matching sample counts. RVC and other TTS
engines are deliberately left on their existing acoustic-driven visemes
until trustworthy corresponding timing data is available.

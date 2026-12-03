"""VRM-1 vowel viseme intervals from Scylla's *actual generated* phone durations.

Model audio is exactly 512 PCM samples per duration frame at 24 kHz. The
compact payload contains only viseme codes and frame ends (no spoken text).
This is phone-timed lip-sync, not a claim of anatomically exact consonant rigs.
"""
from __future__ import annotations

import base64
import json
from collections.abc import Mapping, Sequence

LATENT_HOP = 512
MAX_HEADER_BYTES = 7200

# VRM vowel presets: neutral 0, aa 1, ih 2, ou 3, ee 4, oh 5.
# Single-symbol IPA phone vocabulary: stress/length modifiers consume zero frames.
_VOWELS = {
    **dict.fromkeys("aæɐɑɒʌ", 1),
    **dict.fromkeys("ɪɛəɚɜᵻ", 2),
    **dict.fromkeys("uʊɯ", 3),
    **dict.fromkeys("ieyøœ", 4),
    **dict.fromkeys("oɔ", 5),
}
# These require additional blendshapes (bilabial closure, labiodental,
# tongue) for exact articulation. Neutral closes the VRM vowel layer.
_CONSONANTS = set("bcdfhjklmnprstvwxyzçðŋɗɟɡɣɲɹɾʁʃʎʐʒʔʝβθ")
_MODIFIERS = set("124567ˈˌː̩̪̃ʲ")
_SILENCE = {"<sil>", "<pad>", "<unk>"}


def _code(phone: str) -> int | None:
    if phone in _VOWELS:
        return _VOWELS[phone]
    if phone in _CONSONANTS or phone in _SILENCE or phone in _MODIFIERS:
        return 0
    if phone.startswith("<pause_") or phone.startswith("<end_") or phone == "<ellipsis>":
        return 0
    return None


def encode_viseme_alignment(chunks: Sequence[Mapping], *, sample_count: int) -> str | None:
    """Produce a bounded base64(JSON) alignment header or no data if the contract differs.

    Metadata must be from precisely the audio being sent; mismatched lengths
    are not silently scaled or passed off as reliable alignment.
    """
    if not chunks or not isinstance(sample_count, int) or sample_count <= 0:
        return None
    events: list[list[int]] = []
    cursor = 0
    for chunk in chunks:
        phones = chunk.get("phones")
        durations = chunk.get("durations")
        if not isinstance(phones, list) or not isinstance(durations, list) or len(phones) != len(durations):
            return None
        for phone, frames in zip(phones, durations):
            if not isinstance(phone, str) or not isinstance(frames, int) or isinstance(frames, bool) or frames < 0:
                return None
            viseme = _code(phone)
            if viseme is None or frames > 1024 or (phone in _MODIFIERS and frames != 0):
                return None
            if not frames:
                continue
            cursor += frames
            if events and events[-1][1] == viseme:
                events[-1][0] = cursor
            else:
                events.append([cursor, viseme])
    if cursor * LATENT_HOP != sample_count or not events:
        return None
    payload = json.dumps({"v": 1, "hop": LATENT_HOP, "total": cursor, "events": events},
                         separators=(",", ":")).encode("ascii")
    encoded = base64.b64encode(payload).decode("ascii")
    return encoded if len(encoded) <= MAX_HEADER_BYTES else None

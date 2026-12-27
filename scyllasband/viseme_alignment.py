"""Canonical timed IPA phoneme stream and viseme projections from Scylla durations.

Model audio is exactly 512 PCM samples per duration frame at 24 kHz.
Consonants are preserved verbatim in the timed canonical ``ipa-v1`` stream
rather than collapsed to ``neutral`` at the source. Edge projection functions
map that stream to ``ovr15`` (full consonant/vowel articulation) or ``vrm6``
(6-preset vowel layer). The compact base64 HTTP header encoding remains
available strictly as a bounded transport boundary.
"""
from __future__ import annotations

import base64
import json
from collections.abc import Mapping, Sequence

SAMPLE_RATE = 24000
LATENT_HOP = 512
MAX_HEADER_BYTES = 7200
TIMING_SOURCE = "tts_durations"
PHONEME_SET = "ipa-v1"

VRM6_NAMES = ("neutral", "aa", "ih", "ou", "ee", "oh")
OVR15_NAMES = (
    "sil", "PP", "FF", "TH", "DD", "kk", "CH", "SS", "nn", "RR",
    "aa", "E", "I", "O", "U",
)

# Single-symbol IPA phone vocabulary: stress/length modifiers consume zero frames.
_VOWELS = {
    **dict.fromkeys("aæɐɑɒʌ", 1),
    **dict.fromkeys("ɪɛəɚɜᵻ", 2),
    **dict.fromkeys("uʊɯ", 3),
    **dict.fromkeys("ieyøœ", 4),
    **dict.fromkeys("oɔ", 5),
}
_CONSONANTS = set("bcdfhjklmnprstvwxyzçðŋɗɟɡɣɲɹɾʁʃʎʐʒʔʝβθ")
_MODIFIERS = set("124567ˈˌː̩̪̃ʲ")
_EVENT_MARKS = frozenset({"<breath>", "<nonverbal>", "<nv>", "<nv_long>"})
_SILENCE = {"<sil>", "<pad>", "<unk>"}

# Canonical IPA -> OVR 15-viseme projection. Every consonant maps to an
# articulatory group rather than collapsing to silence.
_OVR15_MAP: dict[str, str] = {
    # Bilabials
    **dict.fromkeys("pbm", "PP"),
    # Labiodental & bilabial fricatives
    **dict.fromkeys("fvβ", "FF"),
    # Dental fricatives
    **dict.fromkeys("θð", "TH"),
    # Alveolar stops & tap
    **dict.fromkeys("tdɗɾ", "DD"),
    # Velar, palatal & glottal stops/fricatives
    **dict.fromkeys("kɡhxɣʔɟçʝ", "kk"),
    # Postalveolar / retroflex / palatal affricates & fricatives
    **dict.fromkeys("ʃʒʐc", "CH"),
    # Alveolar sibilants
    **dict.fromkeys("sz", "SS"),
    # Nasals & laterals
    **dict.fromkeys("nlŋɲʎ", "nn"),
    # Rhotics
    **dict.fromkeys("rɹʁ", "RR"),
    # Vowels & glides
    **dict.fromkeys("aæɐɑɒʌ", "aa"),
    **dict.fromkeys("ɛəɚɜeøœ", "E"),
    **dict.fromkeys("iɪᵻyj", "I"),
    **dict.fromkeys("oɔ", "O"),
    **dict.fromkeys("uʊɯw", "U"),
}


def _is_silence(phone: str) -> bool:
    return (
        phone in _SILENCE
        or phone.startswith("<pause_")
        or phone.startswith("<end_")
        or phone == "<ellipsis>"
    )


def _is_known_phone(phone: str) -> bool:
    return phone in _VOWELS or phone in _CONSONANTS or phone in _MODIFIERS or phone in _EVENT_MARKS or _is_silence(phone)


def _frames_to_ms(frames: int, sample_rate: int = SAMPLE_RATE) -> float:
    return round(frames * LATENT_HOP * 1000.0 / sample_rate, 3)


def _code(phone: str) -> int | None:
    """Return the VRM-6 integer code (0..5) for a single IPA phone symbol."""
    if phone in _VOWELS:
        return _VOWELS[phone]
    if phone in _CONSONANTS or phone in _MODIFIERS or phone in _EVENT_MARKS or _is_silence(phone):
        return 0
    return None


def _phone_to_vrm6_name(phone: str) -> str:
    code = _code(phone)
    if code is None:
        raise ValueError(f"Unknown IPA phoneme symbol: {phone!r}")
    return VRM6_NAMES[code]


def _phone_to_ovr15_name(phone: str) -> str:
    mapped = _OVR15_MAP.get(phone)
    if mapped is not None:
        return mapped
    if _is_silence(phone) or phone in _MODIFIERS or phone in _EVENT_MARKS:
        return "sil"
    raise ValueError(f"Unknown IPA phoneme symbol: {phone!r}")


def _project_stream(phonemes: Sequence[Mapping], mapper) -> list[dict]:
    visemes: list[dict] = []
    for entry in phonemes:
        sym = entry["sym"]
        start_ms = float(entry["startMs"])
        end_ms = float(entry["endMs"])
        if end_ms <= start_ms:
            raise ValueError(f"Non-monotonic phoneme interval for {sym!r}: {start_ms}..{end_ms}")
        viseme = mapper(sym)
        if visemes and visemes[-1]["viseme"] == viseme and visemes[-1]["endMs"] == start_ms:
            visemes[-1]["endMs"] = end_ms
        else:
            visemes.append({"viseme": viseme, "startMs": start_ms, "endMs": end_ms})
    return visemes


def project_to_vrm6(phonemes: Sequence[Mapping]) -> list[dict]:
    """Project a timed ``ipa-v1`` phoneme stream to VRM-6 viseme intervals."""
    return _project_stream(phonemes, _phone_to_vrm6_name)


def project_to_ovr15(phonemes: Sequence[Mapping]) -> list[dict]:
    """Project a timed ``ipa-v1`` phoneme stream to OVR-15 viseme intervals."""
    return _project_stream(phonemes, _phone_to_ovr15_name)


def extract_timed_phonemes(
    chunks: Sequence[Mapping],
    *,
    sample_count: int,
    sample_rate: int = SAMPLE_RATE,
) -> tuple[list[dict], list[dict]] | None:
    """Validate chunk durations and emit timed ``ipa-v1`` phonemes and words.

    Returns ``(phonemes, words)`` where each phoneme is
    ``{"sym": str, "startMs": float, "endMs": float}`` derived from
    ``hop=512`` at ``sample_rate`` Hz (default 24 kHz). Returns ``None`` if
    metadata disagrees with ``sample_count`` or violates the phone contract.
    """
    if (
        not chunks
        or not isinstance(sample_count, int)
        or isinstance(sample_count, bool)
        or sample_count <= 0
        or not isinstance(sample_rate, int)
        or isinstance(sample_rate, bool)
        or sample_rate <= 0
    ):
        return None
    phonemes: list[dict] = []
    words: list[dict] = []
    cursor = 0
    for chunk in chunks:
        phones = chunk.get("phones")
        durations = chunk.get("durations")
        if not isinstance(phones, list) or not isinstance(durations, list) or len(phones) != len(durations):
            return None
        chunk_spans: list[tuple[str, int, int] | None] = []
        for phone, frames in zip(phones, durations):
            if not isinstance(phone, str) or not isinstance(frames, int) or isinstance(frames, bool) or frames < 0:
                return None
            if not _is_known_phone(phone) or frames > 1024 or ((phone in _MODIFIERS or phone in _EVENT_MARKS) and frames != 0):
                return None
            if not frames:
                chunk_spans.append(None)
                continue
            start_frame = cursor
            cursor += frames
            start_ms = _frames_to_ms(start_frame, sample_rate)
            end_ms = _frames_to_ms(cursor, sample_rate)
            if end_ms <= start_ms:
                return None
            phonemes.append({"sym": phone, "startMs": start_ms, "endMs": end_ms})
            chunk_spans.append((phone, start_frame, cursor))

        raw_word_starts = chunk.get("word_starts")
        if isinstance(raw_word_starts, list) and raw_word_starts:
            if not all(type(w) is int and 0 <= w < len(phones) for w in raw_word_starts):
                return None
            first_idx = next(
                (i for i, p in enumerate(phones) if not _is_silence(p) and p not in _MODIFIERS and p not in _EVENT_MARKS),
                None,
            )
            if first_idx is not None:
                boundaries = sorted({first_idx, *[w for w in raw_word_starts if w > first_idx]})
                boundaries.append(len(phones))
                raw_align_words = chunk.get("alignment", {}).get("words") if isinstance(chunk.get("alignment"), Mapping) else None
                chunk_words: list[dict] = []
                for start_i, end_i in zip(boundaries, boundaries[1:]):
                    spans = [
                        span for i in range(start_i, end_i)
                        if (span := chunk_spans[i]) is not None
                        and not _is_silence(span[0])
                        and span[0] not in _MODIFIERS
                    ]
                    if not spans:
                        continue
                    w_start_ms = _frames_to_ms(spans[0][1], sample_rate)
                    w_end_ms = _frames_to_ms(spans[-1][2], sample_rate)
                    if w_end_ms > w_start_ms:
                        chunk_words.append({"startMs": w_start_ms, "endMs": w_end_ms})
                if isinstance(raw_align_words, list) and len(raw_align_words) == len(chunk_words):
                    for cw, rw in zip(chunk_words, raw_align_words):
                        if isinstance(rw, Mapping) and isinstance(rw.get("text"), str) and rw["text"].strip():
                            cw["text"] = rw["text"].strip()
                words.extend(chunk_words)

    if cursor * LATENT_HOP != sample_count or not phonemes:
        return None
    return phonemes, words


def build_speech_sidecar(
    chunks: Sequence[Mapping],
    *,
    sample_count: int,
    sample_rate: int = SAMPLE_RATE,
    language: str = "en_us",
    viseme_set: str = "ovr15",
) -> dict | None:
    """Build the structured ``speech`` sidecar payload from Scylla chunk durations."""
    if viseme_set not in ("ovr15", "vrm6"):
        raise ValueError(f"Unsupported viseme_set: {viseme_set!r} (expected 'ovr15' or 'vrm6')")
    extracted = extract_timed_phonemes(chunks, sample_count=sample_count, sample_rate=sample_rate)
    if extracted is None:
        return None
    phonemes, words = extracted
    visemes = project_to_ovr15(phonemes) if viseme_set == "ovr15" else project_to_vrm6(phonemes)
    return {
        "language": language,
        "timingSource": TIMING_SOURCE,
        "phonemeSet": PHONEME_SET,
        "visemeSet": viseme_set,
        "words": words,
        "phonemes": phonemes,
        "visemes": visemes,
    }


def encode_viseme_alignment(chunks: Sequence[Mapping], *, sample_count: int) -> str | None:
    """Produce a bounded base64(JSON) VRM-6 transport header or ``None`` on contract mismatch.

    Metadata must be from precisely the audio being sent; mismatched lengths
    are not silently scaled or passed off as reliable alignment.
    """
    extracted = extract_timed_phonemes(chunks, sample_count=sample_count)
    if extracted is None:
        return None
    events: list[list[int]] = []
    cursor = 0
    for chunk in chunks:
        for phone, frames in zip(chunk["phones"], chunk["durations"]):
            if not frames:
                continue
            viseme = _code(phone)
            if viseme is None:
                return None
            cursor += frames
            if events and events[-1][1] == viseme:
                events[-1][0] = cursor
            else:
                events.append([cursor, viseme])
    payload = json.dumps(
        {"v": 1, "hop": LATENT_HOP, "total": cursor, "events": events},
        separators=(",", ":"),
    ).encode("ascii")
    encoded = base64.b64encode(payload).decode("ascii")
    return encoded if len(encoded) <= MAX_HEADER_BYTES else None

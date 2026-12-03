"""Export native sample-indexed alignment without running a model.

Use the exact sample rate of the rendered audio. Subtitle timestamps are
rounded independently from absolute sample indices, not accumulated.
"""
from __future__ import annotations

import argparse
import html
import json
from pathlib import Path
import wave
from collections.abc import Mapping


def _integer(value, name):
    if type(value) is not int or value < 0:
        raise ValueError(f"Invalid {name}: expected a nonnegative integer")
    return value


def _array(value, name):
    if not isinstance(value, list):
        raise ValueError(f"Invalid {name}: expected an array")
    return value


def _object(value, name):
    if not isinstance(value, Mapping):
        raise ValueError(f"Invalid {name}: expected an object")
    return value


def _label(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Cannot export unlabelled words; use phone-level export instead")
    return " ".join(value.split())


def _cues(metadata, level):
    total = _integer(metadata.get("sample_count"), "sample_count")
    chunks = _array(metadata.get("chunks"), "chunks")
    if not total or not chunks:
        raise ValueError("No aligned audio")
    cues, cursor, previous_key = [], 0, None
    completed_keys = set()
    for raw in chunks:
        ch = _object(raw, "chunk")
        start, speech, end, pause = (_integer(ch.get(k), k) for k in
                                      ("sample_start", "speech_sample_start", "sample_end", "pause_samples"))
        if start != cursor or speech != start + pause or not speech <= end <= total:
            raise ValueError("Inconsistent chunk sample timeline")
        al = _object(ch.get("alignment"), "alignment")
        if type(al.get("version")) is not int or al["version"] != 1:
            raise ValueError("Unsupported alignment version")
        hop = _integer(al.get("hop"), "hop")
        if not hop:
            raise ValueError("Invalid hop")
        phones = _array(ch.get("phones"), "phones")
        durations = _array(ch.get("durations"), "durations")
        intervals = _array(al.get("phones"), "phone intervals")
        if len(phones) != len(durations) or len(phones) != len(intervals):
            raise ValueError("Inconsistent phone alignment lengths")
        positions = [speech]
        for phone, duration, span in zip(phones, durations, intervals):
            if not isinstance(phone, str) or not phone or any(c.isspace() for c in phone):
                raise ValueError("Invalid phone label")
            a = positions[-1]
            b = a + _integer(duration, "duration") * hop
            span = _array(span, "phone interval")
            if len(span) != 2 or any(type(x) is not int for x in span) or span != [a, b] or b > end:
                raise ValueError("Phone intervals disagree with durations")
            positions.append(b)
            if level == "phone" and b > a:
                cues.append((a, b, phone))
        if positions[-1] != end:
            raise ValueError("Phones do not cover the decoded audio")
        words = _array(al.get("words"), "words")
        if level != "phone" and not words:
            raise ValueError("Missing word alignment")
        previous_end = 0
        for raw_word in words:
            word = _object(raw_word, "word")
            first = _integer(word.get("phone_start"), "phone_start")
            last = _integer(word.get("phone_end"), "phone_end")
            a = _integer(word.get("sample_start"), "word sample_start")
            b = _integer(word.get("sample_end"), "word sample_end")
            if not previous_end <= first < last <= len(phones) or a != positions[first] or b != positions[last]:
                raise ValueError("Word interval disagrees with phone positions")
            previous_end = last
            if level == "phone":
                continue
            label = _label(word.get("text"))
            if b <= a:
                raise ValueError("Word has no audible duration")
            if level == "word":
                cues.append((a, b, label))
            else:
                record = _integer(word.get("record_index"), "record_index")
                sentence = word.get("sentence_id")
                if not isinstance(sentence, str) or not sentence:
                    raise ValueError("Missing sentence provenance")
                key = (record, sentence)
                if key == previous_key:
                    old_a, _, old_label = cues[-1]
                    cues[-1] = (old_a, b, old_label + " " + label)
                else:
                    if key in completed_keys:
                        raise ValueError("Non-contiguous sentence provenance")
                    completed_keys.add(key)
                    cues.append((a, b, label))
                    previous_key = key
        cursor = end
    if cursor != total or not cues:
        raise ValueError("Alignment does not cover the requested audio")
    return cues


def _timestamp(sample, rate, separator):
    ms = (sample * 1000 + rate // 2) // rate
    hours, rest = divmod(ms, 3600000)
    minutes, rest = divmod(rest, 60000)
    seconds, fraction = divmod(rest, 1000)
    return f"{hours:02}:{minutes:02}:{seconds:02}{separator}{fraction:03}"


def _seconds(sample, rate):
    seconds, fraction = divmod((sample * 10**9 + rate // 2) // rate, 10**9)
    return f"{seconds}.{fraction:09}"


def export_alignment(metadata, sample_rate: int, *, format: str, level: str = "sentence") -> str:
    """Validate generated metadata and return an SRT, WebVTT or Audacity label track.

    Unknown word labels are never guessed. Phone-level export remains available.
    Zero-duration modifiers are preserved in the source JSON, not as label cues.
    """
    if format not in ("srt", "vtt", "audacity") or level not in ("sentence", "word", "phone"):
        raise ValueError("Unsupported alignment format or level")
    rate = _integer(sample_rate, "sample_rate")
    if not rate:
        raise ValueError("Invalid sample_rate")
    cues = _cues(_object(metadata, "metadata"), level)
    if format == "audacity":
        return "".join(f"{_seconds(a, rate)}\t{_seconds(b, rate)}\t{label}\n" for a, b, label in cues)
    blocks = []
    sep = "," if format == "srt" else "."
    for i, (a, b, label) in enumerate(cues, 1):
        begin, end = _timestamp(a, rate, sep), _timestamp(b, rate, sep)
        if begin == end:
            raise ValueError("Cue is shorter than subtitle timestamp resolution; use Audacity or JSON")
        blocks.append(f"{i}\n{begin} --> {end}\n{html.escape(label, quote=False)}")
    return ("WEBVTT\n\n" if format == "vtt" else "") + "\n\n".join(blocks) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--metadata", type=Path, required=True)
    rate = parser.add_mutually_exclusive_group(required=True)
    rate.add_argument("--wav", type=Path, help="Use this rendered WAV's rate and check its sample count")
    rate.add_argument("--sample-rate", type=int, help="Exact rendered audio sample rate")
    parser.add_argument("--format", choices=("srt", "vtt", "audacity"), required=True)
    parser.add_argument("--level", choices=("sentence", "word", "phone"), default="sentence")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        metadata = _object(json.loads(args.metadata.read_text(encoding="utf-8")), "metadata")
        if args.wav:
            with wave.open(str(args.wav), "rb") as wav:
                if wav.getnchannels() != 1:
                    raise ValueError("Alignment export requires a mono WAV")
                if wav.getnframes() != metadata.get("sample_count"):
                    raise ValueError("WAV sample count differs from alignment metadata")
                sample_rate = wav.getframerate()
        else:
            sample_rate = args.sample_rate
        result = export_alignment(metadata, sample_rate, format=args.format, level=args.level)
        if args.output:
            # Never overwrite the input metadata or audio.
            if args.output.resolve() in {p.resolve() for p in (args.metadata, args.wav) if p is not None}:
                raise ValueError("Output must differ from input files")
            args.output.write_text(result, encoding="utf-8")
        else:
            print(result, end="")
    except (ValueError, OSError, wave.Error) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()

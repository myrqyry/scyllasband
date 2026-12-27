"""Measure conversational timing on a real native bundle, not perceived quality.

Developer report: Scylla's Band #general, 2026-11-29 (v5 RC).
Use each voice's supported default locale; these are model-predicted word
intervals, not acoustically forced-aligned measurements.
"""
import argparse
import json
from pathlib import Path

import numpy as np
from scyllasband.cli import write_wav
from scyllasband.native import NativeRuntime, load_library

CASES = (
    "Wait. Hello?",
    "Haha, hello!",
    "Wait.",
    "Hello?",
    "I thought I had forgotten the words, but somehow they came back to me.",
)
VOICES = ("scylla", "max", "poppy", "ink", "priya", "felix")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bundle", type=Path, required=True)
    p.add_argument("--library", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    rows = []
    with NativeRuntime(args.bundle, backend="litert",
                       library=load_library("litert", args.library)) as rt:
        voices = {v["id"]: v for v in rt.manifest["voices"]}
        for voice in VOICES:
            locale = voices[voice]["default_language"]
            for i, text in enumerate(CASES):
                r = rt.render_records(
                    [{"text": text, "voice": voice, "language": locale}],
                    seed=5, steps=4, speed=.85)
                assert np.isfinite(r.audio).all()
                peak = float(np.max(np.abs(r.audio)))
                assert peak > .001 and r.audio.size == r.metadata["sample_count"]
                assert r.sample_rate == 24000
                chunks = r.metadata["chunks"]
                if not all("alignment" in c for c in chunks):
                    raise RuntimeError("Timing qualification requires unjoined sample-indexed word alignment")
                words = [w for c in chunks for w in c["alignment"]["words"]]
                assert words
                assert all(0 <= w["sample_start"] <= w["sample_end"] <= r.audio.size for w in words)
                spans = [round((w["sample_end"] - w["sample_start"]) / 24, 1) for w in words]
                gaps = [round((b["sample_start"] - a["sample_end"]) / 24, 1)
                        for a, b in zip(words, words[1:])]
                assert all(x >= 0 for x in gaps + spans)
                row = dict(voice=voice, locale=locale, text=text,
                           samples=int(r.audio.size), duration_ms=round(r.audio.size / 24, 1),
                           word_spans_ms=spans, word_gaps_ms=gaps,
                           peak=round(peak, 4))
                rows.append(row)
                if i < 2:
                    write_wav(args.output / f"{voice}-{i}.wav", r.audio, r.sample_rate)
                print(json.dumps(row, ensure_ascii=False), flush=True)
        report = dict(graph_contract=rt.manifest["controls"]["graph_input_contract"],
                      engine="native/litert", seed=5, steps=4, speed=.85, cases=rows)
    (args.output / "baseline.json").write_text(json.dumps(report, indent=2) + "\n")
    print(f"Measured {len(rows)} real renders; no subjective timing threshold asserted.")


if __name__ == "__main__":
    main()

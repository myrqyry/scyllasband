"""Portable measured delivery presets and optional offline EQ for v3+ bundles.

These are new audition recipes, not numerical translations of v2 emotions.
Pitch is the model's semitone control, not a second post-processing shift.
"""
from dataclasses import asdict, dataclass
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import numpy as np

from .delivery import DEFAULT_RANGES
from .runtime import SynthesisResult

EQ_RANGES = {name: (-6, 6) for name in ("weight", "resonance", "air")}


@dataclass(frozen=True)
class VoiceStyle:
    intensity: float | None = None
    pace: float | None = None
    pitch: float | None = None
    weight: float = 0
    resonance: float = 0
    air: float = 0

    def __post_init__(self):
        for name, (lo, hi) in {**DEFAULT_RANGES, **EQ_RANGES}.items():
            value = getattr(self, name)
            if value is None and name in DEFAULT_RANGES:
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not lo <= value <= hi:
                raise ValueError(f"{name} must be finite in [{lo}, {hi}]")

    def delivery(self, ranges=None):
        limits = {**DEFAULT_RANGES, **(ranges or {})}
        result = {}
        for name in DEFAULT_RANGES:
            value = getattr(self, name)
            if value is not None:
                lo, hi = limits[name]
                if not lo <= value <= hi:
                    raise ValueError(f"{name} outside this bundle's range [{lo}, {hi}]")
                result[name] = value
        return result

    def has_effects(self):
        return any(getattr(self, key) != 0 for key in EQ_RANGES)


# Audition starting points, not measured emotion equivalences.
STYLE_PRESETS = {
    "Neutral": VoiceStyle(),
    "Soft": VoiceStyle(intensity=-1, pace=-0.5),
    "Assertive": VoiceStyle(intensity=1, pace=0.25),
    "Warm": VoiceStyle(intensity=-0.5, weight=3, air=-2),
    "Bright": VoiceStyle(intensity=0.5, resonance=2, air=3),
    "Lower pitch": VoiceStyle(pitch=-2),
    "Higher pitch": VoiceStyle(pitch=2),
}


def save_style(style, path):
    if not isinstance(style, VoiceStyle):
        raise ValueError("Invalid style")
    path = Path(path)
    with tempfile.TemporaryDirectory(prefix=".scylla-style-", dir=path.parent) as directory:
        stage = Path(directory) / "style.json"
        stage.write_text(json.dumps({"schema": 2, "style": asdict(style)}, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        os.link(stage, path)


def load_style(path):
    path = Path(path)
    if path.stat().st_size > 4096:
        raise ValueError("Style file too large")
    doc = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(doc, dict) and doc.get("schema") == 1:
        raise ValueError("v2 style uses different controls; re-author explicitly for the measured delivery model")
    if (not isinstance(doc, dict) or set(doc) != {"schema", "style"} or type(doc["schema"]) is not int
            or doc["schema"] != 2 or not isinstance(doc["style"], dict)
            or set(doc["style"]) != set(asdict(VoiceStyle()))):
        raise ValueError("Unsupported style schema")
    return VoiceStyle(**doc["style"])


def apply_style(audio, rate, style):
    """Offline, length-preserving spectral EQ only. No effects is exact bypass."""
    x = np.asarray(audio, dtype=np.float32)
    if rate != 24000 or x.ndim != 1 or not x.size or not np.isfinite(x).all():
        raise ValueError("Expected finite mono 24 kHz audio")
    if not style.has_effects():
        return x
    if x.size > rate * 120:
        raise ValueError("Styled auditions limited to 120 seconds")
    exe = shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError("Audio effects require local FFmpeg; model delivery does not")
    filters = []
    if style.weight:
        filters.append(f"bass=f=220:g={style.weight:g}")
    if style.resonance:
        filters.append(f"equalizer=f=1200:t=q:w=1:g={style.resonance:g}")
    if style.air:
        filters.append(f"treble=f=3500:g={style.air:g}")
    try:
        proc = subprocess.run([exe, "-hide_banner", "-loglevel", "error", "-nostdin", "-f", "f32le",
                               "-ar", "24000", "-ac", "1", "-i", "pipe:0", "-af", ",".join(filters),
                               "-f", "f32le", "-ar", "24000", "-ac", "1", "pipe:1"],
                              input=x.astype("<f4", copy=False).tobytes(), capture_output=True, timeout=30)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Local audio effect timed out") from exc
    if proc.returncode:
        raise RuntimeError("Local audio effect failed: " + proc.stderr.decode(errors="replace")[:400])
    y = np.frombuffer(proc.stdout, dtype="<f4").copy()
    if y.shape != x.shape or not np.isfinite(y).all():
        raise RuntimeError("Audio effect changed the sample timeline or produced invalid samples")
    peak = float(np.max(np.abs(y)))
    if peak > .99:
        y *= .99 / peak
    return y


def render_expression(runtime, records, expression, **options):
    """Render an offline audition using the bundle's actual delivery contract.

    Existing per-record overrides are refused rather than silently replaced.
    The runtime itself validates speech-style-specific control availability.
    """
    controls = runtime.manifest["controls"]["delivery"]
    delivery = expression.delivery(controls.get("ranges"))
    prepared = []
    for record in records:
        if any(record.get(key) is not None for key in ("delivery", *DEFAULT_RANGES)):
            raise ValueError("Expression conflicts with explicit record delivery")
        prepared.append({**record, "delivery": delivery or None})
    result = runtime.render_records(prepared, **options)
    audio = apply_style(result.audio, result.sample_rate, expression)
    return SynthesisResult(audio, result.sample_rate, {
        **result.metadata, "expression": {"schema": 2, "style": asdict(expression),
                                          "native_delivery": delivery, "offline_eq": expression.has_effects()}
    })

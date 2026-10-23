"""Delivery requests: energy, tension, valence and assertiveness on 0-4 (2 = neutral).

Requests on the 0-4 scale are clamped into each axis's supported range (DELIVERY_RANGES), where the model renders
reliably. The graphs keep a fifth delivery input from training (whisper); it is always sent as off."""
from __future__ import annotations

import math
from typing import Any, Mapping

DELIVERY_AXES = ("energy", "tension", "valence", "assertiveness")
DELIVERY_RANGES = {"energy": (1.4, 2.3), "tension": (1.0, 2.4), "valence": (1.4, 2.2), "assertiveness": (1.8, 2.4)}


def delivery_range_expanded(value: Mapping[str, Any] | str | None, *, default: bool = False) -> bool:
    """The range marker can be supplied per record/tag, overriding the caller's default."""
    if isinstance(value, str):
        modes = [term.partition("=")[2].strip() for term in value.lower().split(",")
                 if term.strip().startswith("range=")]
        if len(modes) > 1:
            raise ValueError("Delivery range cannot be repeated")
        mode = modes[0] if modes else None
    else:
        mode = value.get("range") if isinstance(value, Mapping) else None
    if mode is None:
        return default
    mode = str(mode).strip().lower()
    if mode in ("expanded", "full", "wide"):
        return True
    if mode in ("standard", "safe", "clamped"):
        return False
    raise ValueError(f"Delivery range must be 'standard' or 'expanded', got {mode!r}")


def resolve_delivery(value: Mapping[str, Any] | str | None = None, *, expand_range: bool = False) -> dict[str, Any]:
    """Resolve defaults without conflating explicit neutral with omitted axes."""
    defaults = dict.fromkeys(DELIVERY_AXES, 2.0)
    if value is None:
        return defaults
    if isinstance(value, str):
        if value.strip().lower() == "auto":
            return dict.fromkeys(DELIVERY_AXES)
        if value.strip().lower() in ("", "neutral"):
            return defaults
        fields: dict[str, Any] = {}
        for part in value.split(","):
            key, sep, raw = part.strip().partition("=")
            if not sep or key in fields:
                raise ValueError("Delivery must contain unique axis=value entries or 'auto'")
            fields[key] = raw.strip()
        value = fields
    expand_range = delivery_range_expanded(value, default=expand_range)
    if isinstance(value, Mapping):
        value = {k: v for k, v in value.items() if k != "range"}
    if isinstance(value, Mapping) and "whisper" in value:
        raise ValueError("Whisper is not supported; remove whisper from the delivery")
    if not isinstance(value, Mapping) or set(value) - set(DELIVERY_AXES):
        raise ValueError(f"Delivery accepts only {', '.join(DELIVERY_AXES)}")
    result = {**defaults, **value}
    for axis in DELIVERY_AXES:
        raw = result[axis]
        if raw is None or (isinstance(raw, str) and raw.lower() == "auto"):
            result[axis] = None
            continue
        if isinstance(raw, bool):
            raise ValueError(f"Delivery {axis} must be a number in [0, 4] or auto")
        try:
            number = float(raw)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Delivery {axis} must be a number in [0, 4] or auto") from exc
        if not math.isfinite(number) or not 0 <= number <= 4:
            raise ValueError(f"Delivery {axis} must be finite and within [0, 4]")
        low, high = (0.0, 4.0) if expand_range else DELIVERY_RANGES[axis]
        result[axis] = min(max(number, low), high)
    return result


def delivery_tensors(value: Mapping[str, Any] | str | None = None, *, expand_range: bool = False):
    import numpy as np
    resolved = resolve_delivery(value, expand_range=expand_range)
    values = np.zeros((1, 5), dtype=np.float32)
    present = np.zeros((1, 5), dtype=np.bool_)
    for index, axis in enumerate(DELIVERY_AXES):
        if resolved[axis] is not None:
            values[0, index] = (resolved[axis] - 2.0) / 4.0
            present[0, index] = True
    present[0, 4] = True   # whisper: always off
    return values, present, resolved


def delivery_spec(value: Mapping[str, Any] | str | None = None, *, expand_range: bool = False) -> str:
    wide = delivery_range_expanded(value, default=expand_range)
    resolved = resolve_delivery(value, expand_range=wide)
    return ("range=expanded," if wide else "") + ",".join(
        f"{key}={'auto' if val is None else val}" for key, val in resolved.items())

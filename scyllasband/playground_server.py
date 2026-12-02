"""Loopback-only Scylla Lab. A separate Tailscale Serve port exposes it only to the user's tailnet."""
from __future__ import annotations

import base64
import binascii
import io
import json
import os
import re
import threading
import time
import wave
from functools import lru_cache
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import numpy as np
from fastapi import FastAPI, HTTPException, Request as WebRequest
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .runtime import ScyllasBandRuntime, SynthesisRequest
from .viseme_alignment import encode_viseme_alignment

MODEL_DIR = Path(__file__).resolve().parent / "models" / "litert"
UI_DIR = Path(__file__).resolve().parent.parent / "playground"
VOXA_STATUS = "http://127.0.0.1:8000/api/voxa/rvc/status"
VOXA_CONVERT = "http://127.0.0.1:8000/api/voxa/rvc/convert"
VOICE_RE = re.compile(r"^[A-Za-z0-9_ ./()\[\]-]+\.pth$")
RUN_LOCK = threading.Lock()
CONVERT_LOCK = threading.Lock()
MAX_WAV_BYTES = 4 * 1024 * 1024


def _safe_model(name: str) -> bool:
    return (isinstance(name, str) and 1 <= len(name) <= 255 and bool(VOICE_RE.fullmatch(name))
            and not name.startswith("/") and all(p not in ("", ".", "..") for p in name.split("/")))


def read_rvc_status() -> dict:
    try:
        with urlopen(VOXA_STATUS, timeout=3) as result:
            raw = result.read(40 * 1024)
        value = json.loads(raw)
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError, json.JSONDecodeError):
        return {}


def get_rvc_models() -> list[str]:
    status = read_rvc_status()
    if status.get("available") is not True or not isinstance(status.get("models"), list):
        return []
    return sorted({m for m in status["models"][:128] if _safe_model(m)})


def pcm_wav(samples, sample_rate: int) -> bytes:
    arr = np.asarray(samples, dtype=np.float32).reshape(-1)
    if not len(arr) or not np.isfinite(arr).all():
        raise ValueError("Synthesis returned invalid audio")
    if len(arr) / sample_rate > 45:
        raise ValueError("Audio exceeds the 45 second playground limit")
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes((np.clip(arr, -1, 1) * 32767).astype("<i2").tobytes())
    return output.getvalue()


def parse_rvc_wav(data: bytes, *, result: bool = False) -> bytes:
    if not data or len(data) > MAX_WAV_BYTES or data[:4] != b"RIFF":
        raise ValueError("Audio must be a bounded PCM WAV")
    try:
        with wave.open(io.BytesIO(data), "rb") as wav:
            channels, width, rate, frames = (
                wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getnframes())
            pcm = wav.readframes(frames)
            if (wav.getcomptype() != "NONE" or width != 2 or
                (channels not in (1, 2) if result else channels != 1) or
                (not 8000 <= rate <= 96000 if result else rate != 24000) or
                frames < rate // 10 or frames / rate > 45 or
                len(pcm) != frames * width * channels):
                raise ValueError("WAV has unsupported channels, rate, duration, or encoding")
    except (EOFError, OSError, wave.Error) as exc:
        raise ValueError("Invalid or truncated WAV") from exc
    return data


class SynthPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=500)
    voice: str = Field(default="scylla", min_length=1, max_length=40)
    language: str | None = None
    delivery: dict[str, float | None] = Field(default_factory=lambda: {
        "energy": 2.0, "tension": 2.0, "valence": 2.0, "assertiveness": 2.0})
    expanded: bool = False
    quality: str = Field(default="standard")
    sampler: str | None = None
    steps: int | None = Field(default=None, ge=1, le=64)
    speed: float = Field(default=1.0, ge=0.5, le=2.0, allow_inf_nan=False)
    seed: int | None = Field(default=None, ge=0, le=2**32 - 1)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0, allow_inf_nan=False)

    @field_validator("text")
    @classmethod
    def meaningful(cls, value: str) -> str:
        if not value.strip() or not any(char.isalpha() for char in value):
            raise ValueError("Enter words to speak")
        return value.strip()

    @field_validator("quality")
    @classmethod
    def valid_quality(cls, value: str) -> str:
        if value not in ("draft", "standard", "high", "ultra"):
            raise ValueError("Unsupported compute preset")
        return value

    @field_validator("sampler")
    @classmethod
    def valid_sampler(cls, value: str | None) -> str | None:
        if value is not None and value not in ("euler", "heun", "midpoint", "rk4"):
            raise ValueError("Unsupported sampler")
        return value

    @field_validator("delivery")
    @classmethod
    def valid_delivery(cls, value: dict[str, float | None]) -> dict[str, float | None]:
        expected = {"energy", "tension", "valence", "assertiveness"}
        if set(value) != expected or any(
            v is not None and (not np.isfinite(v) or not 0 <= v <= 4) for v in value.values()
        ):
            raise ValueError("Specify the four 0–4 delivery axes or null for Auto")
        return value


class ConvertPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    audio_base64: str = Field(min_length=1, max_length=6_000_000)
    model: str = Field(min_length=1, max_length=255)
    transpose: int = Field(default=0, ge=-12, le=12)
    index_ratio: float = Field(default=0.0, ge=0.0, le=1.0, allow_inf_nan=False)
    protect: float = Field(default=0.33, ge=0.0, le=0.5, allow_inf_nan=False)

    @field_validator("audio_base64")
    @classmethod
    def valid_base64(cls, value: str) -> str:
        try:
            if len(base64.b64decode(value, validate=True)) > MAX_WAV_BYTES:
                raise ValueError("Audio exceeds the upload limit")
        except (ValueError, binascii.Error) as exc:
            raise ValueError("Invalid audio encoding") from exc
        return value

    @field_validator("model")
    @classmethod
    def valid_model(cls, value: str) -> str:
        if not _safe_model(value):
            raise ValueError("Invalid RVC model identifier")
        return value


@lru_cache(maxsize=1)
def get_runtime() -> ScyllasBandRuntime:
    return ScyllasBandRuntime.from_bundle(MODEL_DIR, backend="litert")


app = FastAPI(title="Scylla Lab", docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def private_headers(request: WebRequest, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = ("default-src 'self'; connect-src 'self'; "
        "style-src 'self'; script-src 'self'; img-src 'self' data:; "
        "media-src 'self' blob:; base-uri 'none'; frame-ancestors 'none'")
    return response


@app.get("/")
def home():
    return FileResponse(UI_DIR / "index.html", media_type="text/html")


@app.get("/style.css")
def style():
    return FileResponse(UI_DIR / "style.css", media_type="text/css")


@app.get("/app.js")
def script():
    return FileResponse(UI_DIR / "app.js", media_type="text/javascript")

@app.get("/delivery-presets.mjs")
def serve_delivery_presets():
    return FileResponse(UI_DIR / "delivery-presets.mjs", media_type="text/javascript")


@app.get("/comparison.mjs")
def comparison_script():
    return FileResponse(UI_DIR / "comparison.mjs", media_type="text/javascript")


@app.get("/api/status")
def status():
    runtime = get_runtime()
    return {
        "backend": runtime.backend,
        "sample_rate": runtime.sample_rate,
        "voices": [{"id": name, "languages": list(runtime.voice_for_id(name).languages),
                    "default_language": runtime.voice_for_id(name).default_language}
                   for name in runtime.available_voices()],
        "quality": ["draft", "standard", "high", "ultra"],
        "rvc_models": get_rvc_models(),
    }


@app.post("/api/synthesize")
def synthesize(body: SynthPayload):
    if not RUN_LOCK.acquire(blocking=False):
        raise HTTPException(429, detail="Scylla is already generating. Play or save the previous result first.")
    try:
        runtime = get_runtime()
        if body.voice not in runtime.voices:
            raise HTTPException(422, detail="Unknown voice")
        spec = SynthesisRequest(
            text=body.text, voice_id=body.voice, language=body.language,
            delivery=body.delivery, speed=body.speed, seed=body.seed,
            quality=body.quality, steps=body.steps, sampler=body.sampler,
            temperature=body.temperature, expand_delivery_range=body.expanded,
        )
        start = time.monotonic()
        audio = runtime.synthesize(spec)
        result = pcm_wav(audio.audio, audio.sample_rate)
        # The phoneme durations belong to exactly this waveform. Keep older
        # WAV-only clients unchanged; aligned consumers opt in by reading
        # this compact metadata header, with bounded size and fail-closed checks.
        alignment = encode_viseme_alignment(audio.metadata.get("chunks", []),
                                             sample_count=len(audio.audio))
        headers = {
            "X-Scylla-Seconds": str(round(time.monotonic() - start, 2)),
            "X-Scylla-Steps": str(audio.metadata.get("steps", "")),
            "X-Scylla-Sampler": str(audio.metadata.get("sampler", "")),
            "X-Scylla-Seed": str(body.seed) if body.seed is not None else "random",
        }
        if alignment is not None:
            headers["X-Scylla-Alignment"] = alignment
        return Response(content=result, media_type="audio/wav", headers=headers)
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc
    finally:
        RUN_LOCK.release()


@app.post("/api/convert")
def convert(body: ConvertPayload):
    if body.model not in get_rvc_models():
        raise HTTPException(422, detail="RVC voice is not currently available")
    try:
        pcm = parse_rvc_wav(base64.b64decode(body.audio_base64, validate=True))
    except (ValueError, binascii.Error) as exc:
        raise HTTPException(422, detail=str(exc)) from exc
    if not CONVERT_LOCK.acquire(blocking=False):
        raise HTTPException(429, detail="RVC is already processing a clip")
    try:
        payload = json.dumps({
            "audioBase64": base64.b64encode(pcm).decode("ascii"),
            "model": body.model, "transpose": body.transpose,
            "indexRatio": body.index_ratio, "protect": body.protect,
        }).encode()
        request = Request(VOXA_CONVERT, data=payload, headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urlopen(request, timeout=120) as response:
                converted = response.read(MAX_WAV_BYTES + 1)
            return Response(content=parse_rvc_wav(converted, result=True), media_type="audio/wav")
        except (HTTPError, URLError, TimeoutError, ValueError) as exc:
            raise HTTPException(502, detail="Voxa could not convert this clip; the original is still available") from exc
    finally:
        CONVERT_LOCK.release()


# Disabled unless the operator supplies a dedicated local bearer token.
from .speech_api import install_speech_routes

install_speech_routes(app, get_runtime, RUN_LOCK)


def create_api_app() -> FastAPI:
    """API-only deployment, without the Lab UI or unauthenticated legacy routes."""
    service = FastAPI(title="Scylla Local Speech", docs_url=None, redoc_url=None, openapi_url=None)
    native_library = os.environ.get("SCYLLASBAND_NATIVE_LIBRARY")
    cache_dir = os.environ.get("SCYLLASBAND_NATIVE_CACHE_DIR") or None
    pipeline = os.environ.get("SCYLLASBAND_NATIVE_PIPELINE", "0")
    if pipeline not in ("0", "1"):
        raise ValueError("SCYLLASBAND_NATIVE_PIPELINE must be 0 or 1")
    if not native_library and (cache_dir or pipeline == "1"):
        raise ValueError("Native cache/pipeline require SCYLLASBAND_NATIVE_LIBRARY")

    @lru_cache(maxsize=1)
    def native_runtime():
        from .native import NativeScyllasBandRuntime
        return NativeScyllasBandRuntime.from_bundle(MODEL_DIR, library=native_library,
            cache_dir=cache_dir, pipeline=pipeline == "1")

    install_speech_routes(service, native_runtime if native_library else get_runtime, RUN_LOCK)
    return service

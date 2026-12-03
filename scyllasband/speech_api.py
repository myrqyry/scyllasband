"""Opt-in local speech API. Reuses the Lab's runtime and inference lock."""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
import re
import secrets
import threading
import wave
from typing import Literal

import anyio
import numpy as np
from fastapi import Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from .viseme_alignment import LATENT_HOP, _code

MODEL = "scyllasband"
MAX_BODY = 8192
MAX_INPUT = 500
MAX_SECONDS = 45
IO_TIMEOUT = 10
HOST = re.compile(r"(?:localhost|127\.0\.0\.1|\[::1\])(?::[0-9]{1,5})?", re.I)


class SpeechOptions(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    model: Literal["scyllasband"]
    voice: str = Field(min_length=1, max_length=40)
    speed: float = Field(default=1., ge=.5, le=2., allow_inf_nan=False)
    language: str | None = Field(default=None, max_length=32)
    seed: int | None = Field(default=None, ge=0, le=2**32-1)
    punctuation_pause_ms: float = Field(default=0., ge=0., le=500., allow_inf_nan=False)


class StreamSpeechOptions(SpeechOptions):
    viseme_profiles: list[Literal["ovr", "arkit", "live2d"]] = Field(default_factory=list, max_length=3)


class SpeechRequest(SpeechOptions):
    input: str = Field(min_length=1, max_length=MAX_INPUT)
    response_format: Literal["wav", "pcm"] = "wav"


class ClientError(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


def authorize(connection):
    token = os.environ.get("SCYLLASBAND_API_TOKEN", "")
    if len(token) < 32 or not token.isascii() or any(c.isspace() for c in token):
        raise ClientError(503, "Local speech API is disabled")
    headers = connection.headers
    if (connection.client is None or connection.client.host not in ("127.0.0.1", "::1")
            or len(headers.getlist("host")) != 1 or not HOST.fullmatch(headers.get("host", ""))
            or "origin" in headers):
        raise ClientError(403, "Local non-browser clients only")
    auth = headers.getlist("authorization")
    if len(auth) != 1 or not secrets.compare_digest(auth[0].encode("utf-8"), ("Bearer " + token).encode("ascii")):
        raise ClientError(401, "Invalid local bearer token")


def error_response(exc):
    headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
    if exc.status == 401:
        headers["WWW-Authenticate"] = "Bearer"
    return JSONResponse({"error": {"message": exc.message, "type": "invalid_request_error" if exc.status < 500 else "server_error",
                                    "param": None, "code": None}}, status_code=exc.status, headers=headers)


def parse_json(raw):
    try:
        def pairs(items):
            result = {}
            for k, v in items:
                if k in result:
                    raise ValueError("duplicate JSON key")
                result[k] = v
            return result
        value = json.loads(raw, object_pairs_hook=pairs)
        if not isinstance(value, dict):
            raise ValueError("object required")
        return value
    except (ValueError, UnicodeError, RecursionError):
        raise ClientError(400, "Invalid JSON object") from None


async def read_body(request):
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise ClientError(415, "Expected application/json")
    length = request.headers.get("content-length")
    if length is not None and (not length.isascii() or not length.isdigit() or len(length) > 10 or int(length) > MAX_BODY):
        raise ClientError(413, "Request body too large")
    async def read():
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_BODY:
                raise ClientError(413, "Request body too large")
            body.extend(chunk)
        return parse_json(body)
    try:
        return await asyncio.wait_for(read(), IO_TIMEOUT)
    except asyncio.TimeoutError:
        raise ClientError(408, "Request body timeout") from None


def validate(cls, body):
    try:
        return cls.model_validate(body)
    except ValidationError:
        # Do not echo user input or internal validation details.
        raise ClientError(400, "Invalid or unsupported speech options") from None


def audio_parts(runtime, options, text, *, cancel_event=None):
    if not text.strip() or not any(c.isalnum() for c in text) or len(text) > MAX_INPUT:
        raise ClientError(400, "Input must contain speakable text")
    try:
        runtime.voice_for_id(options.voice)
        profiles = getattr(options, "viseme_profiles", [])
        native = getattr(runtime, "implementation", None) == "native"
        if profiles and not native:
            raise ClientError(400, "Animation profiles require the native API runtime")
        extra = dict(alignment=True, viseme_profiles=profiles, cancel_event=cancel_event) if native else {}
        stream = runtime.synthesize_stream(
            [{"text": text, "voice": options.voice, "language": options.language}],
            speed=options.speed, seed=options.seed, punctuation_pause_ms=options.punctuation_pause_ms, **extra)
    except ValueError:
        raise ClientError(400, "Unknown voice, language or invalid speech input") from None
    offset = 0
    try:
        for event in stream:
            if event.type != "audio_chunk":
                continue
            audio = np.asarray(event.audio, dtype=np.float32)
            if event.sample_rate != 24000 or audio.ndim != 1 or not audio.size or not np.isfinite(audio).all():
                raise ClientError(500, "Invalid model audio")
            end = offset + int(audio.size)
            if end > 24000 * MAX_SECONDS:
                raise ClientError(413, "Generated audio exceeds the duration limit")
            # The same audio clock governs the metadata and the signed PCM16 bytes.
            phones = event.metadata.get("phones", [])
            durations = event.metadata.get("durations", [])
            vrm = []
            cursor = offset
            valid = isinstance(phones, list) and isinstance(durations, list) and len(phones) == len(durations)
            if valid:
                for phone, frames in zip(phones, durations):
                    if not isinstance(phone, str) or type(frames) is not int or frames < 0 or frames > 1024:
                        valid = False
                        break
                    code = _code(phone)
                    if code is None:
                        valid = False
                        break
                    cursor += frames * LATENT_HOP
                    if frames:
                        if vrm and vrm[-1][1] == code:
                            vrm[-1][0] = cursor
                        else:
                            vrm.append([cursor, code])
            metadata = {"type":"audio", "sample_rate":24000, "sample_start":offset, "sample_end":end,
                        "encoding":"pcm_s16le", "vrm1":vrm if valid and cursor == end else None}
            if native:
                alignment = event.metadata.get("alignment")
                if (event.metadata.get("sample_start") != offset or event.metadata.get("sample_end") != end
                        or not isinstance(alignment, dict)):
                    raise ClientError(500, "Invalid native alignment")
                metadata["alignment"] = alignment
                metadata["vrm1"] = alignment.get("vrm1")
            pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()
            offset = end
            yield metadata, pcm
        if not offset:
            raise ClientError(400, "Nothing to speak")
    finally:
        stream.close()


def render(runtime, request):
    parts = audio_parts(runtime, request, request.input)
    try:
        raw = b"".join(pcm for _, pcm in parts)
    finally:
        parts.close()
    if request.response_format == "pcm":
        return Response(raw, media_type="application/octet-stream", headers={"Cache-Control":"no-store"})
    output = io.BytesIO()
    with wave.open(output, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(24000)
        f.writeframes(raw)
    return Response(output.getvalue(), media_type="audio/wav", headers={"Cache-Control":"no-store"})


async def ws_json(ws):
    message = await ws.receive()
    if message["type"] == "websocket.disconnect":
        raise WebSocketDisconnect(message.get("code", 1000))
    raw = message.get("text")
    if raw is None or len(raw.encode("utf-8")) > MAX_BODY:
        raise ClientError(413, "Invalid or oversized WebSocket frame")
    return parse_json(raw)


async def send_json(ws, value):
    await asyncio.wait_for(ws.send_json(value), IO_TIMEOUT)


def next_part(iterator):
    return next(iterator, None)


def install_speech_routes(app, get_runtime, run_lock):
    admission = threading.BoundedSemaphore(8)

    def run_locked(fn):
        # The synchronous worker owns the lease, including after an ASGI
        # task cancellation. Never release a model while it is executing.
        if not run_lock.acquire(blocking=False):
            raise ClientError(429, "Speech runtime busy")
        try:
            return fn()
        finally:
            run_lock.release()

    @app.get("/v1/models")
    async def models(request: Request):
        try:
            authorize(request)
            return JSONResponse({"object":"list", "data":[{"id":MODEL,"object":"model","owned_by":"local"}]},
                                headers={"Cache-Control":"no-store"})
        except ClientError as exc:
            return error_response(exc)

    @app.get("/v1/audio/voices")
    async def voices(request: Request):
        try:
            authorize(request)
            def discover():
                runtime = get_runtime()
                data = [{"id":v, "languages":list(runtime.voice_for_id(v).languages),
                         "default_language":runtime.voice_for_id(v).default_language} for v in runtime.available_voices()]
                return JSONResponse({"object":"list","data":data}, headers={"Cache-Control":"no-store"})
            return await anyio.to_thread.run_sync(lambda: run_locked(discover))
        except ClientError as exc:
            return error_response(exc)
        except Exception:
            return error_response(ClientError(500, "Local speech runtime unavailable"))

    @app.post("/v1/audio/speech")
    async def speech(request: Request):
        admitted = False
        try:
            authorize(request)
            admitted = admission.acquire(blocking=False)
            if not admitted:
                raise ClientError(429, "Too many speech requests")
            body = validate(SpeechRequest, await read_body(request))
            return await anyio.to_thread.run_sync(lambda: run_locked(lambda: render(get_runtime(), body)))
        except ClientError as exc:
            return error_response(exc)
        except ValueError:
            return error_response(ClientError(400, "Invalid voice, language or input"))
        except Exception:
            return error_response(ClientError(500, "Local speech synthesis failed"))
        finally:
            if admitted:
                admission.release()

    @app.websocket("/v1/audio/speech/stream")
    async def stream(ws: WebSocket):
        admitted = locked = accepted = False
        iterator = watcher = executor = None
        runtime = None
        stop = threading.Event()

        def cancel_native():
            stop.set()
            if getattr(runtime, "implementation", None) == "native":
                runtime.cancel(cancel_event=stop)
        try:
            authorize(ws)
            admitted = admission.acquire(blocking=False)
            if not admitted:
                raise ClientError(429, "Too many speech requests")
            await ws.accept()
            accepted = True

            async def collect():
                start = await ws_json(ws)
                if start.pop("type", None) != "start":
                    raise ClientError(400, "Expected start")
                options = validate(StreamSpeechOptions, start)
                text = ""
                for _ in range(64):
                    frame = await ws_json(ws)
                    if frame == {"type":"cancel"}:
                        return None, ""
                    if frame == {"type":"commit"}:
                        return options, text
                    if set(frame) != {"type","text"} or frame["type"] != "append" or not isinstance(frame["text"], str):
                        raise ClientError(400, "Expected append, commit or cancel")
                    text += frame["text"]
                    if len(text) > MAX_INPUT:
                        raise ClientError(413, "Input too long")
                raise ClientError(413, "Too many input frames")

            options, text = await asyncio.wait_for(collect(), 30)
            if options is None:
                await send_json(ws, {"type":"cancelled"})
                return
            locked = run_lock.acquire(blocking=False)
            if not locked:
                raise ClientError(429, "Speech runtime busy")

            async def watch():
                # Only a cancellation frame is permitted after commit.
                try:
                    outcome = "cancelled" if await ws_json(ws) == {"type":"cancel"} else "invalid"
                except WebSocketDisconnect:
                    outcome = "disconnected"
                except ClientError:
                    outcome = "invalid"
                cancel_native()
                return outcome

            watcher = asyncio.create_task(watch())
            # Pin the generator and its session calls to one worker. Cleanup
            # is queued on that worker after the last next(), even if the
            # event loop cancels the ASGI task while native inference runs.
            executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="scylla-stream")
            def generate():
                nonlocal runtime
                runtime = get_runtime()
                yield from audio_parts(runtime, options, text, cancel_event=stop)
            iterator = generate()
            total = 0
            while not watcher.done():
                # Do not abandon an active inference call on disconnect: keep
                # the shared runtime lock until it returns. No PCM queue.
                try:
                    part = await asyncio.wrap_future(executor.submit(next_part, iterator))
                except Exception:
                    if watcher.done() and stop.is_set():
                        break
                    raise
                if watcher.done() or part is None:
                    break
                meta, pcm = part
                await send_json(ws, meta)
                await asyncio.wait_for(ws.send_bytes(pcm), IO_TIMEOUT)
                total = meta["sample_end"]
            if watcher.done():
                outcome = watcher.result()
                if outcome == "cancelled":
                    await send_json(ws, {"type":"cancelled","sample_count":total})
                elif outcome == "invalid":
                    raise ClientError(400, "Only cancel is accepted after commit")
            else:
                await send_json(ws, {"type":"done","sample_count":total})
        except WebSocketDisconnect:
            pass
        except (ClientError, ValueError, asyncio.TimeoutError) as exc:
            if accepted:
                try:
                    await send_json(ws, {"type":"error","message":exc.message if isinstance(exc, ClientError) else "Invalid or timed out speech request"})
                except (WebSocketDisconnect, RuntimeError, asyncio.TimeoutError):
                    pass
        except Exception:
            if accepted:
                try:
                    await send_json(ws, {"type":"error","message":"Local speech synthesis failed"})
                except (WebSocketDisconnect, RuntimeError, asyncio.TimeoutError):
                    pass
        finally:
            cleanup = None
            if executor is not None:
                cancel_native()
                def finish_worker():
                    try:
                        if iterator is not None:
                            iterator.close()
                    finally:
                        run_lock.release()
                # Submit directly so a second cancellation cannot cancel
                # the cleanup job or close an executing generator.
                cleanup = executor.submit(finish_worker)
                executor.shutdown(wait=False)
            elif locked:
                run_lock.release()
            try:
                if watcher is not None:
                    watcher.cancel()
                    await asyncio.gather(watcher, return_exceptions=True)
                if cleanup is not None:
                    await asyncio.shield(asyncio.wrap_future(cleanup))
            finally:
                if admitted:
                    admission.release()
                try:
                    await asyncio.wait_for(ws.close(code=1000 if accepted else 1008), IO_TIMEOUT)
                except (WebSocketDisconnect, RuntimeError, asyncio.TimeoutError):
                    pass

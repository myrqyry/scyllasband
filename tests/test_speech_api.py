"""Local API contract: auth and validation before inference, bounded PCM and WS."""
import io
import asyncio
import json
import os
import threading
import unittest
import wave
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from fastapi import FastAPI
from fastapi.testclient import TestClient

from scyllasband.speech_api import install_speech_routes

TOKEN = "test-local-token-not-a-real-secret-0123456789"
HEADERS = {"Authorization": "Bearer " + TOKEN}

class FakeRuntime:
    sample_rate = 24000
    def __init__(self):
        self.calls = 0
    def available_voices(self):
        return ["scylla"]
    def voice_for_id(self, voice):
        if voice != "scylla":
            raise ValueError("unknown")
        return SimpleNamespace(languages=["en_us"], default_language="en_us")
    def synthesize_stream(self, rows, **options):
        self.calls += 1
        self.voice_for_id(rows[0]["voice"])
        yield SimpleNamespace(type="plan")
        yield SimpleNamespace(type="audio_chunk", audio=np.full(1024, .25, np.float32),
            sample_rate=24000, metadata={"phones":["a","<sil>"],"durations":[1,1]})
        yield SimpleNamespace(type="done")

class SpeechApiTest(unittest.TestCase):
    def setUp(self):
        self.runtime = FakeRuntime()
        self.lock = threading.Lock()
        self.env = patch.dict(os.environ, {"SCYLLASBAND_API_TOKEN": TOKEN})
        self.env.start()
        app = FastAPI()
        install_speech_routes(app, lambda: self.runtime, self.lock)
        self.app = app
        self.client = TestClient(app,base_url="http://127.0.0.1",client=("127.0.0.1",12345))
    def tearDown(self):
        self.client.close()
        self.env.stop()
    def post(self, body, headers=HEADERS):
        return self.client.post("/v1/audio/speech",json=body,headers=headers)
    def test_default_disabled_and_auth_before_inference(self):
        body={"model":"scyllasband","voice":"scylla","input":"Hello"}
        with patch.dict(os.environ, {"SCYLLASBAND_API_TOKEN":""}):
            self.assertEqual(self.post(body).status_code,503)
        self.assertEqual(self.post(body,{}).status_code,401)
        self.assertEqual(self.post(body,{**HEADERS,"Origin":"https://evil.example"}).status_code,403)
        self.assertEqual(self.post(body,{**HEADERS,"Host":"evil.example"}).status_code,403)
        self.assertEqual(self.runtime.calls,0)
    def test_wav_and_raw_pcm_exact(self):
        body={"model":"scyllasband","voice":"scylla","input":"Hello","response_format":"wav"}
        r=self.post(body)
        self.assertEqual(r.status_code,200,r.text if r.status_code!=200 else "")
        with wave.open(io.BytesIO(r.content),"rb") as f:
            self.assertEqual((f.getframerate(),f.getnframes(),f.getsampwidth(),f.getnchannels()),(24000,1024,2,1))
            expected=f.readframes(1024)
        raw=self.post(dict(body,response_format="pcm"))
        self.assertEqual(raw.content,expected)
        self.assertEqual(raw.headers["cache-control"],"no-store")
    def test_invalid_body_and_busy(self):
        body={"model":"scyllasband","voice":"scylla","input":"Hello"}
        for patch_body in ({"response_format":"mp3"},{"model":"tts-1"},{"input":"a"*501},{"speed":3},{"instructions":"ignored"}):
            self.assertEqual(self.post(dict(body,**patch_body)).status_code,400)
        self.assertEqual(self.client.post("/v1/audio/speech",headers=HEADERS|{"Content-Type":"application/json"},content=b"x"*9000).status_code,413)
        with self.lock:
            self.assertEqual(self.post(body).status_code,429)
        self.assertEqual(self.runtime.calls,0)
    def test_api_only_factory_has_no_lab_or_conversion_routes(self):
        from scyllasband.playground_server import create_api_app
        with TestClient(create_api_app(),base_url="http://127.0.0.1",client=("127.0.0.1",12345)) as client:
            self.assertEqual(client.get("/v1/models",headers=HEADERS).status_code,200)
            for path in ("/","/api/status","/api/synthesize","/api/convert","/docs","/openapi.json"):
                self.assertEqual(client.get(path,headers=HEADERS).status_code,404)
            self.assertEqual(client.post("/api/synthesize",json={}).status_code,404)

    def test_discovery(self):
        r=self.client.get("/v1/audio/voices",headers=HEADERS)
        self.assertEqual(r.json()["data"][0]["id"],"scylla")
        self.assertEqual(self.client.get("/v1/models",headers=HEADERS).json()["data"][0]["id"],"scyllasband")
    def test_ws_commit_then_synchronized_pcm(self):
        with self.client.websocket_connect("ws://127.0.0.1/v1/audio/speech/stream",headers=HEADERS) as ws:
            ws.send_json({"type":"start","model":"scyllasband","voice":"scylla"})
            ws.send_json({"type":"append","text":"Hel"})
            ws.send_json({"type":"append","text":"lo."})
            self.assertEqual(self.runtime.calls,0)
            ws.send_json({"type":"commit"})
            header=ws.receive_json()
            self.assertEqual(header["type"],"audio")
            self.assertEqual(header["sample_start"],0)
            self.assertEqual(header["sample_end"],1024)
            self.assertEqual(header["vrm1"],[[512,1],[1024,0]])
            self.assertEqual(len(ws.receive_bytes()),2048)
            self.assertEqual(ws.receive_json(),{"type":"done","sample_count":1024})
    def test_ws_cancel_during_model_call_preserves_lock_and_recovery(self):
        entered, release = threading.Event(), threading.Event()
        original = self.runtime.synthesize_stream
        def slow(rows, **options):
            entered.set()
            if not release.wait(5):
                raise RuntimeError("test inference gate timed out")
            yield from original(rows, **options)
        self.runtime.synthesize_stream = slow
        body={"model":"scyllasband","voice":"scylla","input":"Hello"}
        with self.client.websocket_connect("ws://127.0.0.1/v1/audio/speech/stream",headers=HEADERS) as ws:
            try:
                ws.send_json({"type":"start","model":"scyllasband","voice":"scylla"})
                ws.send_json({"type":"append","text":"Hello"})
                ws.send_json({"type":"commit"})
                self.assertTrue(entered.wait(3))
                ws.send_json({"type":"cancel"})
                self.assertEqual(self.post(body).status_code,429)
            finally:
                release.set()
            self.assertEqual(ws.receive_json(),{"type":"cancelled","sample_count":0})
        self.runtime.synthesize_stream = original
        self.assertEqual(self.post(body).status_code,200)
    def test_asgi_task_cancel_does_not_release_live_inference(self):
        entered, release = threading.Event(), threading.Event()
        original = self.runtime.synthesize_stream
        def slow(rows, **options):
            entered.set()
            if not release.wait(5):
                raise RuntimeError("test inference gate timed out")
            yield from original(rows, **options)
        self.runtime.synthesize_stream = slow

        async def scenario():
            scope={"type":"websocket","asgi":{"version":"3.0","spec_version":"2.4"},
                   "scheme":"ws","path":"/v1/audio/speech/stream","raw_path":b"/v1/audio/speech/stream",
                   "query_string":b"","root_path":"","client":("127.0.0.1",12345),"server":("127.0.0.1",80),
                   "headers":[(b"host",b"127.0.0.1"),(b"authorization",HEADERS["Authorization"].encode())],
                   "subprotocols":[]}
            queue=asyncio.Queue()
            await queue.put({"type":"websocket.connect"})
            for value in ({"type":"start","model":"scyllasband","voice":"scylla"},
                          {"type":"append","text":"Hello"},{"type":"commit"}):
                await queue.put({"type":"websocket.receive","text":json.dumps(value)})
            async def send(message): pass
            task=asyncio.create_task(self.app(scope,queue.get,send))
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait,3))
                task.cancel()
                # Give cancellation a chance to reach finally while inference
                # is still blocked. The shared lock must stay owned by it.
                await asyncio.sleep(.05)
                self.assertTrue(self.lock.locked())
                self.assertFalse(task.done(), "ASGI handler abandoned active inference")
            finally:
                release.set()
                try: await asyncio.wait_for(task,3)
                except asyncio.CancelledError: pass
            self.assertFalse(self.lock.locked())
        asyncio.run(scenario())
    def test_ws_rejects_unauthorized_and_oversize(self):
        from starlette.websockets import WebSocketDisconnect
        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect("ws://127.0.0.1/v1/audio/speech/stream"):
                pass
        with self.client.websocket_connect("ws://127.0.0.1/v1/audio/speech/stream",headers=HEADERS) as ws:
            ws.send_json({"type":"start","model":"scyllasband","voice":"scylla"})
            ws.send_json({"type":"append","text":"x"*501})
            self.assertEqual(ws.receive_json()["type"],"error")
        self.assertEqual(self.runtime.calls,0)
    def test_chunked_body_limit_and_duplicate_json(self):
        headers=HEADERS|{"Content-Type":"application/json"}
        r=self.client.post("/v1/audio/speech",headers=headers,content=iter([b"x"*5000,b"x"*4000]))
        self.assertEqual(r.status_code,413)
        r=self.client.post("/v1/audio/speech",headers=headers,content=b'{"model":"scyllasband","input":"one","input":"two","voice":"scylla"}')
        self.assertEqual(r.status_code,400)
        self.assertEqual(self.runtime.calls,0)
    def test_python_backend_rejects_native_only_profiles_without_synthesis(self):
        with self.client.websocket_connect("ws://127.0.0.1/v1/audio/speech/stream",headers=HEADERS) as ws:
            ws.send_json({"type":"start","model":"scyllasband","voice":"scylla","viseme_profiles":["ovr"]})
            ws.send_json({"type":"append","text":"Hello"})
            ws.send_json({"type":"commit"})
            self.assertEqual(ws.receive_json(),{"type":"error","message":"Animation profiles require the native API runtime"})
        self.assertEqual(self.runtime.calls,0)
    def test_native_factory_no_fallback_on_invalid_library(self):
        from scyllasband.playground_server import create_api_app
        with patch.dict(os.environ,{"SCYLLASBAND_NATIVE_LIBRARY":"/nonexistent/scyllasband.so"}):
            with TestClient(create_api_app(),base_url="http://127.0.0.1",client=("127.0.0.1",12345)) as client:
                r=client.post("/v1/audio/speech",json={"model":"scyllasband","voice":"scylla","input":"Hello"},headers=HEADERS)
                self.assertEqual(r.status_code,500)
    def test_ws_cancel_before_commit(self):
        with self.client.websocket_connect("ws://127.0.0.1/v1/audio/speech/stream",headers=HEADERS) as ws:
            ws.send_json({"type":"start","model":"scyllasband","voice":"scylla"})
            ws.send_json({"type":"cancel"})
            self.assertEqual(ws.receive_json()["type"],"cancelled")
        self.assertEqual(self.runtime.calls,0)

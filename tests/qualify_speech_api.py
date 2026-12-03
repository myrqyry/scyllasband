"""Isolated real TCP HTTP/WS qualification using the installed LiteRT bundle.

Requires server and server-test extras. No permanent listener or credentials.
"""
import io
import json
import os
import secrets
import socket
import threading
import time
import urllib.request
import urllib.error
import wave

import numpy as np
import uvicorn
from websockets.sync.client import connect

from scyllasband.playground_server import create_api_app, get_runtime
from scyllasband.runtime import SynthesisRequest

def main():
    native_library = os.environ.get("SCYLLASBAND_NATIVE_LIBRARY")
    token = secrets.token_urlsafe(32)
    os.environ["SCYLLASBAND_API_TOKEN"] = token
    headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
    sock = socket.socket()
    sock.bind(("127.0.0.1",0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create_api_app(), host="127.0.0.1", port=port,
        proxy_headers=False, access_log=False, log_level="warning",
        ws_max_size=8192, ws_max_queue=4, limit_concurrency=16))
    worker = threading.Thread(target=lambda: server.run(sockets=[sock]),daemon=True)
    worker.start()
    url = f"http://127.0.0.1:{port}"
    payload = {"model":"scyllasband","voice":"scylla","seed":5,"input":"Hello world. Are you ready? The clock is ticking.","response_format":"wav"}
    def http(path, body=None, auth=True):
        req=urllib.request.Request(url+path, data=None if body is None else json.dumps(body).encode(),
            headers=headers if auth else {"Content-Type":"application/json"})
        with urllib.request.urlopen(req,timeout=60) as response:
            return response.read()
    def ws():
        return connect(f"ws://127.0.0.1:{port}/v1/audio/speech/stream",
            additional_headers={"Authorization":"Bearer "+token},open_timeout=10,close_timeout=5,max_size=4*1024*1024)
    try:
        deadline=time.monotonic()+10
        while not server.started:
            if not worker.is_alive() or time.monotonic()>deadline: raise RuntimeError("Server did not start")
            time.sleep(.05)
        try: http("/v1/audio/speech",payload,auth=False)
        except urllib.error.HTTPError as e: assert e.code==401
        else: raise AssertionError("Unauthenticated synthesis succeeded")
        voice_list=json.loads(http("/v1/audio/voices"))["data"]
        assert "scylla" in [v["id"] for v in voice_list]
        data=http("/v1/audio/speech",payload)
        with wave.open(io.BytesIO(data),"rb") as f:
            assert (f.getframerate(),f.getsampwidth(),f.getnchannels())==(24000,2,1)
            pcm=f.readframes(f.getnframes())
        raw=http("/v1/audio/speech",dict(payload,response_format="pcm"))
        assert pcm==raw
        request=SynthesisRequest(text=payload["input"],voice_id="scylla",seed=5)
        if native_library:
            from scyllasband import NativeScyllasBandRuntime
            from scyllasband.playground_server import MODEL_DIR
            with NativeScyllasBandRuntime.from_bundle(MODEL_DIR,library=native_library) as rt:
                direct=rt.synthesize(request,alignment=True,viseme_profiles=("ovr","arkit","live2d"))
        else:
            direct=get_runtime().synthesize(request)
        expected=(np.clip(direct.audio,-1,1)*32767).astype("<i2").tobytes()
        assert raw==expected
        with ws() as conn:
            start={"type":"start","model":"scyllasband","voice":"scylla","seed":5}
            if native_library: start["viseme_profiles"]=["ovr","arkit","live2d"]
            conn.send(json.dumps(start))
            for fragment in (payload["input"][:14],payload["input"][14:]):
                conn.send(json.dumps({"type":"append","text":fragment}))
            conn.send('{"type":"commit"}')
            parts=[]; offset=0; tracks=0
            while True:
                h=json.loads(conn.recv(timeout=60))
                if h["type"]=="done":
                    assert h["sample_count"]==offset
                    break
                assert h["type"]=="audio",h
                assert h["sample_start"]==offset and h["sample_rate"]==24000
                audio=conn.recv(timeout=10)
                assert isinstance(audio,bytes) and len(audio)==2*(h["sample_end"]-offset)
                events=h["vrm1"]
                assert events and events[-1][0]==h["sample_end"]
                assert all(a[0]<b[0] for a,b in zip(events,events[1:]))
                if native_library:
                    alignment=h["alignment"]
                    assert alignment==direct.metadata["chunks"][tracks]["alignment"]
                    for name in ("ovr","arkit","live2d"):
                        assert alignment[name]["events"][-1][0]==h["sample_end"]
                offset=h["sample_end"]; parts.append(audio); tracks+=1
            assert b"".join(parts)==pcm
        # Cancellation during a multi-target request; no following speech.
        with ws() as conn:
            conn.send(json.dumps({"type":"start","model":"scyllasband","voice":"scylla","seed":5}))
            conn.send(json.dumps({"type":"append","text":"Hello world. Are you ready? The clock is ticking. We should leave now. "*5}))
            conn.send('{"type":"commit"}')
            h=json.loads(conn.recv(timeout=60)); assert h["type"]=="audio",h
            first=conn.recv(timeout=10); assert isinstance(first,bytes)
            conn.send('{"type":"cancel"}')
            while True:
                h=json.loads(conn.recv(timeout=60))
                if h["type"]=="cancelled": break
                assert h["type"]=="audio",h
                assert isinstance(conn.recv(timeout=10),bytes)
        assert http("/v1/audio/speech",dict(payload,response_format="pcm"))==pcm
        print(f"Real local {'native' if native_library else 'Python'} HTTP/WAV/PCM/direct/WS exact: {len(pcm)//2} samples, {tracks} synchronized audio events, {len(voice_list)} voices; cancellation and exact recovery passed")
    finally:
        server.should_exit=True
        worker.join(15)
        sock.close()
        os.environ.pop("SCYLLASBAND_API_TOKEN",None)
        assert not worker.is_alive(), "Server failed to stop"

if __name__=="__main__":
    main()

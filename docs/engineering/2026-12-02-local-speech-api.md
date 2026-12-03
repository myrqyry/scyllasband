# Local speech HTTP and WebSocket API — 2026-12-02

Audit #43/44 and the new API's #99 security boundary. Prior checkpoint
2174c53. The existing Scylla Lab FastAPI module, cached Python LiteRT
runtime, and shared RUN_LOCK are reused. No new model, download,
native graph/ABI change, or remote inference. The existing Lab app
registers the opt-in routes; create_api_app() exposes only these routes
for an API-only deployment without the legacy UI or RVC endpoints.
No running service was restarted or reconfigured.

## Contract and scope

GET /v1/models returns the local model identifier scyllasband.
GET /v1/audio/voices returns actual bundle voice IDs, languages and
defaults. POST /v1/audio/speech accepts the common OpenAI-style
model/input/voice/speed/response_format fields, with optional local
language, seed and punctuation_pause_ms. Model ID must be scyllasband;
voice must belong to this bundle. Explicit wav or pcm; default wav.
PCM is mono signed little-endian 16-bit, 24 kHz, identical conversion
to the existing Lab WAV. WAV HTTP is buffered; raw PCM HTTP is also
buffered. No MP3, AAC, Opus, FLAC, cloud model aliases, instructions,
or streaming-format compatibility claim. Unknown options rejected.
This is an OpenAI-style subset, not full hosted Audio API emulation.

WebSocket /v1/audio/speech/stream uses a local protocol:
start(options), append(text fragment) repeated, commit, optional cancel.
One request per connection. No model invocation before commit; concatenate
fragments exactly, retaining context across token boundaries. This is not
incremental synthesis before commit or the OpenAI Realtime protocol.
After commit the only incoming command is cancel. Each audio JSON message
has sample_rate, sample_start, exclusive sample_end, encoding pcm_s16le,
and vrm1 as [exclusive absolute end sample, vowel code] runs or null
if the duration mapping cannot cover the exact waveform. It is followed
by one binary PCM frame. Done gives sample_count; cancellation reports
samples sent; errors give a bounded message. No separate alignment queue.
VRM is derived from the actual Python durations; native word alignment
and OVR/ARKit/Live2D are not exposed by this Python service. No
language/model substitution. Cancellation operates between generated
targets, not inside a Python graph invocation. HTTP client disconnect
does not yet cooperatively stop a buffered render.

## Security and ownership

All new routes disabled (503 HTTP / rejected WS handshake) unless
SCYLLASBAND_API_TOKEN contains at least 32 ASCII non-whitespace characters.
Constant-time bearer header comparison, no credentials in URL; require
loopback ASGI client, one loopback Host, and no Origin header (non-browser
API clients only). No CORS or docs routes on API-only app. Use a dedicated
local random token, not an OpenAI credential. Bind loopback, disable
proxy headers, keep behind local operator control; do not expose through
Funnel, LAN or an untrusted proxy. Existing Lab routes deliberately
retain their prior private-tailnet policy; use API-only factory to avoid
legacy routes bypassing the bearer boundary. Not a global audit or
hardening of the legacy Lab's upload/conversion/auth policies.

HTTP requires JSON, rejects duplicate object keys, bounds streamed body
to 8192 bytes before parsing (including chunked transfer), 10s input
timeout. Strict fields; 500 characters; speed .5..2; punctuation 0..500;
seed uint32. WS up to 8192 bytes per message in app (also configure
Uvicorn ws-max-size/queue), 64 input messages after start, 30s collect
deadline, 10s send timeout. Eight admitted HTTP/WS requests combined
and one nonblocking inference lease; busy returns HTTP 429 or WS error.
45-second output cap checked per generated target, no hard model
execution deadline. WAV memory bounded by duration cap. Errors do not
echo request payloads, tokens or internal stack traces.
API-only app does not route RVC calls. No persistent request/audio store.

One worker owns HTTP inference lock through completion. WS generator
pinned to a dedicated single worker; at most one next() in flight,
no queued audio generation; send JSON + PCM before next. Concurrent
receiver sees cancellation/disconnect during inference. Drop next result
if canceled before emission; queued cleanup on same worker closes
generator and releases lock after inference ends, even if ASGI task is
cancelled. No releasing lease over active inference. This specifically
fixes a reproduced "generator already executing" exception on ASGI
cancellation. Cancellation may wait for the current target. Client may
receive an already-started audio frame pair before cancellation ack.

## Evidence

Red missing API module; focused contract tests for auth before inference,
WAV/raw PCM, invalid model/options/body/duplicate JSON, chunked bounds,
busy runtime, discovery, WS commit and pre/post-commit cancel, unauthorized
and oversized WS, ASGI task cancellation, API-only route absence.
Initial WS tests needed an explicit localhost WebSocket URL because the
test client's default host was testserver. ASGI task cancellation test
failed with generator already executing before dedicated worker fix.
API-only factory test failed import before implementation.

Final 96 Python unittest cases: 95 passed, one pre-existing skip.
All 11 new API tests passed. Native code unchanged; previous 19/19 native
CTest pass at 5bc488c. Used existing venv model runtime plus locally
installed httpx/websockets dependencies from another project appended to
sys.path for testing; added optional server and server-test extras without
modifying the live environment.

Real isolated Uvicorn TCP server on ephemeral loopback port, random
disposable bearer token, real existing LiteRT model, actual HTTP client
and WebSocket client. Tested both Lab-integrated routes and API-only
factory. 10 voices, Scylla seed 5, default quality, passage
"Hello world. Are you ready? The clock is ticking." 100,352 samples at
24 kHz, two synchronized audio events. Byte-identical decoded WAV,
raw PCM, WS binary concatenation and direct runtime PCM16 conversion.
VRM events cover the exact sample intervals. Unauthenticated HTTP denied;
multi-target actual WebSocket cancel acknowledged and subsequent HTTP
PCM exact. Server stopped at end of qualification. Test source
tests/qualify_speech_api.py; no production service changes.
No full OpenAI SDK/other format or browser playback test.

Next: #15 optional Python native C ABI backend would let the server use
native in-flight cancellation, native alignment and additional profiles
without duplicating their implementation. Consider #48/51 profiling
and #99 legacy Lab hardening separately. Keep live Aster/RikkaHub settings
and bundle unchanged.

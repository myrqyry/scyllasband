# Scylla's Band

Scylla's Band is a local text-to-speech runtime. The pinned October 20 v2 release provides fourteen trained voices; the earlier October 6 bundle provides ten. It predicts phone durations, generates continuous acoustic latents with rectified flow, and decodes speech at 24 kHz through an acoustic adapter and Vocos.

Delivery is controlled with **energy, tension, valence and assertiveness** on a **0–4** scale with **2 as neutral**. The default runtime clamps to the supported delivery ranges; full-range requests are experimental and opt-in.

> **v2 hardening and voice-design branch.** This branch extends the upstream v2 runtime, not the newer v3/v4 model contracts. See the [integration and qualification guide](docs/integration.md), [Voice Studio guide](docs/voice-studio.md), and [branch change summary](CHANGELOG.md). The upstream gallery and model benchmarks describe the official release, not new listening results for this branch.

## Samples and community

- **[Listen to the voice gallery](https://lowkeytea.github.io/scyllasband/)**: every voice in all six languages, six delivery styles per voice, a long-form narration and a nine-voice dialogue.
- The [sample index](samples/README.md) lists every clip with the settings used, and `samples/generate_gallery.py` regenerates them.
- Join the [Scylla's Band Discord](https://discord.gg/mBhpn7WB5N) for release updates, help, and community discussion.

## Highlights

- Fourteen voices in seven locales: American and British English, Spanish, Italian, French, German and Vietnamese.
- Delivery controls for energy, tension, valence and assertiveness on 0–4 scales, combinable into calm, assertive, joyful, angry or sad delivery.
- Runs locally on CPU, with upstream accelerator support on supported platforms. Performance depends on bundle, device and solver budget; see the upstream and branch measurements below.
- LiteRT, Core ML, Core AI and ONNX Runtime bundles with INT8 weights; every latent-length bucket shares one set of weights. On Apple devices, Core ML and Core AI run on the GPU or the Neural Engine.
- Long text is spoken in passages of up to about nine seconds, each with the surrounding text as context and continuing from the sound of the one before, and can be streamed as it is generated.
- Multi-voice, multilingual dialogue with inline `[voice:language:delivery]` tags.
- A C++ runtime with a C API (`libscyllasband`) for the same bundles.
- 24 kHz mono output.
- Opt-in native Python runtime, cooperative cancellation, punctuation timing, sample-indexed alignment and VRM/OVR/ARKit/Live2D mouth-pose tracks.
- Optional private packed-weight cache, selective graph preparation, bounded flow/vocoder overlap, doctor and benchmark commands.
- Loopback-only authenticated speech API and experimental local Voice Studio: design new speaker mixtures, audition with reusable graph sessions, and export static bundles.

## Quick start

```bash
git clone https://github.com/lowkeytea/scyllasband
cd scyllasband

python3 -m scyllasband download
python3 -m scyllasband list-voices
python3 -m scyllasband speak --voice scylla -o hello.wav "Hello from Scylla's Band."
```

The first command offers to create a virtual environment in `.venv` and install the runtime into it, then carries on. Later commands run from the checkout use that environment automatically, with or without activating it; `python3 speak.py` and `python3 groupSpeak.py` behave the same way. `--backend onnx` adds ONNX Runtime to the environment the first time it is used.

On an Apple silicon Mac, `download` fetches the Core ML bundle, which runs on the Mac's GPU, and offers the Core AI bundle as well when the Mac can build iOS, iPadOS or visionOS 27 apps. The first command that runs a Core ML or Core AI bundle adds `coremltools` or `coreai-core` to the environment.

Requirements: Python 3.10–3.14 on macOS with Apple silicon, Linux (x86_64 or aarch64) or Windows (x86_64). To set the environment up yourself instead:

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e .                   # ".[onnx]", ".[coreml]" or ".[coreai]" for the other backends
```

The model is downloaded from [`spybyscript/scyllasband`](https://huggingface.co/spybyscript/scyllasband), pinned to the tag `v2-20261020-apple` (release v2-20261020 with its Core ML and Core AI bundles), into `scyllasband/models/<bundle>` (`litert`, `coreai`, `coreml` or `onnx`). Voice conditioning is embedded in the ordinary release graphs; no separate voice files are needed. Use an explicit separate models directory when testing a different bundle. The experimental Voice Studio requires the exact 14-voice LiteRT export, not the older ten-voice bundle or a v3/v4 model.

## Delivery controls

| Control | Supported range | Default |
| --- | --- | --- |
| Energy | 1.4–2.3 or `auto` | 2 |
| Tension | 1.0–2.4 or `auto` | 2 |
| Valence | 1.4–2.2 or `auto` | 2 |
| Assertiveness | 1.8–2.4 or `auto` | 2 |

With every control at 2, the default, voices speak in a calm, conversational delivery with a neutral tone. Raising or lowering a control changes the delivery:

| Control | Lower | Higher |
| --- | --- | --- |
| Energy | Lower, darker voice with a few more pauses | Higher, brighter, more projected voice |
| Tension | Slightly looser and steadier | Tighter, with wider pitch swings |
| Valence | Flatter, more downcast pitch | Livelier pitch, a little quicker, shorter pauses |
| Assertiveness | More pauses between phrases | Faster and clipped with fewer pauses; the strongest control over pace |

Requests use the 0–4 scale, and the runtime clamps each control into its supported range, where the voices render most reliably: energy 1.4–2.3, tension 1.0–2.4, valence 1.4–2.2 and assertiveness 1.8–2.4. Small changes inside these ranges are clearly audible, and over longer text the voices vary their delivery with the content on their own.

Combining the controls gives familiar deliveries:

| Delivery | Settings |
| --- | --- |
| Calm and soft | `energy=1.8,tension=1,valence=2.2,assertiveness=2.1` |
| Assertive and quick | `energy=2.3,tension=2.4,valence=2.1,assertiveness=2.4` |
| Joyful | `energy=2.3,tension=2,valence=2.2,assertiveness=2.2` |
| Angry | `energy=2.3,tension=2.4,valence=1.4,assertiveness=2.4` |
| Sad | `energy=1.7,tension=1.5,valence=1.4,assertiveness=2` |

These are moderate styles; how strongly each comes through varies with voice, language and text. The [voice gallery](https://lowkeytea.github.io/scyllasband/#delivery) plays each of them for all fourteen voices.

```bash
python -m scyllasband speak --voice ariadne \
    --delivery energy=2.3,tension=2,valence=2.2,assertiveness=2.2 \
    -o joyful.wav "We actually did it! The whole street came out to watch!"

python -m scyllasband speak --voice ink --language en_gb \
    --delivery energy=1.7,tension=1.5,valence=1.4,assertiveness=2 -o sad.wav "I kept the letter for years."
```

Unspecified controls use the neutral default of 2. `--delivery auto` leaves every control unspecified, and `energy=auto` leaves only that one unspecified; an unspecified control is passed to the model as absent, which is different from requesting 2.

## CLI

```bash
python -m scyllasband download                  # Core ML on Apple silicon Macs, LiteRT elsewhere; --flavor <bundle> or all
python -m scyllasband validate-bundle
python -m scyllasband list-voices
python -m scyllasband normalize-text --language es "Cuesta 12,50 € el 22/05/2026."

python -m scyllasband speak --voice gwen --language en_us \
    --delivery energy=1.8,tension=1,valence=2.2 -o calm.wav "Take a slow breath."
python -m scyllasband speak --voice rex --file data/test_document.txt --metadata story.json -o story.wav
python -m scyllasband group-speak --file data/walkthrough_demo.txt --pause-ms 250 -o dialogue.wav
python -m scyllasband stream --voice scylla --file data/test_document.txt -o chunks/
python -m scyllasband plan --voice scylla "Print the sentence plan as JSON."
```

`python3 speak.py ...` and `python3 groupSpeak.py ...` are shortcuts for `speak` and `group-speak`. An installed package also provides `scyllasband`, `scyllasband-speak` and `scyllasband-group-speak` commands.

| Option | Default | Effect |
| --- | --- | --- |
| `--voice`, `--language` | `scylla`, the voice's English | Voice and locale; `en` picks the voice's own English |
| `--delivery` | all 2 | `energy=..,tension=..,valence=..,assertiveness=..`, `neutral` or `auto` |
| `--speed` | 1.0 | Speaking rate; 1.2 is 20% faster |
| `--quality` | standard | Compute presets: draft (2 Euler), standard (bundle defaults), high (8 Heun), ultra (16 RK4); not measured quality rankings |
| `--steps`, `--sampler` | preset defaults | Explicit overrides: Euler, midpoint, Heun, RK4. More evaluations cost more compute; audition before choosing |
| `--expand-delivery-range` | off | Experimental full 0–4 delivery range; supported ranges remain the default |
| `--seed`, `--temperature` | random, 1.0 | Repeatable output; scale of the sampling noise |
| `--threads` | backend default | CPU threads per graph |
| `--backend`, `--bundle` | the installed bundle for this machine (Core ML on a Mac, LiteRT elsewhere) | Choose another installed bundle |
| `--compute-units` | `auto` | Core ML / Core AI: `auto` (the bundle's recommendation), `gpu`, `cpu` or `ane`; see [Backends](#backends) |
| `--pause-ms` | 0 | Extra silence where the voice, language or delivery changes |
| `--metadata` | none | Write phones, durations and timings as JSON |
| `--no-normalize-text` | off | Skip spoken-text normalization for text that is already normalized |

## Backends

| Bundle | Used on | Download | Runtime package |
| --- | --- | --- | --- |
| Core ML | Apple silicon Macs (macOS 15 and later); iOS and iPadOS 18 and visionOS 2 apps | 200 MB | `coremltools`, installed the first time a Core ML bundle runs (or `pip install -e ".[coreml]"`) |
| Core AI | iOS, iPadOS and visionOS 27 apps; also runs on macOS 27 | 213 MB | `coreai-core`, installed the first time a Core AI bundle runs (or `pip install -e ".[coreai]"`) |
| LiteRT | Linux, Windows, Android and Intel Macs | 228 MB | `ai-edge-litert` (installed with this package) |
| ONNX Runtime | anywhere ONNX Runtime runs | 323 MB | `onnxruntime`, installed the first time you use `--backend onnx` (or `pip install -e ".[onnx]"`) |

`python -m scyllasband download` fetches the Core ML bundle on an Apple silicon Mac and the LiteRT bundle elsewhere. A Mac that can build apps for iOS, iPadOS or visionOS 27 (macOS 27, or an Xcode with those SDKs) is also offered the Core AI bundle those apps use; the Mac itself keeps running Core ML. `--flavor` downloads a particular bundle. Commands use the installed bundle for the machine; `--backend` and `--bundle` select another, for example `--backend coreai` on macOS 27. Every bundle holds INT8 weights for the transformers and the G2P; LiteRT, Core ML and Core AI also quantize the vocoder. `--threads` sets the CPU threads per graph. Sampling uses Euler with 4 steps by default (`--sampler`, `--steps`).

On Core ML and Core AI, `--compute-units` chooses where the graphs run: `auto` (the bundle's recommendation: the GPU), `gpu`, `cpu`, or `ane`, which runs the graphs the bundle marks as accurate on the Neural Engine there (Core AI's flow) and the rest on the CPU. iOS does not allow GPU work from background apps, so an app that keeps speaking in the background uses `ane` (Core AI) or `cpu`. The first load of a Core AI bundle specializes its graphs for the device (a few seconds on the GPU, about half a minute for the Neural Engine); the system caches that until the next OS update.

**Upstream release measurements:** measured with the native runtime on a three-sentence passage (11.9 s of speech) with the default sampler. First run is the first launch after installing the bundle (when Core AI specializes its graphs), cold start a later launch, warm first audio a later request on a loaded runtime, and real-time speed the seconds of audio generated per second when warm. The upstream [model card](https://huggingface.co/spybyscript/scyllasband) describes the measurements. These figures were not requalified on those devices by this branch. For current Linux CPU measurements see [benchmark reports](docs/engineering/2026-12-02-benchmark-profiling.md).

| Device | Bundle | Compute | First run | Cold start | Warm first audio | Real-time speed |
| --- | --- | --- | --- | --- | --- | --- |
| MacBook Pro, M5 Max (macOS 27) | Core ML | GPU (default) | 3.79 s | 1.26 s | 28 ms | ~200× |
|  | Core ML | CPU | 2.37 s | 0.37 s | 272 ms | ~14× |
|  | Core AI | GPU (default) | 5.88 s | 0.39 s | 27 ms | ~200× |
|  | Core AI | Neural Engine | 38.9 s | 0.52 s | 320 ms | ~17× |
|  | Core AI | CPU | 3.48 s | 1.13 s | 1036 ms | ~3.5× |
|  | LiteRT | CPU | 1.00 s | 1.04 s | 192 ms | ~22× |
|  | ONNX Runtime | CPU | 0.92 s | 0.94 s | 262 ms | ~17× |
| iPhone 17 Pro Max (iOS 27.0.1) | Core ML | GPU (default) | 3.82 s | 1.49 s | 92 ms | ~53× |
|  | Core ML | CPU | 2.71 s | 0.51 s | 359 ms | ~10× |
|  | Core AI | GPU (default) | 7.68 s | 0.48 s | 84 ms | ~57× |
|  | Core AI | Neural Engine | 50.1 s | 0.67 s | 401 ms | ~14× |
|  | Core AI | CPU | 5.19 s | 1.42 s | 1368 ms | ~2.7× |
| Galaxy Z Fold 8, Snapdragon SM8850 (Android 17) | LiteRT | CPU | 2.26 s | 1.87 s | 250 ms | ~16× |
|  | ONNX Runtime | CPU | 2.35 s | 1.72 s | 535 ms | ~7.7× |

## Python API

```python
from scyllasband import ScyllasBandRuntime, SynthesisRequest

runtime = ScyllasBandRuntime.from_bundle("scyllasband/models/litert")
result = runtime.synthesize(SynthesisRequest(
    text="It is a real pleasure to meet you.",
    voice_id="ariadne",
    language="en_us",
    delivery={"energy": 2.3, "tension": 1.7, "valence": 2.2, "assertiveness": 2.0},
    seed=2027,
))
# result.audio (float32 numpy array), result.sample_rate, result.metadata
```

Reuse the runtime across requests; `runtime.warmup()` creates the sessions before interactive use. `runtime.synthesize_stream(records)` yields each passage's audio as it is ready, and `runtime.plan_records(records)` returns the sentence plan the passages are cut from. To explicitly select the C ABI instead, use `NativeScyllasBandRuntime.from_bundle(bundle, library=...)` or `ScyllasBandRuntime.from_bundle(bundle, native_library=...)`. See the [native facade](libscyllasband/README.md#python-native-facade) and [integration guide](docs/integration.md).

For speech interfaces where punctuation sounds rushed, `SynthesisRequest(punctuation_pause_ms=260, ...)` optionally enforces a minimum pause in the **predicted `<sil>` phoneme durations**: approximately 260 ms after a period, 300 ms after a question, 380 ms after an ellipsis, and shorter clause breaks (scaled for speaking speed). Longer model-predicted pauses remain intact. Because this happens before synthesis, the generated PCM and phoneme/viseme alignment still share one frame clock; the voice is not time-stretched and connected sentences still share acoustic context. The default is `0` to preserve native model timing for existing clients. `synthesize_stream(..., punctuation_pause_ms=260)` offers the same opt-in for streaming callers.

## Long form and dialogue

Long text is spoken in passages. The first is short, ending at the first sentence break, so audio starts quickly; each later one runs as close to the model's trained length (about nine seconds) as the text allows, ending at a sentence break, else a clause, else between words, so text without punctuation is handled too. Lengths are measured with the requested delivery, so slow deliveries get shorter passages. Each passage sees the surrounding text as context and continues from the sound of the one before, and consecutive passages are decoded as one continuous waveform, so long text needs no chunking settings.

```bash
python -m scyllasband speak --voice ariadne --file story.txt \
    --delivery energy=2.2,valence=2.2 --metadata story.json -o story.wav

python -m scyllasband stream --voice scylla --file story.txt -o chunks/

python -m scyllasband group-speak --file dialogue.txt -o dialogue.wav
```

A dialogue file sets the voice, language and controls per tagged span:

```text
[ariadne:en_us:energy=2.3,valence=2.2] Good to see you. [es] Me alegra verte.
[rex:en_us:tension=2.4,assertiveness=2.4] We should get going.
[ink:en_gb:energy=1.8,tension=1,valence=2.2,assertiveness=2.1] Keep this between us.
```

Language tags keep the active delivery request. A new delivery tag replaces it, with unspecified coordinates reset to neutral. `--pause-ms` adds silence where the voice, language or delivery changes.

## Voices and languages

| Voices | English dialect |
| --- | --- |
| Ariadne, Felix, Gwen, Kincade, Max, Poppy, Priya, Rex, Scylla, Stone, Thistle | `en_us` |
| Ink, Orpheus, Tuesday | `en_gb` |

In the pinned fourteen-voice release, all fourteen also support `es`, `it`, `fr`, `de`, and `vi`: 84 trained voice/locale pairs. `en` selects the voice's own English dialect. The runtime rejects unsupported voice/dialect combinations. The older ten-voice bundle omits Kincade, Poppy, Priya and Thistle. Query the selected manifest or `list-voices` rather than assuming the roster. Experimental custom voices inherit the intersection of their parents’ supported locales.

## Text handling

- Spoken-text normalization expands numbers, decimals, dates, times, currency, percentages, ordinals, fractions, initialisms and common abbreviations for each language.
- The Scylla's Band G2P model in the bundle converts each phrase to phones; punctuation is kept as pause and intonation cues, and word boundaries become optional silences.
- Text is split into sentences after normalization, and the sentences of a paragraph are read as one stream of phones. Each pass speaks 64 to 420 latent frames (about 1.4 to 9 seconds), the lengths the model was trained on, cut from that stream at a sentence end, else a clause, else a word break; a pass is measured with its own delivery and speed before it is synthesized.

`--no-normalize-text` skips normalization when the text is already in spoken form.

## How it works

```text
text
  -> spoken-text normalization
  -> Scylla's Band G2P: phones, word boundaries and punctuation cues
  -> sentence plan, read as one stream of phones per paragraph
  -> passages of 64-420 frames cut from the stream (short first one, later ones near the maximum),
     each with the phones around it as context
  -> duration predictor (voice, language, delivery, neighbouring text) -> frames per phone
  -> timing events per frame: word starts, punctuation, sentence type
  -> rectified-flow latent generator, continuing from the previous passage's latents
  -> 24-channel acoustic latents
  -> acoustic adapter + Vocos decoder at 24 kHz, decoded with the previous passage as left context
  -> one continuous waveform, or one chunk per passage when streaming
```

## Bundle layout

```text
scyllasband/models/litert/                scyllasband/models/onnx/
  manifest.json                             manifest.json
  litert/                                   onnx/
    g2p.tflite                                g2p/model.onnx, tokenizer.json, phoneme_dict.json
    duration_predictor.tflite                 components/
    vector_context_encoder.tflite               duration_predictor.onnx
    vector_estimator.tflite  (one signature     vector_context_encoder.onnx
    vocoder.tflite            per bucket)       vector_estimator[_128..._768].onnx
  assets/                                       vocoder[_128..._768].onnx
    voices.json, languages.json                 shared_weights.bin, shared_weights.json
    phone_vocab.json, fixed_references.json   assets/  (same as LiteRT)
    g2p/  tokenizer, normalization, overrides
```

Latent-length buckets are 128, 256, 384, 512, 768 and 1024 frames (about 2.7 to 21.8 seconds); each sentence uses the smallest bucket that fits. The manifest declares the graph contract, inputs, buckets and controls, and the runtime validates it before loading.

## Native and mobile integration

`libscyllasband/` is the C++ runtime for the same bundles, built against LiteRT, ONNX Runtime, or Core ML and Core AI on Apple platforms; see [its README](libscyllasband/README.md). The [Android](examples/android/README.md) example runs the LiteRT bundle; the [iOS](examples/ios/README.md) example runs Core AI on iOS 27 and Core ML on iOS 18–26 through the `ScyllasBandKit` pod.

## Validation and limitations

Upstream release checks include export parity against PyTorch, end-to-end comparison of full passages with the PyTorch reference path, comparison of the quantized bundles with full precision on real sentences (for Core ML and Core AI on each compute unit they use), and listening across all fourteen voices. Passing tests does not establish naturalness; listening decides quality.

Known limitations include occasional pronunciation errors, occasional roughness on fast, wide pitch movements in some voices, and limited strong anger or sadness. No arbitrary-speaker cloning is provided.

See [the model card](MODEL_CARD.md) for the official model contract. Branch-specific verification includes 23 native CTest suites and 131 Python unittest cases (130 passed, one existing skip) at the latest implementation checkpoint; real model, physical Android, TCP service and Xvfb Studio qualification are documented in [the engineering index](docs/engineering/README.md). Apple wrapper additions are source-only until compiled against an Apple SDK. No claim of complete cross-platform qualification.

## Repository structure

```text
scyllasband/          Python API, CLI, first-run setup, download, bundle contract and execution
libscyllasband/       C++ runtime with a C API, LiteRT / ONNX / Apple backends
examples/             Android and iOS applications
samples/              gallery script and generator, sample index
docs/                 voice gallery, integration guides and engineering evidence
data/                 example texts and a dialogue script
tests/                Python unit tests and real-model qualification scripts
MODEL_CARD.md         model card for the current release
```

Training data and original model-training/export checkpoints are not part of this repository. The experimental conditioning-table conversion tools operate on a separately downloaded, fingerprinted LiteRT export. Generated models, audition WAVs and local libraries are not committed.

## License

Apache 2.0. See [LICENSE](LICENSE).

## Acknowledgments

Scylla's Band builds on:

- [LiteRT](https://ai.google.dev/edge/litert) for the default runtime backend.
- [ONNX Runtime](https://onnxruntime.ai/) for the ONNX bundle.
- [Vocos](https://arxiv.org/abs/2306.00814) and `charactr/vocos-mel-24khz` for the 24 kHz decoder backbone.
- [DeepPhonemizer](https://github.com/as-ideas/DeepPhonemizer) lineage for the Scylla's Band G2P training workflow.
- [Montreal Forced Aligner](https://montreal-forced-aligner.readthedocs.io/) for alignment-derived duration supervision in the training pipeline.

## Local speech API (optional)

Use the existing local Python runtime through an OpenAI-style speech
endpoint, voice discovery, and a local WebSocket streaming protocol.
The API-only mode excludes the Lab UI and its legacy conversion routes.

Install server dependencies in your chosen environment:

```bash
pip install '.[server]'
```

Set a dedicated random local bearer token (at least 32 ASCII
non-whitespace characters), then run the API-only app. For example,
generate it in your shell without printing it:

```bash
export SCYLLASBAND_API_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
python -m uvicorn scyllasband.playground_server:create_api_app --factory \
  --host 127.0.0.1 --port 4340 --no-proxy-headers \
  --ws-max-size 8192 --ws-max-queue 4 --limit-concurrency 16
```

Use the same token in the calling client; it is not an OpenAI API key.
The example port is an operator choice; use an available local port.
No new model is downloaded by the service; it uses the existing
`scyllasband/models/litert` bundle. Do not expose this server on the
public internet, unrestricted LAN, or through an untrusted proxy.

```bash
curl --fail-with-body http://127.0.0.1:4340/v1/audio/voices \
  -H "Authorization: Bearer $SCYLLASBAND_API_TOKEN"

curl --fail-with-body http://127.0.0.1:4340/v1/audio/speech \
  -H "Authorization: Bearer $SCYLLASBAND_API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"model":"scyllasband","voice":"scylla","input":"Hello world.","response_format":"wav","seed":5}' \
  --output speech.wav
```

Compatible subset: `model` = scyllasband, actual bundle `voice`,
`input` up to 500 characters, `speed` 0.5–2, `response_format`
wav (default) or pcm (24 kHz mono signed 16-bit little-endian).
Optional local language, seed, punctuation_pause_ms. Unsupported options
or cloud model IDs are rejected; HTTP results are buffered.
GET /v1/models and GET /v1/audio/voices provide discovery.

For WebSocket clients connect to
`ws://127.0.0.1:4340/v1/audio/speech/stream` with the bearer header.
Send JSON messages in this order:

```json
{"type":"start","model":"scyllasband","voice":"scylla","seed":5}
{"type":"append","text":"Hello "}
{"type":"append","text":"world."}
{"type":"commit"}
```

Fragments are buffered until commit for contextual planning. Each
`audio` JSON event specifies absolute sample_start/sample_end, rate,
encoding and VRM vowel intervals (or null if unavailable), followed by
one binary PCM16 frame; `done` reports sample_count. Send
`{"type":"cancel"}` to stop before commit or between generated targets.
Already-started audio can arrive before the cancellation acknowledgement.
One request per socket. This is a local protocol, not OpenAI Realtime.
The Python graph path cannot interrupt an in-flight model call.
On the default Python backend, native word alignment and extra OVR/ARKit/Live2D tracks are unavailable. The optional native service backend below supports them.

The API is disabled without a valid token and rejects browser-origin
and non-loopback requests. Limits: 8 admitted requests, one active
synthesis, 8 KiB request/frame, 45 seconds audio. Existing Scylla Lab
routes retain their previous policy; use the API-only factory above
when you want a strictly bearer-gated service. See
[qualification and limitations](docs/engineering/2026-12-02-local-speech-api.md).
To reproduce, install `.[server,server-test]` and run
`python tests/qualify_speech_api.py` from the repository root with the
package installed and model bundle present.

### Opt-in native service runtime

For the API-only app, set `SCYLLASBAND_NATIVE_LIBRARY` to the absolute
path of a trusted built native library (see
[Python native facade](libscyllasband/README.md#python-native-facade)).
Optional `SCYLLASBAND_NATIVE_CACHE_DIR` enables the qualified private
packed-weight cache, and `SCYLLASBAND_NATIVE_PIPELINE=1` enables native
one-target lookahead. Unavailable libraries/options fail rather than
switching to the Python engine. The default remains Python; the
existing Lab UI and runtime selection are unchanged.

With native selected, WebSocket audio JSON additionally contains
sample-indexed phone/word alignment. Include
`"viseme_profiles":["ovr","arkit","live2d"]` in the start object
to request extra tracks. Python-only deployments reject that field
when nonempty; VRM remains available on both. Cancellation requests
are forwarded to the native runtime for in-flight cooperative
cancellation on supported graph backends. The earlier HTTP/disconnect,
input-commit, format and playback-clock limitations still apply.
Run the real TCP qualification with the same environment variable
set to test the native service.

## Local doctor and benchmark

Use the interpreter that already has your dependencies installed.
These commands do not bootstrap, install, or download packages/models.

```bash
python -m scyllasband doctor --bundle scyllasband/models/litert
python -m scyllasband benchmark --bundle scyllasband/models/litert \
    --threads 2 --steps 4 --sampler heun --seed 5 --profile --repeats 5
```

Pass `--native-library /absolute/path/to/libscyllasband_native.so`
to inspect or benchmark a trusted native build, optionally
`--cache-dir /private/cache` and `--pipeline` for supported native
backends. A current library with graph profiling exports is required
for these diagnostic commands. Native CPU LiteRT also supports
`--prepare-graphs` with comma-separated manifest component names to
measure explicit session preparation separately from first audio. A failed doctor exits 2 with JSON
errors. Doctor checks the bundle layout and installed dependency/ABI
metadata; benchmark actually runs inference.

Benchmark reports runtime construction, plan and first-audio latency,
first request separately from warm requests, real-time factor, audio
sample counts, PCM hashes and optional graph timings. `--repeats`
counts warm requests (1–30). `--warmup` inserts an extra short warmup
after the first measured request. `--text` sets the passage. Redirect
stdout to a JSON file to preserve a report. First request does not
mean cold OS filesystem pages; native/Python RNGs differ, so compare
PCM hashes within the same implementation. Graph call durations
include backend handling and may overlap with native pipeline enabled.

See [the measured baseline](docs/engineering/2026-12-02-benchmark-profiling.md).

## Offline Voice Studio

Design experimental speaker identities interactively from the qualified
14-voice v2-20261020 LiteRT source. Choose two trained voices and a
blend ratio, audition the result against both parents, sweep five
ratios, save compact JSON recipes, and export a separate bundle.
No live model replacement, waveform mixing, server or network.

```bash
python -m scyllasband.voice_studio --bundle PATH_TO_14_VOICE_LITERT \
  --library PATH_TO_NATIVE_LIBRARY gui
```

Requires an existing Tk-capable Python environment, NumPy/LiteRT and
the qualified native shared library. Linux CPU tested. The GUI creates one private preview-only model lazily and reuses its compiled sessions. It writes actual WAVs and offers both direct playback and an offline browser gallery. Save the gallery before closing the designer if you
want to retain it. Recipe/export destinations must be new. Headless
`audition` (static temporary export) and `export` subcommands are available. See the [complete Voice Studio guide](docs/voice-studio.md) and
[Voice Studio workflow and qualification](docs/engineering/2026-12-02-voice-studio.md).

Voice Studio also supports **Independent ratios**: identity (direct
speaker embeddings and locale identity), prosody (reference baseline,
delta, mask and confidence), and vocoder conditioning. Use the linked
slider for the original behavior, or sweep a single conditioning group
while the others stay fixed. Existing recipe files still work; advanced
recipes save schema 2. These are experimental model-level controls,
not calibrated pitch/formant adjustments. See
[the graph audit and real-model qualification](docs/engineering/2026-12-02-independent-conditioning.md).

Voice Studio now uses a **reusable native preview runtime**: the first
audition prepares a private preview-only graph export, and later
comparisons/sweeps pass new identity, prosody and vocoder conditioning
as float inputs instead of rebuilding the model. This requires a
current native library with the experimental dynamic synthesis export.
Compiled models remain resident until the designer closes, and
unseen buckets may still require setup. Static model export remains
unchanged and does not require the preview contract. See
[dynamic conditioning qualification](docs/engineering/2026-12-02-dynamic-conditioning.md).

Voice Studio includes direct local WAV playback and optional
**Preview after slider changes**. With the option enabled, a short
debounce and latest-only scheduling avoid playing stale intermediate
ratios. Stop suppresses stale output and stops the local player; an
in-progress native render may finish silently. Repeated auditions
reuse exact recordings in a bounded session-local cache (48 clips,
16 MiB); changing a ratio only needs to synthesize the new candidate
if the parent recordings are cached. On Linux, an existing paplay,
pw-play or aplay executable is used; the offline gallery remains
available if playback fails. See
[interactive preview qualification](docs/engineering/2026-12-03-studio-interactive-preview.md).

Voice Studio also supports **multi-parent mixtures and seeded discovery**:
combine two to four trained voices, use independent convex weight vectors,
and audition randomly sampled compatible candidates. Save favorites as
schema-3 recipes and export them as ordinary static bundles. Older recipe
formats and the two-parent editor remain supported. See the
[multi-parent workflow](docs/voice-studio.md#multi-parent-mixtures-and-discovery).

The voice explorer adds local descriptive acoustic estimates, a
contrast-first discovery listening order, and seeded variations around
a selected favorite. It does not claim automatic quality ranking or
learned preference prediction. See the
[explorer workflow](docs/voice-studio.md#explore-favorites-and-compare-acoustics).

Opt-in [preference profiles](docs/voice-studio.md#preference-profiles-and-guided-discovery)
use explicit like/reject feedback to guide local recipe discovery while
retaining unbiased exploration. No implicit listening telemetry.

[Expressive audition styles](docs/voice-studio.md#expressive-audition-styles)
combine native delivery with optional local FFmpeg pitch and spectral
shaping. Effects are separate from exported model conditioning.

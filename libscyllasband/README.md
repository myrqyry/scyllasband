# libscyllasband

`libscyllasband` is the native C++ runtime for Scylla's Band model bundles (graph contract
`scyllasband_measured_delivery_v2`). It implements the same pipeline as the Python runtime and produces
the same durations, latents and audio for the same inputs. The public C ABI is `include/scyllasband.h`.

Each build links one graph runtime:

| Backend | Bundle | Download |
| --- | --- | --- |
| LiteRT 2.2 (default) | `scyllasband/models/litert` | `python -m scyllasband download --flavor litert` |
| ONNX Runtime 1.20+ | `scyllasband/models/onnx` | `python -m scyllasband download --flavor onnx` |
| Apple: Core AI (iOS/visionOS/macOS 27) and Core ML (iOS 18 / visionOS 2 / macOS 15) | `scyllasband/models/coreai`, `scyllasband/models/coreml` | `python -m scyllasband download --flavor coreai` (or `coreml`) |

`scyllasband_backend()` reports the linked runtime (`litert`, `onnx` or `apple`), and a runtime only opens bundles with
artifacts for it. The Apple build runs whichever of Core AI or Core ML the bundle is for; Core AI is weak-linked, so the
library still loads on systems without it.

On Apple bundles `ScyllasBandRuntimeOptions.accelerator` chooses where graphs run: `CPU`, `GPU`, `AUTO` (the bundle's
recommendation per graph, `controls.<backend>.compute_units`; the GPU for both release bundles) or `NEURAL_ENGINE` (the
graphs the bundle lists in `controls.<backend>.neural_engine_assets` run on the Neural Engine, the rest on the CPU). iOS
allows no GPU work from background apps, so apps that speak in the background use `NEURAL_ENGINE` (Core AI) or `CPU`.
`SCYLLASBAND_COMPUTE_UNITS` (e.g. `gpu,vector_estimator=ane`) overrides the recommendation used by `AUTO`.

## Pipeline

Text is normalized to its spoken form and split into paragraphs and sentences. The bundle G2P converts the
sentences to phones with word starts, and the sentences of a chain (the same voice, language and delivery) are
read as one stream of phones, as connected text. The stream is spoken as targets, each a span from one silence
to another. For each target:

1. the duration graph predicts frames for a 512-phone span of the target plus up to 180 context phones on
   each side from the neighbouring text, and the target's frames are rounded to integers;
2. per-frame phone ids and text events (punctuation, word starts, stress and length marks, phone phase,
   sentence type) are built;
3. the flow integrates noise to latents with Euler (default, 4 steps) or Heun steps in the smallest fitting
   latent-frame bucket, conditioned on the span and on the last 96 latent frames already spoken;
4. the vocoder decodes the target with up to 48 frames of the preceding latents as left context, so
   consecutive targets form one continuous waveform with no inserted pauses or crossfades.

Every target is sized by its predicted durations to stay within the 64 to 420 latent frames (about 1.4 to 9
seconds) the model was trained on. The first target of a request ends at the first sentence end past the minimum,
so audio starts quickly (at a clause or between words only when the opening sentence is too long for one pass). Every later target reaches as far toward the maximum as the text
allows, ending at a sentence boundary, else at a clause, else between words. A paragraph ends a target once it
is long enough, a change of voice, language or delivery always does, and a short remainder is never left on its
own.

## C API

```c
#include "scyllasband.h"

ScyllasBandRuntimeOptions options = {0};
options.bundle_dir = "scyllasband/models/litert";
options.threads = 0;                                /* default */
options.accelerator = SCYLLASBAND_ACCELERATOR_CPU;  /* LiteRT: CPU, GPU or AUTO */

ScyllasBandRuntime* runtime = NULL;
if (scyllasband_runtime_create(&options, &runtime) != SCYLLASBAND_OK) {
    fprintf(stderr, "%s\n", scyllasband_last_error());
}

ScyllasBandRequest request;
scyllasband_request_init(&request);
request.text = "Did you really leave the gate open all night?";
request.voice_id = "scylla";
request.delivery = "energy=2.3,tension=2,valence=2,assertiveness=2";
request.seed = 2027;
request.has_seed = 1;

ScyllasBandAudio audio = {0};
if (scyllasband_synthesize(runtime, &request, &audio) == SCYLLASBAND_OK) {
    /* audio.samples: audio.sample_count mono floats at audio.sample_rate (24000) */
}
scyllasband_audio_free(&audio);
scyllasband_runtime_destroy(runtime);
```

| Function | Purpose |
| --- | --- |
| `scyllasband_runtime_create` / `_destroy` | Load a bundle; reuse one runtime for every request. |
| `scyllasband_runtime_create_with_model_regions` | Linux/Android LiteRT: load model byte ranges from uncompressed APK/file regions. |
| `scyllasband_runtime_set_pipeline` | Opt into one-target flow/vocoder overlap on Linux x86-64 LiteRT CPU. |
| `scyllasband_runtime_create_with_cache` | Explicit private persistent packed-weight cache (qualified Linux CPU LiteRT). |
| `scyllasband_runtime_prepare_graphs` | Open selected CPU LiteRT graphs without inference. |
| `scyllasband_runtime_set_profiling` / `_profile_json` | Opt-in graph open/run counters and timings. |
| `scyllasband_voices_json` | Backend, sample rate, release and voices with their languages. |
| `scyllasband_warmup` | Load the graphs a short sentence needs before interactive use. |
| `scyllasband_plan_json` | The normalized sentence plan for a request, without synthesizing. |
| `scyllasband_synthesize` | One waveform plus JSON metadata (phones, durations, buckets, timings). |
| `scyllasband_synthesize_stream` | Plan, sentence-started, audio and done events, one sentence at a time. |
| `scyllasband_cancel` | Request cooperative cancellation of issued requests, from any thread. |
| `scyllasband_synthesize_dynamic` | Experimental preview-only explicit conditioning inputs; ordinary bundles reject this entry point. |

Request fields:

| Field | Meaning |
| --- | --- |
| `text`, `voice_id` | Required. |
| `language` | `NULL` or `en`: the voice's own English dialect; otherwise one of the voice's languages. |
| `delivery` | `NULL`/`neutral`, `auto`, or `energy=…,tension=…,valence=…,assertiveness=…`; axes on the 0–4 scale (2 neutral), clamped into energy 1.4–2.3, tension 1.0–2.4, valence 1.4–2.2, assertiveness 1.8–2.4; `auto` per axis. Omitted axes stay neutral. |
| `speed` | Duration scale; 1 is the model's own pace. |
| `steps`, `sampler` | Flow steps (0: the bundle default, 4) and sampler (default: the bundle's, Euler). |
| `seed`, `has_seed` | Sentence *i* of the plan draws its noise from `seed + i`; without a seed every request differs. |
| `temperature` | Noise scale (1 = default). |
| `normalize_text` | Expand numbers, dates, times, currency, symbols and abbreviations before G2P. |

A runtime serializes its requests; use separate runtimes for concurrent synthesis. Stream callbacks run on
the calling thread and audio pointers are valid only during the callback; returning nonzero stops the
request. Errors return a status and set the thread-local `scyllasband_last_error()`.

Cancellation is checked before graph creation, before graph execution and after it returns. LiteRT CPU
also registers a cooperative SDK cancellation callback when supported. A delegated kernel may run
to completion before the SDK polls again. The model and its buffers remain alive until the invocation
returns; cancelled output is discarded, and subsequent requests can reuse the runtime.

### Model regions (Linux/Android LiteRT)

The additive `scyllasband_runtime_create_with_model_regions` entry point accepts
one `ScyllasBandModelRegion` per unique artifact path in the manifest. Supply a
readable regular-file descriptor, offset and nonzero length for each immutable
uncompressed graph. The runtime validates the ranges and duplicates descriptors
before creation returns, so the caller can immediately close its descriptors.
Lazy graph loading uses `LiteRtCreateModelFromFd`; different signatures sharing
one artifact also share its compiled model. Frontend assets and the manifest
remain regular files under the bundle directory. Unregistered artifacts still
use the original disk path. Invalid regions are rejected, not silently ignored.

The Android wrapper exposes `initializeFromApk()` as an explicit alternative
to `initialize()`. Package `.tflite` assets uncompressed. APK initialization
copies frontend assets to a separate metadata directory and retains only
native-owned descriptors for model loading. Compressed entries or a non-LiteRT
backend select the extracted installer; the original initialize method and
existing extracted bundle are unchanged. Check `usesApkModelRegions` to know
which path was selected.

### Optional persistent LiteRT CPU packed-weight cache

Linux x86-64 LiteRT CPU builds expose the additive
`scyllasband_runtime_create_with_cache(options, cache_dir, &runtime)`
entry point (or CLI `--cache-dir DIR`). NULL uses ordinary loading.
Pass a private 0700 directory owned by the current user, or a new
directory with an existing parent. No new SDK functions or dependencies
are needed: the installed LiteRT consumes `weight_cache_file_path` in its
existing `xnnpack` TOML options payload.

Each immutable regular-file graph is keyed by its filesystem identity
(device, inode, size, mtime and ctime), the loaded LiteRT library file
identity, CPU feature sets, and graph thread count. An exact identity
sidecar is verified, not just the lookup hash. A completion marker records
the packed file identity after successful compilation. A missing, incomplete,
modified or mismatched cache is not supplied to LiteRT; cache contention
also falls back to ordinary uncached loading. Advisory per-model exclusive
leases are retained until compiled-model destruction. The SDK can still
decline cache creation; cache availability is best-effort and ordinary
synthesis remains supported. Do not change the model or SDK in place while
a runtime is using it, share cache directories between machines, or manually
edit the packed files.

This is opt-in because it trades additional disk storage for initialization
time. The measured five-file bundle used 132,193,904 additional bytes
(126.1 MiB). Old cache identities are retained; there is no automatic
eviction or cleanup. Use a dedicated directory and remove it only with all
using runtimes closed. Other accelerators/platforms are not qualified
and reject enabling this mode. Android APK-region caching and GPU shader
serialization are not implemented by this API.

```bash
# The parent directory must exist; the runtime creates DIR with private permissions.
scyllasband_speak --bundle models/litert --voice scylla --text "Hello." \
    --cache-dir /path/to/private-cache
```

The real-bundle Linux CTest `scyllasband_litert_cache` uses fresh processes,
verifies exact waveform parity, persistent files, lock contention fallback,
identity/completion checks and model/SDK invalidation. For paired latency
qualification add `--pairs 6` to `tests/cache_harness.py`; it compares
normal file loading, uncached FD loading, and populated-cache FD loading.

### Optional phoneme-timed punctuation pauses

The existing request layout and synthesis functions retain their original
timing. To opt in per request:

```c
ScyllasBandTiming timing;
scyllasband_timing_init(&timing);
timing.punctuation_pause_ms = 260;
ScyllasBandAudio audio = {0};
ScyllasBandStatus status = scyllasband_synthesize_with_timing(runtime, &request, &timing, &audio);
/* Inspect status and consume audio before releasing it. */
scyllasband_audio_free(&audio);
```

For streaming, use `scyllasband_synthesize_stream_with_timing` with the same
extension. NULL selects the legacy behavior. The timing struct has a size
tag and zero reserved field; the current initializer initializes the v1
prefix only. The CLI accepts `--punctuation-pause-ms 260` for ordinary,
streaming and timed synthesis.

The finite 0–500 ms control matches Python's punctuation duration floor.
At 260 and speed 1, nominal statement/question/exclamation/ellipsis
floors are 260/300/280/380 ms, and clause pauses range from 110 to 150 ms.
These values are scaled by the requested setting and inverse speed,
then rounded to latent frames. Only silence phones immediately following
punctuation are lengthened, never shortened. Duration prediction,
target selection, flow conditioning, vocoding, and phone-duration
metadata all use the resulting durations. This is model-generated audio,
not inserted zeros, and the control does not promise measured acoustic
silence of exactly the nominal length.

Positive values are included in synthesis and audio-event metadata.
The default zero leaves existing metadata and audio unchanged. The
real-model CPU LiteRT CTest `scyllasband_pause_parity` compares exact
durations, target boundaries and PCM against the Python runtime with
shared noise. Inter-chain silence is a separate control on the
multi-record and group-speak interfaces described below.

### Multi-record and group-speak requests

The existing single-text API uses the same planner as the new structured
record interfaces. Each record supplies text, voice, optional language
and delivery. Consecutive records with the same resolved speaker,
language and canonical delivery (including range) form one continuous
chain, retaining phonetic and acoustic context across record boundaries.
A change of any of these resets the chain context. Empty or punctuation-
only records generate no audio; chain numbering follows the Python
reference even when an intervening empty record changes the chain.

```c
ScyllasBandRecord records[] = {
    {"Wait. Are you ready?", "scylla", NULL, NULL},
    {"Of course.", "ink", NULL, "energy=2.2"},
    {"Then let's go.", "scylla", NULL, NULL}
};
ScyllasBandRequest common;
scyllasband_request_init(&common);
ScyllasBandTiming timing;
scyllasband_timing_init(&timing);
timing.punctuation_pause_ms = 260;
ScyllasBandAudio audio = {0};
ScyllasBandStatus status = scyllasband_synthesize_records(
    runtime, records, 3, &common, &timing, 100.1, &audio);
/* Inspect status and consume audio before releasing it. */
scyllasband_audio_free(&audio);
```

Use `scyllasband_plan_records_json` for the sentence plan and
`scyllasband_synthesize_records_stream` for the same synthesis event
contract as single-text streaming. Only the common request's speed,
steps, sampler, seed, temperature and normalize_text are used; the
records determine the other fields. Strings remain borrowed during
the call. Empty plans are valid; rendering them returns INVALID_ARGUMENT.

The group-speak equivalents are `scyllasband_plan_group_json`,
`scyllasband_synthesize_group` and `scyllasband_synthesize_group_stream`.
They accept the original request shape with optional voice/language/
delivery defaults and text containing Python-compatible tags:
`[voice]`, `[language]`, `[voice:language:delivery]`. Empty tag fields
inherit the current settings; a nonempty delivery field replaces them.
Defaults reset on each line, including Unicode line separators.
Tag syntax is opt-in; ordinary text does not parse speaker tags.

```bash
scyllasband_speak --bundle models/litert --group \
    --text "[scylla] Wait. [ink:en_gb:energy=2.2] I'm ready." \
    --pause-ms 100.1 --punctuation-pause-ms 260 --output dialogue.wav
```

Inter-chain pause is a finite 0–60000 ms, default zero, independent of
speech speed and the punctuation floor. It prepends exactly
`floor(sample_rate * pause_ms / 1000)` zero samples to the first audio
event of each subsequent spoken chain (no leading/trailing added silence).
It is not latent-frame rounded, and follows Python's per-boundary
truncation; a fractional-sample remainder is not carried forward.

New record/group audio metadata includes absolute `sample_start`,
`pause_samples`, `speech_sample_start` and exclusive `sample_end` offsets.
The final event and one-shot summary include total `sample_count`. These
are PCM sample indices at the bundle's sample rate, not per-phone
timestamps. Existing single-text metadata is unchanged. All paths retain
the runtime's cancellation and optional lookahead semantics. The real
CPU LiteRT test `scyllasband_records_parity` compares plans, audio and
streaming with the Python runtime using identical noise, and checks
native seeded lookahead separately.

### Optional sample-indexed speech alignment

Use the append-only `ScyllasBandTimingV2` extension for single-text,
structured-record or group-speak synthesis:

```c
ScyllasBandTimingV2 timing;
scyllasband_timing_v2_init(&timing);
timing.alignment = 1;
timing.base.punctuation_pause_ms = 260;
/* Pass &timing.base to the existing timed synthesis entry points. */
```

The original timing initializer still writes exactly its original v1
prefix. Alignment defaults off. It does not change the model, solver,
duration prediction, noise or PCM. With alignment enabled, each AUDIO
event and corresponding one-shot metadata chunk contain absolute sample
offsets and an `alignment` object:

- `version`: 1; `hop`: samples per model duration frame.
- `phones`: pairs [inclusive sample start, exclusive sample end] in
  exactly the order of the existing phones and durations arrays.
  Zero-duration modifiers/control symbols retain zero-length intervals.
- `words`: actual G2P word spans with target-local phone_start/phone_end,
  absolute sample_start/sample_end, record_index, original sentence_id
  and nullable normalized text. End excludes trailing punctuation and
  silence. Labels are associated by order only when normalized
  whitespace-word count and G2P word count agree; they are not forced
  acoustic alignment. On mismatch text is null, never interpolated.
- `vrm1`: merged [exclusive absolute sample end, code] intervals for the
  VRM vowel layer (0 neutral, 1 aa, 2 ih, 3 ou, 4 ee, 5 oh). Begins
  at sample_start, including inserted chain silence. Codes use the
  existing Python mapping; unlike the frame-only HTTP header, acoustic
  Vietnamese tone tokens can retain their duration as neutral intervals.
  An unsupported phone mapping yields null for that track, not fabricated
  visemes. This is not an anatomically accurate consonant rig.
- The DONE event and one-shot summary contain sample_count. Sample rate
  comes from the audio/event or rendered WAV.

Audio events carry their alignment together with the exact PCM, not a
separate event that could race ahead of the corresponding samples.
Lookahead, cancellation and the caller-thread callback contract are
unchanged. The older Python VRM HTTP header and clients are unchanged.

```bash
scyllasband_speak --bundle models/litert --group \
    --text "[scylla] Hello world. [ink] Are you ready?" \
    --pause-ms 100.1 --alignment --output dialogue.wav --metadata dialogue.json

# No model invocation: export validated alignment from the same rendered WAV.
python -m scyllasband.alignment_export --metadata dialogue.json --wav dialogue.wav \
    --format srt --level sentence --output dialogue.srt
python -m scyllasband.alignment_export --metadata dialogue.json --wav dialogue.wav \
    --format vtt --level word --output dialogue.vtt
python -m scyllasband.alignment_export --metadata dialogue.json --wav dialogue.wav \
    --format audacity --level phone --output phones.txt
```

The offline exporter checks the complete PCM timeline, durations and
word positions, rejects inconsistent metadata, and checks the WAV's
mono sample count if supplied (or requires an explicit --sample-rate).
That check cannot prove two same-length files contain the same audio.
It rounds each absolute boundary independently to subtitle milliseconds
or nine decimal seconds for Audacity. Sentence/word text export refuses
unlabelled words; phone export remains available. Zero-length controls
remain in JSON but are omitted from label/caption files.

### Additional animation profiles

The `ScyllasBandTimingV3` append-only extension adds independent
OVR, ARKit and Live2D pose tracks on the same sample clock. It requires
alignment; VRM-1 remains available and unchanged. V1/V2 initializers
retain their existing write sizes and behavior.

```c
ScyllasBandTimingV3 timing;
scyllasband_timing_v3_init(&timing);
timing.base.alignment = 1;
timing.profiles = SCYLLASBAND_VISEME_OVR | SCYLLASBAND_VISEME_ARKIT |
                  SCYLLASBAND_VISEME_LIVE2D;
/* Pass &timing.base.base to the existing timed/record/group functions. */
```

The CLI supports repeatable `--viseme-profile ovr|arkit|live2d|all`
arguments and automatically enables alignment when one is selected.
Each selected track is added to the alignment object under
`ovr`, `arkit` or `live2d`, containing `channels` (ordered string
array) and `events` (pairs [exclusive absolute end sample, coefficient
array]). The first interval begins at the AUDIO event's sample_start;
adjacent identical poses merge within a target, and all selected
tracks end at sample_end. Each vector is a full replacement, not a
delta. Chain silence is neutral. Unsupported phone mappings return
null for the selected track, not a partial/misaligned timeline.

- OVR: Meta's 15 channels in documented order, from sil to ou.
  One-hot local IPA-to-viseme mapping, including consonant groups.
- ARKit: nine mouth/jaw coefficients, using the official names.
  Values are in [0,1]; symmetric stretch/press pairs, no eye/brow
  movements, jaw openness, closure, rounding, pucker and lower lip roll.
- Live2D: standard ParamMouthOpenY [0,1] and ParamMouthForm [-1,1].
  Negative form approximates rounding and positive form approximates
  spreading on suitable models; individual Cubism rigs can differ.

These are deterministic, approximate phoneme-driven poses, **not**
the output of Oculus LipSync, ARKit face tracking or a Live2D facial
motion model. There is no coarticulation, calibrated character rig,
tracking or smoothing in the engine. Consumers can interpolate and
retarget them on the audio playback clock. OVR channel order and
English phone group examples: [Meta LipSync guide](https://developers.meta.com/vr/documentation/native/audio-ovrlipsync-native/)
and [Meta Voice SDK viseme enum](https://developers.meta.com/vr/reference/voice/v67/enum_meta_wit_ai_t_t_s_data_viseme/).
Apple channel names: [ARFaceAnchor.BlendShapeLocation](https://developer.apple.com/documentation/arkit/arfaceanchor/blendshapelocation).
Cubism names/ranges: [Live2D standard parameters](https://docs.live2d.com/en/cubism-editor-manual/standard-parameter-list/).
Local preset weights and extended IPA mapping are project choices,
not specified by those documents.

```bash
scyllasband_speak --bundle models/litert --voice scylla \
    --text "Peter bought five things." --viseme-profile all \
    --output speech.wav --metadata speech.json
```

No animation SDKs or new dependencies are required.

### Optional streaming pipeline

On Linux x86-64 with the LiteRT CPU backend, call
`scyllasband_runtime_set_pipeline(runtime, 1)` between requests (or pass
`--pipeline` to `scyllasband_speak`). The next target's flow runs while the
current target's vocoder decodes, using only the preceding latents for its
acoustic prefix. One speculative target is allowed, within the same chain.
Callbacks stay ordered and on the calling thread; for speculative targets,
the chunk-started event means the target is about to be delivered, not that
its flow has just begun. The worker is joined before returning on success,
cancellation or failure. No ABI struct changes or default behavior changes.
Unsupported accelerators/platforms reject enabling this mode; injected
test noise uses the sequential path to preserve callback-thread semantics.
CPU thread count remains per graph; concurrent flow and decoding can use
more cores and memory than serial execution. Test on the intended device.


## Build

Run the commands below from `libscyllasband/`, or see the [repository-root Linux build and smoke test](../docs/integration.md#build-and-smoke-test-a-native-linux-library).

The LiteRT C headers (2.2.0) and ONNX Runtime headers (1.30.0) are staged under `third_party/`. Shared
libraries go under `third_party/<sdk>/lib/<platform>/` (`linux-x86_64`, `android-arm64`, `ios-arm64`, …) and
are not committed:

```bash
# LiteRT runtime (and GPU accelerator) prebuilts for the host or another platform
python scripts/stage_litert_sdk.py --download-runtime --download-gpu-accelerator --overwrite
python scripts/stage_litert_sdk.py --platform android-arm64 --download-runtime --download-gpu-accelerator --overwrite

# ONNX Runtime for Linux x86-64
curl -L https://github.com/microsoft/onnxruntime/releases/download/v1.30.0/onnxruntime-linux-x64-1.30.0.tgz | tar xz
mkdir -p third_party/onnxruntime/lib/linux-x86_64
cp -a onnxruntime-linux-x64-1.30.0/lib/libonnxruntime.so* third_party/onnxruntime/lib/linux-x86_64/
```

```bash
cmake -S . -B build/litert -DCMAKE_BUILD_TYPE=Release                          # LiteRT (default)
cmake -S . -B build/onnx -DCMAKE_BUILD_TYPE=Release -DSCYLLASBAND_BACKEND=onnx  # ONNX Runtime
cmake --build build/litert -j
ctest --test-dir build/litert --output-on-failure
```

Apple (macOS; needs the Ninja or Xcode generator for the Swift Core AI bridge):

```bash
cmake -S . -B build/apple -G Ninja -DCMAKE_BUILD_TYPE=Release -DSCYLLASBAND_BACKEND=apple -DCMAKE_OSX_DEPLOYMENT_TARGET=15.0
cmake --build build/apple
build/apple/scyllasband_speak --bundle ../scyllasband/models/coreai --voice scylla --text "Hello." --accelerator auto \
    --output hello.wav
build/apple/scyllasband_speak --bundle ../scyllasband/models/coreai --voice scylla --text "Hello. Again." --timings 4
```

`--timings N` speaks the text N times in one process and prints load, first-audio and total times as JSON. For iOS apps,
use the `ScyllasBandKit` pod (`ScyllasBandKit.podspec`, [apple/README.md](apple/README.md)).

| CMake option | Default | |
| --- | --- | --- |
| `SCYLLASBAND_BACKEND` | `litert` | `litert`, `onnx` or `apple` |
| `SCYLLASBAND_LITERT_INCLUDE_DIR`, `SCYLLASBAND_LITERT_LIBRARY` | staged SDK | LiteRT headers and `libLiteRt` |
| `SCYLLASBAND_ONNXRUNTIME_INCLUDE_DIR`, `SCYLLASBAND_ONNXRUNTIME_LIBRARY` | staged SDK | ONNX Runtime headers and library |
| `SCYLLASBAND_BUILD_TOOLS` | `ON` | `scyllasband_speak` |
| `SCYLLASBAND_BUILD_TESTS` | `ON` | unit tests (and the parity test, see below) |

The library target is `scyllasband_native` (alias `scyllasband::native`). Only `scyllasband_*` symbols are
exported. On Android, pass the `libLiteRt.so` from the `com.google.ai.edge.litert:litert` AAR or the
`libonnxruntime.so` from the `com.microsoft.onnxruntime:onnxruntime-android` AAR for `${ANDROID_ABI}`.

LiteRT runs on CPU through XNNPACK. `SCYLLASBAND_ACCELERATOR_GPU` and `_AUTO` load the GPU accelerator
library from the directory of `libLiteRt` and run the ops it supports on the GPU, the rest on the CPU; with
`_AUTO`, a graph that the GPU accelerator cannot compile runs entirely on the CPU instead of failing.

## Command-line tool

```bash
build/litert/scyllasband_speak --bundle ../scyllasband/models/litert --voice ink \
    --delivery energy=2.3 --seed 2027 \
    --text "Keep this between us." --output keep.wav --metadata keep.json
```

`--plan-only` prints the sentence plan; `--stream` prints the stream events.

## Tests

`ctest` runs the unit suites (`events`, `durations`, `context`, `delivery`, `sentences`, `segments`,
`normalizer`, `unicode`, `targets`) against fixtures produced by the Python runtime; `targets` also runs the
streaming loop on fake graphs. Regenerate them after a reference
change:

```bash
PYTHONPATH=.. python tests/generate_fixtures.py
```

`tests/parity_harness.py` compares the built library with the Python runtime on a bundle of the build's
flavor: text normalization, sentence splitting, punctuation segments and Unicode handling; G2P phones and word
starts; per-target durations, latents (given the same noise) and decoded audio with passage context and
prefix; the long-form plan, targets and whole-passage audio. It needs numpy and `onnxruntime` or `ai-edge-litert`:

```bash
PYTHONPATH=.. python tests/parity_harness.py --library build/litert/libscyllasband_native.so \
    --bundle ../scyllasband/models/litert --report parity.json
```

Configure with `-DSCYLLASBAND_PARITY_BUNDLE=<bundle> -DSCYLLASBAND_PARITY_PYTHON=<python>` to run it under
`ctest` as `scyllasband_parity`.

With a LiteRT parity bundle configured, CTest also runs `scyllasband_litert_binding`: real-model
PCM comparison against full input writes for all four unfused solvers, request isolation, ordinary-call
and failed-write invalidation, and cancellation between evaluations. The native CPU backend binds the
14 invariant estimator inputs once per synthesis target; GPU/auto and other backends retain the full
write path. A scoped binding is never valid across synthesis targets or a failed invocation.

On Linux x86-64, the same LiteRT parity configuration adds
`scyllasband_litert_pipeline`, which exercises real-model PCM parity,
ordered caller-thread callbacks, bounded overlap, prompt first-audio
delivery, cancellation, worker failures, and recovery. For repeatable
public C ABI qualification and paired latency measurements:

```bash
PYTHONPATH=.. python tests/pipeline_harness.py --library build/litert/libscyllasband_native.so \
    --bundle ../scyllasband/models/litert --threads 2 4 --pairs 4
```

With a Linux LiteRT parity bundle, `scyllasband_litert_model_regions` uses
a real uncompressed APK-style ZIP archive, including non-page-aligned regions,
and compares C ABI audio and metadata against conventional file loading. It
also tests invalid ranges/paths, missing and duplicate regions, descriptor
ownership across lazy loading, and descriptor cleanup. The Android device
probe is in `../examples/android/qualification/ApkModelRegionProbe.kt`.

The Unicode tables in `src/scyllasband_unicode_tables.inc` are pinned to Unicode 15.0.0 (CPython 3.12).
Regenerate them with `python3.12 tools/generate_unicode_tables.py`, and use the same Python version to
regenerate the fixtures and run exhaustive Unicode parity. Both generators reject a different Unicode
database version to prevent accidental drift. The Python runtime still supports its declared Python
versions; characters introduced or reclassified in other Unicode versions may differ from the native
baseline. Upgrading that baseline requires regenerating the tables and fixtures together and rerunning parity.

### Python native facade

The same shared library can be used directly by Python:

```python
from scyllasband import NativeScyllasBandRuntime, SynthesisRequest

with NativeScyllasBandRuntime.from_bundle(
    "scyllasband/models/litert",
    library="/absolute/path/to/libscyllasband_native.so",
    threads=2,
) as runtime:
    result = runtime.synthesize(
        SynthesisRequest("Hello world.", "scylla", seed=5),
        alignment=True, viseme_profiles=("ovr", "arkit", "live2d"),
    )
```

The library must be a trusted local build with ABI 2.0.0 and the
required additive V3 timing, group, record, cache and pipeline exports,
and its linked graph SDK must be available. No discovery or fallback.
Alternatively pass `native_library=...` to the existing
`ScyllasBandRuntime.from_bundle` (native_cache_dir, native_pipeline,
native_accelerator are the corresponding opt-in options). The selected
graph backend must match any requested backend. Do not pass Python
compute_units or assume the native runtime exposes Python Engine
internals. Native and NumPy noise generation differ.

The native facade provides plan_text/plan_records/plan_group,
synthesize/render_records/render_group, synthesize_stream and
synthesize_group_stream. Use shared SynthesisRequest and streaming
options (alignment=True, viseme_profiles, pause_ms and
punctuation_pause_ms). Optional cache_dir and pipeline=True require
the qualified native backend/accelerator described above. All arrays
and JSON returned to Python own their memory.

Streaming iterators use a bounded handoff and must be exhausted or
closed; use contextlib.closing if breaking early:

```python
from contextlib import closing
with closing(runtime.synthesize_stream(
    [{"text": "Hello.", "voice": "scylla"}], alignment=True
)) as events:
    for event in events:
        if event.type == "audio_chunk":
            # event.audio and event.metadata own their data
            play(event.audio, event.sample_rate)
```

Cancel from another thread with runtime.cancel(); it signals native
cooperative cancellation and raises NativeCancelled in the stream.
For a caller-provided threading.Event, pass it as cancel_event to
the stream and use runtime.cancel(cancel_event=that_event) to target
that particular operation. Do not close a busy runtime; close/cancel
and finish the stream before releasing it. Only Linux x86-64 LiteRT CPU
has been qualified through this facade so far.

### Opt-in graph profiling

Between requests, call `scyllasband_runtime_set_profiling(runtime, 1)`
to enable and reset graph counters (without unloading graphs).
`scyllasband_runtime_profile_json(runtime, &json)` returns a snapshot;
release with `scyllasband_string_free`. Disable/reset with 0.
Do not call inside callbacks. Each component reports successful
`opens`, `runs`, cumulative `open_ms` and `run_ms`. The mode
is off by default. Timing is wall time at the graph boundary,
including backend copies and any lazy setup, not kernel time.
Overlapping graph calls can sum to more than request wall time.
The Python native facade exposes set_profiling and profile_snapshot;
ordinary synthesis with older ABI-compatible libraries is unaffected.

### Explicit graph preparation (CPU LiteRT)

Applications with known workloads can open selected manifest component
sessions during idle startup, without generating speech:

```c
const char* names[] = {"g2p", "duration_predictor", "vector_context_encoder",
                       "vector_estimator_128", "vocoder_128"};
scyllasband_runtime_prepare_graphs(runtime, names, 5);
```

Check the returned status. The entire name list is validated first.
Cancellation or backend failure can leave successfully opened sessions
cached. Preparation is synchronous and should occur between requests,
not in a callback. It does not invoke graphs, guarantee every later
bucket is ready, or lower total startup work. Other accelerators are
rejected. Python native facade: `runtime.prepare_graphs(names)`.
The existing `warmup` method still runs a short utterance.

Use `python -m scyllasband benchmark ... --native-library PATH
--prepare-graphs g2p,duration_predictor,vector_context_encoder,vector_estimator_128,vocoder_128
--profile` (one command) to measure preparation separately from first
audio. See the varied-text engineering baseline for the startup tradeoff.

### Experimental additional speaker identities

The offline Python module `scyllasband.voice_blend` can expand the
exact audited v2-20261020 14-voice LiteRT export into a separate model
bundle. It interpolates actual speaker/locale conditioning tables and
per-row quantized speaker embeddings in all three conditioned graphs.
It retains original speaker IDs and rejects other source revisions.
This is an experiment in synthetic identity design, not voice cloning
or a new runtime control; subjective quality still requires listening.

```bash
python -m scyllasband.voice_blend --bundle /path/to/14-voice-v2/litert \
  --output /new/voice-design/litert --blend silk:scylla:gwen:0.5
```

The output directory must not exist. Use the output bundle explicitly;
the source is not modified. See
[engineering qualification](../docs/engineering/2026-12-02-voice-design.md).

### Experimental reusable voice preview

The pinned 14-voice LiteRT source can be converted locally to a
preview-only graph contract by `scyllasband.dynamic_conditioning`.
Use `DynamicPreview` from Python with a new private output directory
and a current native library. It computes the same speaker-conditioning
rows as static export and passes 2562 float32 values via the additive
`scyllasband_synthesize_dynamic` one-shot C ABI. The preview contract
requires those values; ordinary static bundles reject the dynamic API.
The native runtime copies/validates the payload and scopes it to
one serialized synthesis. See the header for layout. This is an
experimental CPU LiteRT graph contract, not general speaker cloning,
streaming or an ordinary deployment bundle. Close the preview before
removing its files. Static export remains the supported portable
voice-design output.

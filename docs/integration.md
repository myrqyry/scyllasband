# v2 integration and qualification

This branch retains the upstream measured-delivery v2 model contract and C
ABI version 2.0.0; additional functions and size-tagged timing structures
are additive. Select a trusted local build and matching graph SDK. Do not
silently switch backend or model release when initialization fails.

## Compatibility

| Path | Bundle | Branch qualification |
| --- | --- | --- |
| Python ordinary | v2 measured delivery | Linux x86-64 LiteRT CPU real model |
| Native ordinary and Python C ABI facade | v2 measured delivery | Linux x86-64 LiteRT CPU real model, long-form parity |
| Android JNI / Kotlin | v2 LiteRT | Physical ARM64 device: APK regions, dialogue, alignment, cancellation; later engine cross-builds |
| Apple ObjC / Swift consumer | v2 Core ML / Core AI | Wrapper source updated; new SDK/device path not qualified |
| ONNX / GPU / auto | ordinary compatible v2 graphs | Upstream support retained; new CPU-specific optimizations not qualified there |
| Static speaker blends | exact 14-voice v2-20261020-apple LiteRT source | Native Linux CPU; original IDs and endpoint PCM preserved |
| Dynamic voice preview | private preview-conditioning v1 | Native Linux CPU only; explicit payload; not a deployment bundle |
| v3 / v4 | different graph contracts | Not supported by this branch |

The earlier v2-20261006 ten-voice source remains valid for ordinary
synthesis. Download the newer bundle to a separate location when needed:

```bash
python -m scyllasband download --flavor litert --revision v2-20261020-apple \
  --models-dir ./models-v2-14 --yes
python -m scyllasband validate-bundle ./models-v2-14/litert
python -m scyllasband list-voices ./models-v2-14/litert
```

Do not add downloaded models, compiled binaries, temporary galleries or
credentials to Git. Model provenance and supported locales come from the
manifest. Seeded output is reproducible within a qualified implementation,
but native and NumPy random-noise generators differ.

## Build and smoke test a native Linux library

From the repository root, with the existing Python dependencies installed:

```bash
PYTHON="$(command -v python)"
SDK="$("$PYTHON" -c 'import ai_edge_litert, pathlib; print(pathlib.Path(ai_edge_litert.__file__).parent / "libLiteRt.so")')"
BUNDLE="$PWD/models-v2-14/litert"
test -f "$SDK"
cmake -S libscyllasband -B build/native -DCMAKE_BUILD_TYPE=Release \
  -DSCYLLASBAND_LITERT_LIBRARY="$SDK" \
  -DSCYLLASBAND_PARITY_BUNDLE="$BUNDLE" \
  -DSCYLLASBAND_PARITY_PYTHON="$PYTHON"
cmake --build build/native -j2
ctest --test-dir build/native --output-on-failure
LIB="$PWD/build/native/libscyllasband_native.so"
python -m scyllasband doctor --bundle "$BUNDLE" --native-library "$LIB"
build/native/scyllasband_speak --bundle "$BUNDLE" --voice scylla \
  --text "Hello there." --seed 5 --steps 4 --sampler heun \
  --output hello.wav --metadata hello.json --alignment
```

The staged LiteRT SDK headers are 2.2.0; the measured Linux path used
SDK 2.3.0. If the wheel does not supply this library, use the staged
SDK procedure in the [native build guide](../libscyllasband/README.md#build).
A successful doctor is a layout/ABI/dependency inspection, not inference.

## Application paths

- **Ordinary Python**: `ScyllasBandRuntime.from_bundle`, `synthesize`,
  `render_records`, `synthesize_stream`. Use shared request and stream
  event types; optional phoneme-timed punctuation pause floors.
- **Native Python**: explicit `NativeScyllasBandRuntime` context manager.
  Pass `alignment=True` and optional `viseme_profiles=("ovr","arkit","live2d")`.
  Structured records and tagged groups support exact inter-chain silence.
  Exhaust or close streaming generators; one operation per runtime.
  Cancel is cooperative, and callbacks must not reenter or destroy the runtime.
- **C/C++**: see [native API](../libscyllasband/README.md#c-api) for
  ownership, size-tagged timing, alignment and cancellation. Use the
  matching free functions for PCM and JSON.
- **Android**: [sample and detailed wrappers](../examples/android/README.md).
  File-region loading is opt-in for uncompressed APK model assets.
- **Apple**: [wrapper](../libscyllasband/apple/README.md) and
  [sample](../examples/ios/README.md). New detailed wrapper requires
  SDK and device testing.
- **HTTP/WS**: [authenticated local speech API](../README.md#local-speech-api-optional).
  API-only factory excludes the legacy Lab; the default is Python,
  and native is explicitly selected by environment. No public binding,
  cloud aliases or pre-commit token synthesis. HTTP results are buffered.
- **Voice Studio**: [design, audition and export](voice-studio.md).
  Do not use the private dynamic graph bundle as a normal TTS bundle.

## Timing and animation

Output is mono at 24 kHz. Native alignment reports absolute sample
indices, exclusive ends, and a 512-sample latent hop. Silence inserted
between chains is included in the timeline. Use the audio playback
clock, not wall time or callback arrival. Word labels can be null when
normalization and G2P grouping cannot be mapped safely. Profiles are
heuristic mouth poses, not facial tracking or anatomically measured
visemes. The [native alignment guide](../libscyllasband/README.md#optional-sample-indexed-speech-alignment)
documents the schema and offline SRT, VTT and Audacity export.

## Performance choices

Default ordinary synthesis retains sequential execution. CPU LiteRT
native opt-ins include private packed-weight caching (Linux x86-64),
one-target flow/vocoder overlap, and explicit graph preparation.
The cache is not a portable artifact or bounded disk cache; use a
trusted private directory with an existing parent. Preparing sessions
moves initialization earlier, not necessarily reducing total work.

```bash
python -m scyllasband benchmark --bundle "$BUNDLE" --native-library "$LIB" \
  --threads 2 --steps 4 --sampler heun --seed 5 --profile --repeats 5
```

On the older v2 bundle, warm native flow estimation dominated the
measured CPU request (~77% on the test passage). The populated cache
reduced first-request latency in the qualification runs. Preparing
the first estimator/vocoder pair increased process RSS substantially;
additional bucket signatures shared compiled model weights. See
[baseline](engineering/2026-12-02-benchmark-profiling.md),
[varied corpus and residency](engineering/2026-12-02-varied-text-warmup.md)
and [raw reports](engineering/benchmarks/). These are specific
configurations and passages, not general benchmark guarantees.

## Verification commands

From the repo root with dependencies already installed, run
`python -m unittest discover -s tests`. For API tests install the
optional server and server-test dependencies first. For real-model
qualification use the explicit bundle/library flags on the scripts
in the [Voice Studio guide](voice-studio.md) and CTest above.
`tests/qualify_speech_api.py` uses a real isolated TCP server and the
default local LiteRT bundle; select the native library by environment
for the native service variant.

At the last implementation checkpoint: 117 Python cases (116 passed,
one skip); 23 native CTest suites passed after dynamic conditioning.
Studio and TCP checks exercise real inference, not just fixtures.
See [engineering evidence](engineering/README.md) for exact scope.

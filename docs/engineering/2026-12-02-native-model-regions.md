# Native model regions and Android APK loading — 2026-12-02

Audit #11. Prior checkpoint 417829f. Additive C ABI
`scyllasband_runtime_create_with_model_regions`, preserving the old create
entry point and all existing structures. Linux/Android LiteRT only.
The backend checks readable regular-file descriptors, nonzero lengths,
bounds/overflow, relative artifact paths, duplicate and unknown paths;
it duplicates descriptors close-on-exec and retains them through model
destruction. Manifest and frontend assets remain regular files. Region
loading uses the SDK's LiteRtCreateModelFromFd. Ordinary paths continue
to use LiteRtCreateModelFromFile. Signature/bucket model sharing remains
unchanged. No file extraction in the region path.

Android wrapper: opt-in initializeFromApk(), unchanged initialize().
AssetManager.openFd supplies each unique manifest model region; the
manifest and frontend assets are installed separately in bundle.metadata.
Native duplication permits Java descriptors to be closed after init.
Compressed entries or non-LiteRT backend use the extracted installer;
existing extracted copies are not removed. The actual selection is
exposed as usesApkModelRegions. AUTO preserves the existing CPU fallback.
JNI validates array lengths, nonnegative offsets and positive sizes.
Region errors are not silently replaced by a different graph.

## Linux real-bundle regression

Initial regression failed because the public symbol did not exist.
New model_regions_test.py creates one actual ZIP_STORED APK-style archive
with five 16-byte-aligned (not all page-aligned) graph regions and only
frontend metadata on disk. Invalid fd/size/bounds/paths, unknown and
duplicate/missing registrations are rejected without leaked descriptors.
After creation, original FD closed and archive unlinked. Lazy model
opens succeeded, Scylla and Ink audio matched the original regular-file
path byte-for-byte (23,552 and 120,832 samples), with identical
nontiming metadata. All five unique models (163,152,848 bytes) loaded
from the archive. Runtime teardown released owned descriptors.
Full CTest 14/14 passed, including real-model reference parity.
Python unittest 78 passed/1 existing skip.

## Physical Android qualification

Pixel 10 Pro, ARM64, actual installed device; separate temporary package
org.scyllasband.regionprobe, never RikkaHub or Aster. Local NDK
28.2.13676358, CMake Release, existing ARM64 LiteRT binary from
RikkaHub's staged SDK, Kotlin 2.3.20 compiler and Android build-tools
36.0.0. Actual project JNI/engine and Kotlin wrapper compiled without
changing the project's pinned Gradle/NDK versions. Built a minimal
signed APK using cached local tools, with all five .tflite assets
ZIP_STORED. Test source preserved in
examples/android/qualification/ApkModelRegionProbe.kt.
The physical test used the public Kotlin API, real AssetManager.openFd,
and native CPU synthesis (2 threads, Scylla, seed 5, 4 steps).
It asserted direct mode selected, no extracted graph files and no full
bundle before synthesis. After initialization (Java FDs closed),
longer text exercised lazy model loading. Callback cancellation,
recovery and exact PCM comparison against the original extracted
installer all passed.

Observed device output:
APK region device test passed; samples=149504, metadata_bytes=1148533,
avoided_graph_bytes=163152848; exact PCM and cancellation recovery.

149,504 samples = 6.229 seconds at 24 kHz. Direct mode copies
1,148,533 bytes of metadata and avoids an additional 163,152,848 bytes
of extracted model files (155.59 MiB). This is app-private extracted
storage saved for a fresh direct install, not the APK download size or
a guaranteed reduction in RSS/startup time. The temporary APK package
was uninstalled after qualification; no changes to existing apps.
Full pinned Gradle app build was not attempted because AGP 9.1.0 and
NDK 29 are not installed. Compressed-asset fallback and GPU/AUTO device
paths have not been separately exercised. No downstream integration or push.

#12 remains blocked by cache-option symbols missing in the actual
Linux and Android libraries; see v2 hardening pass. Do not claim cache
persistence based on declarations alone.

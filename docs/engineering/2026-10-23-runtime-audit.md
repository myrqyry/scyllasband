# Scylla's Band v2 runtime audit — October 23, 2026

Source baseline: upstream `e064dc4` (October 20, 2026). Work performed in the **active checkout** `the local Scylla checkout` on branch `aster/scyllasband-v2-hardening` rather than creating another stranded worktree. The supplied nine-item review was investigated against this source, not accepted blindly.

| Supplied finding | Disposition and evidence |
|---|---|
| 1. Download cross-directory EXDEV | **Not reproduced / rejected as proposed.** `TemporaryDirectory(dir=target.parent)` ensures the rename source and target share a parent filesystem. `rename` provides atomic same-filesystem promotion; `shutil.move` may copy across volumes and lose atomicity. New tests cover replacement and rollback after an injected promotion failure. |
| 2. Core AI loop race and leak | **Fixed** serialized execution and finalization of the loop only after the final factory/session reference disappears. A fake async Core AI backend reproduced concurrent `run_until_complete` failure red-first and verified serialized runs plus closed loop green. Real Core AI execution on macOS is **unverified**. |
| 3. Apple strided output gather | **Optimized cautiously** with a contiguous row-major fast path in the Swift Core AI bridge and Core ML Objective-C++ graph; padded/noncontiguous paths retain their strided copies, with singleton-axis stride handling. Apple builds and real-device performance measurements are **unverified** from Linux. |
| 4. ONNX path on Windows | **Fixed** by decoding UTF-8 using `std::filesystem::u8path` and passing the native path type to ONNX Runtime. C++17 Linux syntax check with staged ONNX headers passed; Windows compilation and Unicode-path integration remain **unverified**. |
| 5. LiteRT opaque options leak | **Fixed the reviewed failure path**, conditional destruction of an unattached `LiteRtOpaqueOptions` if `LiteRtAddOpaqueOptions` fails. The SDK header documents ownership transfer on append. Native LiteRT build passed; forced-error injection was not performed. The supplied heading about tensor-buffer unlocking did **not** match the code. |
| 6. v2 fallback sampler/steps | **Fixed and tested** in Python runtime and C++ engine (both header and constructor), plus Kotlin/C/Apple comments. C++ fallback test first failed at 8/Heun and passed at 4/Euler. Explicit bundle settings still override fallbacks. |
| 7. Empty-plan C ABI error | **Already guarded upstream.** `synthesize_plan_stream` throws `std::invalid_argument("Nothing to speak: the text has no words")` for empty chunks before dispatching any `kPlan` events; `guarded` maps invalid_argument to `SCYLLASBAND_ERROR_INVALID_ARGUMENT`. A native regression test ensures the invariant. The proposed later callback guard is redundant. |
| 8. Optional Apple bundle components | **Fixed and tested** manifest validation for bucketed G2P components and optional fused vector-flow components, including input signatures and artifact checks. |
| 9. Lazy inverse phoneme map | **Fixed and tested** eager inverse-map initialization, preserving `_id_to_token` private interface without a first-use mutation race. |

## Verification limits

- Python test suite: 54 passed, two additional subtests passed.
- C++ LiteRT-native: clean configure and build via staged locally installed LiteRT shared library; 9/9 CTest suites passed.
- C++ ONNX source: Linux C++17 syntax-only compile passed using staged ONNX headers, without linking/running ONNX inference.
- No model download, Android APK build/install, macOS/iOS toolchain, Windows toolchain, hardware performance benchmark, end-to-end synthesized audio, remote push, or automatic publishing.
- The supplied sample voice-quality and speed claims remain upstream claims, not independently measured here.

## Before external publication

Run the Apple sample and native unit tests (Core ML and Core AI output parity including noncontiguous buffers), test the Windows ONNX path with a Unicode model directory, exercise the LiteRT add-option failure with fault injection, and run a real audio sanity check. Those checks are separate from passing the tests above.

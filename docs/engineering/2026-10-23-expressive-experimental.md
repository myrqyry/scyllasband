# Experimental expanded delivery and solver budgets — 2026-10-23

Building on the checked-in v2 hardening commit `c2325bd`, this work addresses the user-supplied proposal for full 0–4 delivery controls and selectable ODE solver compute budgets.

**Claims and limitations:** Higher NFE does **not** establish better sound quality. The v2 model's flow was distilled for 4-step Euler. Wider delivery is outside the conservatively supported output ranges, so expect potentially degraded timbre, pronunciation and stability. No trained singing or automatic emotional performance is added.

## Contracts implemented

- Python `resolve_delivery(..., expand_range=True)`, inline `range=expanded` / `range=standard` markers, and distinct per-plan-chunk expansion flags. Expanded values survive group tags, normalization, planning, chain identities, tensor creation and rendering. The safe clamped mode remains default. Explicit `range=standard` takes priority over a global expanded setting.
- Python API and CLI `quality=draft|standard|high|ultra`, with explicit `steps`, `sampler`, `temperature` taking priority. Compute budgets: draft 2 Euler (2 NFE), standard manifest 4 Euler (4 NFE), high 8 Heun (16 NFE), ultra 16 RK4 (64 NFE). Noise scales 1, 1, 0.92, 0.88 respectively. `midpoint` and `rk4` are supported independently of tiers. Nonmatching solver/step combinations bypass Apple-style fused graphs.
- Native C++ delivery parser recognizes the inline range marker and retains it through `Delivery::spec()`. Native step solver adds midpoint and RK4, tested on fake graphs. Appending sampler enum values does not change the struct layout.
- Binary-compatible C ABI adds `scyllasband_request_set_quality` to configure existing request fields. **The public `ScyllasBandRequest` struct is not extended**: doing so would cause older prebuilt clients to pass smaller allocations to newer binaries.

## Local validation

- Python regression tests with fake graph and plan runtimes, including per-tag expanded output and NFE counts.
- Native C++ CTest against fake graph fixtures and LiteRT build.
- New native C ABI quality helper called from Python ctypes against the **actual linked library** and verified for all four tiers and rejected invalid tier.

This source does not prove real model audio improvement or mobile/Apple platform build success. Before presenting any presets as perceptual quality upgrades, compare real synthesized audio across seeds and voices, and validate Apple Core ML/Core AI unfused inputs and all Android/iOS bridge configurations. Existing work remains in the active `the local Scylla checkout` checkout.

## Mobile bridge continuation — local checkpoint

### Android
- Added `expandedRange` to the Kotlin delivery data class and `quality` to segment settings. A prefixed `range=expanded,` spec reaches the existing native C ABI's delivery parser. JNI passes the selected tier to `scyllasband_request_set_quality`, preserving any **positive explicit step override**. No new C request struct fields or mobile ABI struct-size mismatch.
- The Android sample's speaker settings dialog has an opt-in range switch, slider range changes (0–4 or conservative limits) and a compute-preset picker. Quality and range are stored in saved script/settings JSON with legacy defaults. Group-speak tag import accepts `range=expanded` or `range=standard`; regression tests cover both.
- Android SDK is at `~/Android/Sdk`. The repo pins NDK **29.0.13113456**, but that exact NDK is not installed. For **compile/test validation only**, temporarily used installed **28.2.13676358** and restored the build file afterward. Both `:scyllasband-android:compileDebugKotlin`, `:app:compileDebugKotlin` and both `testDebugUnitTest` tasks passed (Gradle 44 tasks, final run 2 executed / 42 up-to-date). JNI source was syntax-checked with installed NDK 28's aarch64 Android target.
- **Not proven:** pinned NDK 29 compilation, staging/linking native Android LiteRT shared libraries, building a runnable APK, installing/playing audio on a physical phone.

### Apple (Core ML / Core AI sample)
- The Swift app provides a toggle for 0–4 delivery sliders and a compute-preset picker. The request bridge forwards `expandedDeliveryRange` through a delivery-string prefix, then sets the C quality helper. Positive `steps` overrides the preset.
- Newly saved Swift `Codable` properties use optional backing storage with default accessors, so older saved segments lacking those keys remain decodable.
- **Not proven:** iOS/macOS compilation, storyboard/rendering/runtime tests, device performance, or Core ML/Core AI parity. This development machine does not have Xcode or Swift tooling.

### Other verified paths
- Python suite: 61 passed, one expected skip when no native library path is configured; 6 additional subtests passed. Native quality ABI regression executes (1 passed plus four tiers) when `SCYLLASBAND_NATIVE_LIBRARY=/tmp/scyllasband-v2-audit-20261023/build-litert/libscyllasband_native.so` is supplied.
- Native C++ LiteRT build and all 9 CTest suites green. The native request-quality helper was also exercised with the compiled shared library. No publishing, model re-download, system runtime changes, or phone installation performed.

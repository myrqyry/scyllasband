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

This source does not prove real model audio improvement or mobile/Apple platform build success. Before presenting any presets as perceptual quality upgrades, compare real synthesized audio across seeds and voices, and validate Apple Core ML/Core AI unfused inputs and all Android/iOS bridge configurations. Existing work remains in the active `~/loam/scyllasband` checkout.

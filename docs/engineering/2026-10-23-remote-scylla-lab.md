# Scylla Lab — private phone audition workbench (2026-10-23)

## Goal

Let the user audition experimental Scylla's Band v2 delivery and sampling settings from a phone while away from the PC, then send **the exact generated WAV** to the already running local Voxa RVC converter and compare both clips. Do not silently substitute a different TTS engine or rerender the source audio for the A/B comparison.

## Architecture and boundaries

- Source: `scyllasband/playground_server.py` (FastAPI; installed v2 Litert runtime), `playground/index.html`, `style.css`, `app.js`. Source models are in the existing `scyllasband/models/litert` bundle; no new models are downloaded.
- User service: `~/.config/systemd/user/scyllasband-lab.service`, installed from `playground/scyllasband-lab.service`. Bind **only 127.0.0.1:4336**. Start/login: `systemctl --user enable --now scyllasband-lab.service`. Status: `systemctl --user status scyllasband-lab.service`. Restart only this service: `systemctl --user restart scyllasband-lab.service`.
- Tailscale Serve: HTTPS `8446` -> `http://127.0.0.1:4336`, **tailnet only** (not Funnel or open internet). Existing Tailscale 4318 Aster and 8443/8444/8445 Comfy mappings were preserved.
- Verified link: `https://yuzu-mint-1.tail8f0b52.ts.net:8446/`. Aster Remote settings links here from `~/loam/aster/remote/public/index.html`. Phone requires Tailscale on and PC online, with the user session running. `loginctl show-user myrqyry -p Linger` reported `Linger=no`; we did not change login/session policy.
- Per-session clips are **only browser object URLs**. Explicit Download WAV buttons save audio on the phone. Server does not store requests or generated WAVs. Refreshing/OS tab eviction clears clip comparisons; downloaded WAVs remain.
- GET `/api/status` supplies real voices and only Voxa's currently offered local RVC models. POST `/api/synthesize` validates bounded text/axes/quality and returns actual 24 kHz PCM WAV; requests are serialized. POST `/api/convert` verifies one bounded mono24k original WAV, refuses path traversal and unavailable RVC models, and posts the exact audio to the pinned loopback `http://127.0.0.1:8000/api/voxa/rvc/convert`. Voxa's own real output WAV is returned to the browser. RVC cannot silently replace the raw result on failure.
- CSP, no-store, same-origin requests, no external JS/assets, strict model identifier and input validation. Tailscale provides network membership; no separate public password was added. **Do not expose this loopback-only server through Funnel or an unrestricted LAN bind.**
- Delivery full 0–4 range and solver/steps/seed overrides are genuine v2 runtime options; preset names indicate compute budgets, **not measured fidelity rankings**. No RVC vocal-clone generation in the browser; it only uses operator-installed models.

## Verification evidence

- Direct model: real local 24 kHz PCM from `ScyllasBandRuntime.from_bundle(..., backend="litert")`.
- HTTP real Scylla: POST `/api/synthesize` with expanded values energy=3.6, tension=1.3, valence=3.1, assertiveness=2.6; voice=scylla, seed=43 -> HTTP 200; **24 kHz, 116,736 frames, 4.86 seconds**, output created in ~2.14 s. Local isolated smoke file: `/tmp/scyllalab-real-20261023.wav`.
- HTTP real Voxa: same WAV base64 to `/api/convert` using `blends/anny50_nyanners50_hybrid48k_v2.pth`, transpose=0 -> HTTP 200; **48 kHz, 4.84-second WAV**, conversion ~16.47 s. Local smoke file: `/tmp/scyllalab-real-rvc-20261023.wav`. Sample files are not canonical; replay through the page.
- Private Tailscale HTTPS tested with DNSName/SNI and tailnet IP using `curl --resolve yuzu-mint-1.tail8f0b52.ts.net:8446:100.85.12.14`: certificate validated (verify=0), index 200, status 200 with 10 voices/14 local RVC models. The Linux desktop's ordinary DNS did not resolve its own Tailscale MagicDNS hostname; phone DNS is untested and requires a working tailnet connection.
- Headless Chrome rendered the actual page and hydrated voice/RVC selects without relying on server-side HTML alone.
- Global repository pytest, focused playground tests, invalid model and voice negative HTTP checks; remote Aster test suite: 149 passed. Source JS passed `node --check`.
- Actual **Pixel device playback, Android audio focus, lock-screen behavior, long ultra-quality generation, cold boot/login, and physical-phone MagicDNS remain unverified**. Do not present the setup as proven on the phone until user tests.

## Recovery

If unavailable: (1) connect Tailscale on Pixel; (2) ensure yuzu-mint is online; (3) `systemctl --user status scyllasband-lab.service`; (4) `tailscale serve status` must include 8446 (do not reset other mappings); (5) locally `curl http://127.0.0.1:4336/api/status`. Restart only this user unit if code changed. To remove just the exposure: `tailscale serve --https=8446 off`. The workbench can run locally without any tailnet exposure.

Do not push, release, install or restart Aster, ComfyUI, Voxa, or unrelated services for this test workbench.

## 2026-10-23 UI/settings audit continuation

- Audited the phone Lab against the v2 `SynthesisRequest` contract. Its
  delivery axes, opt-in expanded flag, quality tier, explicit solver/step
  overrides, speed, optional seed, Voxa model and transposition were already
  passed to actual synthesis/conversion. It **had not exposed** optional
  `language` and `temperature` inputs, even though the backend accepted
  them. Both controls are now surfaced: languages follow the selected voice's
  real manifest entries; blank means voice default, and blank temperature
  means the selected compute preset's value.
- Added a bounded model-validation regression for temperature/language. This
  is an interface-completeness change, not a claim of better acoustic quality.
- Aster's **normal speech interface** is a separate route. Its new optional
  controls were integrated in `~/loam/aster` commit `afa1048` and still
  default to original standard/conservative behavior. Setting a preference
  in the Lab does **not** automatically change Aster's chat speech preferences.

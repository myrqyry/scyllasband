# Scylla Lab: fair blind A/B comparisons and per-axis Auto

2026-10-23 · Active checkout: `the local Scylla checkout` / `aster/scyllasband-v2-hardening`.

## Why

The original Lab made good ad hoc auditioning possible, but comparing two compute
presets by manually retyping settings could change the seed, delivery,
temperature or phrasing between clips. That is not a controlled A/B test.
The UI also only exposed numeric delivery values, despite the model's existing
presence-mask contract distinguishing an unspecified axis (Auto) from neutral 2.

## Changes

- Each of the four delivery axes now has an independent **Auto** checkbox in
  the phone Lab. Auto sends JSON `null`, disables that numeric slider, and
  leaves its presence bit false inside the model via existing
  `delivery_tensors`. Numeric neutral 2.0 remains a deliberate present input.
  Named delivery presets explicitly reset Auto to an actual numeric value.
  Both conservative and opt-in expanded numerical ranges remain unchanged.
- New **Generate blind pair** in Scylla Lab compares the selected quality
  preset against another, retaining the exact voice, text, language,
  delivery (including Auto), expanded flag, speed, and seed. If a seed was
  omitted it generates one shared unsigned 32-bit seed and exposes it on
  reveal. It fixes the noise temperature to 1.0 on both sides unless the user
  explicitly supplies another shared value. Fine solver/step overrides are
  intentionally **excluded** because they would defeat the comparison.
- The two WAVs are generated serially by the existing bounded synthesis
  endpoint. Labels are randomized and remain hidden until the listener
  chooses A/B or explicitly reveals. The revealed record shows each preset's
  solver/evaluation budget and measured generation wall time.
- Both resulting WAVs can then be transferred into the original session
  recordings and optionally processed through the existing real Voxa RVC
  converter, **without regenerating the Scylla waveform**. Users can save
  either raw or RVC WAV as before. If the second generation fails, the first
  successful recording is retained. All audio remains browser-session-local,
  unless explicitly downloaded.
- No Aster conversation speech settings or other service were changed.

## Tests and observation boundaries

- RED-first: new `tests/test_playground.py` initially failed because the
  Pydantic contract rejected `null` delivery axes. After updating the
  typed schema/validation, the test verifies actual tensor **presence flags**.
- RED-first: four `playground/comparison.test.mjs` tests initially failed
  because the helper did not exist. Now they cover shared controlled inputs,
  explicit settings, rejection of misleading same-preset comparisons, and
  solver/evaluation descriptions.
- Full Python test suite: 67 passed, 1 conditional native-ABI skip, 11
  additional subtests. JavaScript comparison tests: 4/4 passed.
- Reusable real browser smoke `node playground/browser_smoke.mjs` (Chrome
  Beta, mobile 390px emulation, loopback service running) generated **two
  real WAVs with an Auto axis**, checked that quality identities stayed hidden
  until a blind vote, revealed results, and transferred both clips to
  RVC/download cards. Ten voices hydrated, no browser exceptions or
  horizontal overflow. Real UI and actual synthesis, not mock audio.
- Verified the private Tailscale HTTPS front door on 8446 with valid TLS
  and HTTP 200. Existing Aster 4318 and Voxa remained untouched. Only the
  Scylla Lab user service was restarted to load the new backend route.

## What is still NOT implemented

This is **not automatic per-clause emotional acting**. The model manifest
sets `controls.delivery.scope=utterance` and
`controls.delivery.timeline_conditioning=false`. An actual dynamic arc
would require explicitly segmenting text by meaning, respecting the
existing passage/chain boundaries, testing audible joins, and evaluating
it against static/Auto delivery. Introducing a slider animation alone
would be misleading.

Likewise, a blind preference on one seed is an informal listening choice,
not a statistically reliable quality ranking. A persistent gallery, batch
repetitions across seeds/voices, paired RVC comparisons, and real phone
background-playback verification are future work. No new model training,
platform publication, voice installation, or remote push was performed.

## Recovery / local checks

`python3 -m pytest -q tests`

`node --test playground/comparison.test.mjs`

`node playground/browser_smoke.mjs` (requires the existing localhost Lab
service and Chrome Beta)

`systemctl --user status scyllasband-lab.service`

`the operator-configured private HTTPS endpoint` (private Tailscale).

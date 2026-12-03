# Branch change summary

## v2 hardening and voice design — 2026-12-03

Unreleased branch work based on upstream v2-20261020-apple runtime
(e064dc4). This is not a new upstream model release or a claim of
compatibility with v3/v4. Ordinary model ABI and defaults remain
compatible; experimental features are explicit.

### Runtime and performance
- Validated optional fused-flow/G2P component contracts; corrected
  Unicode parity against CPython 3.12 / Unicode 15.0 and native plan
  metadata. Avoided redundant duration and G2P predictions.
- Native hash-indexed bounded frontend caches, scoped CPU LiteRT flow
  bindings, reusable solver scratch, cooperative graph cancellation.
- Opt-in Linux CPU packed-weight cache and one-target flow/vocoder
  overlap; selected-graph preparation and profiling; benchmark and
  doctor commands with machine-readable output.
- Linux/Android file-region model loading; opt-in uncompressed APK
  assets tested on ARM64 hardware.

### Speech and integration
- Experimental expanded delivery and solver budgets; optional
  punctuation-duration floors, multi-record and tagged dialogue with
  exact inserted inter-chain silence.
- Native phone/word alignment and VRM vowel intervals, heuristic
  OVR/ARKit/Live2D mouth poses, offline SRT/VTT/Audacity export.
- Explicit Python C ABI facade, bounded streaming/cancellation and
  Android/Apple detailed wrappers. New Apple wrapper remains unqualified.
- Optional authenticated local speech HTTP and WebSocket subset,
  API-only factory, native alignment and cooperative WS cancellation.
- Local Lab includes real delivery/quality controls, matched speech
  and conversion comparison, and phoneme-timed VRM demonstration.
  Legacy Lab is not a hardened public service.

### Experimental Voice Studio
- Qualified 14-voice source and offline speaker-table expansion:
  preserve original IDs, blend actual model conditioning, export up
  to 32 additional voices per bundle.
- Linked and independent identity/prosody/vocoder ratios, recipe
  collections, A/B comparisons, sweeps and static model export.
- Private dynamic preview graph contract with exact static/dynamic
  PCM parity on exercised passages and reusable native sessions.
- Direct local playback, opt-in debounced latest-only preview,
  bounded session recording cache; no stale playback on Stop.

### Verification
- 23/23 native CTest suites after dynamic-conditioning changes.
- 116/117 Python tests passed (one existing skip).
- Real-model Linux CPU, native lookahead, Xvfb Studio, isolated TCP,
  and physical Android checks recorded with precise scope in
  [engineering notes](docs/engineering/README.md).
- Remaining work includes Apple SDK/device qualification, wider backend
  validation, acoustic listening, advanced voice design and other
  proposals in the original architectural assessment. No claim that
  all assessment items are complete.

See [integration guide](docs/integration.md) and
[Voice Studio guide](docs/voice-studio.md).

### Follow-up: multi-parent voice discovery
- Two-to-four-parent convex mixtures, independent conditioning vectors,
  exact endpoint handling, backward-compatible recipe schema 3.
- Separate mixture editor and seeded Dirichlet discovery, direct
  audition/favorite/export workflow using the retained preview runtime.
- Actual static/dynamic PCM parity in English/French, GUI favorite/export
  qualification; 120 Python tests passed, one existing skip.

### Follow-up: acoustic voice exploration
- Local waveform descriptors in audition galleries and clip selection,
  deterministic contrast-first ordering (no discarded candidates).
- Seeded bounded variations around saved or auditioned designs.
- Real-model GUI discovery/variation and export parity; 123 Python
  tests passed, one existing skip.

### Follow-up: explicit preference profiles
- Portable locale-specific like/reject feedback, review and removal,
  opt-in guided recipe selection with a reserved exploration quota.
- Real GUI profile roundtrip, guided audition and static export parity;
  127 Python tests passed, one existing skip.

### Follow-up: expressive audition styles
- Native supported delivery presets plus explicitly separate local
  pitch shifting and spectral EQ; portable style JSON and style-aware
  audition cache. Static export remains conditioning-only.
- Real-model pitch direction, EQ, neutral parity and combined
  static-plus-DSP parity qualified. 130 Python tests passed, one
  existing skip.

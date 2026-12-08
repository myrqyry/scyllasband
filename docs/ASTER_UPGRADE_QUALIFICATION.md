# ScyllasBand upgrade qualification — 2026-12-07

## Checkpoint

- Candidate: fork/dev at 8230e2875109d0f48c0b52bdcb52ace149eb3cc7, isolated worktree `~/loam/scyllasband-v5-qualification`, branch `aster/scyllasband-v5-qualification`.
- Preserve live `~/loam/scyllasband`, `aster/scyllasband-v2-hardening` at a32552b28021a60eeb9ebab10f644b08e5cea0a5. Both worktrees were clean at inspection. No live service or bundle changes.
- Merge base e064dc4dcd2a5de77b0d79f15abb287700bfe1ab; 39 local-only and 40 candidate-only commits. `git merge-tree --write-tree HEAD fork/dev` in live checkout reports 43 conflict notices. Do not resolve using blanket ours/theirs; ABI and graph semantics changed.
- Local-only changes include phoneme timing and punctuation floors, expanded delivery, cancellation, native graph optimizations, dialogue and pose tracks, local HTTP service, voice mixtures and audition studio. Preserve these via reviewed capability ports, not assumptions of identical graph layouts.

## Evidence

- In candidate worktree, `PYTHONDONTWRITEBYTECODE=1 ../scyllasband/.venv/bin/python -m unittest discover -s tests -q`: 250 run, 244 passed, 6 skipped; fake graph contract tests are not actual inference. pytest absent in reused environment; installed LiteRT 2.3.0 is outside candidate pin >=2.2,<2.3.
- Real existing v2 bundle manifest `scyllasband_measured_delivery_v2`: candidate `validate-bundle` rejects it (exit 2); candidate accepts controls v3 through v5.3. Existing runtime must remain available.
- Public publisher git refs exposed no v5 tag/branch. Public main at cb0f338cd85ce3aa86fe00da186cf0b8725407fb has LiteRT and WebGPU manifests declaring controls v4, model_version 3. Candidate downloader defaults to v4-20261106-apple. No matching v5 weights verified.
- Disk: Linux root ~3.5 GiB free; mounted Windows volume ~455 GiB free. Use Windows storage for candidate models and generated audio, not live model directory.

## Continuation

1. Obtain public or explicitly authorized v5.3 weights; verify manifest, provenance and license. Meanwhile v4 can be qualified separately as an intermediate baseline. Do not claim v5 synthesis from fake graphs.
2. Run isolated real inference with the candidate's pinned dependency versions, comparing fixed-seed speech, timing, continuity, nonfinite/silence checks, warm latency, and singing where supported. Keep existing RVC and voice settings untouched; listening acceptance before switching.
3. Port custom capabilities onto candidate in focused commits, starting with compatibility and sample-indexed timing for Aster/Meristem; preserve public ABI and test Python/native behavior. Do not assume voice mixture tensor layouts carry across versions.
4. Switch live services only after explicit candidate qualification and rollback plan; no push or install from this checkpoint.

## Real v4 qualification — 2026-12-07

- Installed publisher LiteRT v4-20261106-apple in `/media/myrqyry/Windows/scyllasband-qualification/v4-20261106/models/litert` (validated 14 voices, singing true, graph controls_v4). The Windows/AI-Models alias actually resolves to Seagate, so moved only the new candidate artifacts to the actual NTFS volume. Separate candidate `.venv` uses LiteRT 2.2.0. `uv` cache on the aliased volume failed due to symlink restrictions; no-cache install succeeded. Live environment untouched.
- `python -m pytest tests -q -p no:cacheprovider`: 244 passed, 6 native skipped. Repository root collection includes standalone Wyoming integration scripts and is not the documented test command. Built native ABI 3.4.0 with candidate wheel's LiteRT library; native Python binding suite with real model: 18 passed. CTest first 20 native tests passed; full real parity test status recorded separately below if available.
- Audio artifacts under `/media/myrqyry/Windows/scyllasband-qualification/v4-20261106/audio`. Voice scylla, seed 5, speech speed 0.85, identical three-sentence neutral passage. v2 Python speech 10.112 s (3.76 s wall), v4 Python speech 9.024 s (2.64 s wall), v4 native speech 9.024 s (0.87 s wall). All non-silent 24 kHz mono. Native and Python v4 singing from examples/make_it_sing/melodies/readme.json both 4.287 s; Python 6.59 s wall, native 9.33 s wall. Wall times include cold start and variable concurrent load; not controlled performance benchmarks. All five WAVs checked for duration, channel/sample rate, peak and RMS; no listening or RVC equivalence claim.
- Native build retained in `.build-v4` (locally excluded, 15 MB). No live integration, model switch, service restart or push. Next: reviewed ports and A/B listening, with v2 fallback.

## Native parity and first custom capability port

- Initial full native/Python v4 parity test failed only on one NFC block; all speech/singing parity checks passed in that run. Reproduced U+1E4EC..U+1E4EF ordering against Python 3.12 Unicode 15.0; regenerated native tables, pinned table generation, and added the regression fixture. The 20 native non-parity tests pass and the complete frontend parity comparison reports 452 cases, zero normalization/lowercase/NFC mismatches. Full end-to-end parity has not been rerun after this fix.
- Ported the v2 sample-indexed alignment/export capability to the reorganized native speech stream, including VRM-1 vowel timing, G2P word positions, exact inter-chain pauses and SRT/VTT/Audacity exporters. Additive metadata is automatic (no ABI change); joined decoders explicitly decline phone alignment. Python inference and singing alignment, advanced pose profiles, custom voice mixtures and RVC integration remain pending. Same fixed-seed v4 native speech before/after the change produced byte-identical WAV; generated `native-aligned-speech.srt` with all three sentences. Real native tests verify two voices with a 37 ms / 888-sample pause and streaming sample totals.

## Advanced avatar tracks

- Restored the OVR/ARKit/Live2D mappings from v2 commit 5bc488c as an opt-in runtime setting, exposed by a feature-detected C symbol, Python native binding, and speech CLI flag. Default remains off; request layouts unchanged. Selection is runtime-scoped and captured at speech-request start, not per-caller isolation.
- Real v4 speech regression exercises all eight masks, unchanged PCM, selected keys only, channel widths and ranges, neutral 37 ms pauses, phoneme categories, coalesced intervals, and streaming versus collected metadata. The CLI generated `native-pose-speech.json` and a 216576-sample WAV byte-identical to the previous aligned WAV. Python suite 258 passed; native non-parity suite 20 passed. Full long parity rerun, joined-decoder alignment, singing and Python-engine pose tracks remain unqualified. No deployment or push.

## Expressive audition migration

- Restored portable expressive presets on the measured-control contract using schema 2: native intensity, pace and pitch (omitted values preserve voice defaults), plus optional offline length-preserving weight/resonance/air EQ. Legacy v2 schema 1 is explicitly rejected; no invented energy/tension/valence/assertiveness equivalence. Portable controls bounded ±2 and checked against the actual bundle; underlying runtime rejects unsupported speech-style controls. Conflicting explicit overrides fail. No offline pitch shifting in this port: native pitch is used instead. No live or streaming effects, GUI, or custom speaker blending changes.
- CLI speak --expression / --expression-file and Python render_expression expose the recipes. Real native v4 Scylla seed 5 speed .85 audition outputs and metadata saved to Windows/scyllasband-qualification/v4-20261106/audio/expressions. All seven generated valid PCM; Neutral exactly matched the prior aligned WAV. Durations in seconds: Neutral 9.024, Soft 9.707, Assertive 8.427, Warm 9.088, Bright 8.832, Lower/Higher pitch both 9.024. Offline EQ preserves sample count; synthetic spectral regression confirms air EQ direction. No subjective listening claim.
- 263 Python tests passed with the native library and real bundle, including new neutral PCM, expressive PCM, conflict, validation and file roundtrip tests. Long parity rerun and v5 weights remain outstanding. Next custom migration: independent voice-design conditioning analysis and port; do not blindly reuse v2 row injection on new graphs.

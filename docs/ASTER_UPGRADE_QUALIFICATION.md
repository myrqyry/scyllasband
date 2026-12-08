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

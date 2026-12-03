# Local Voice Studio — 2026-12-02

Continuation of 95d900c, following the actual speaker-table expansion.
Goal: make new speaker identities editable and auditionable without
requiring users to manipulate FlatBuffers or hand-write CLI recipes.

## Workflow

The standalone `scyllasband.voice_studio` module provides a Tk desktop
UI and headless audition/export commands. No HTTP listener, cloud,
package installation or model download. Native CPU LiteRT path is
explicit; a missing native library or unqualified 14-voice source
fails rather than falling back. Existing Lab, default models, live
assistant and TTS settings are not modified.

Select two trained parent voices, choose a ratio, pick their common
language, edit a 1–500 character audition passage and seed/steps/speed.
Compare A / candidate / B or generate a 5-point sweep (0/25/50/75/100%
of B). All clips share one derived temporary bundle and one runtime,
with identical input and explicit seed, Heun steps and speed. Parent
voices are included and endpoint aliases are intentional for the
sweep. The gallery contains real 24 kHz mono PCM16 WAVs and a local
HTML page, no scripts/network/autoplay. Output also contains recipe
and preview settings. Generate on demand; changing the slider alone
does not invoke inference. Audition/model build runs in one worker,
Tk stays responsive, controls disable during an active operation.
Close waits by refusing closure until operation completes; no hard
interrupt or cancel feature yet. Audition is browser playback, not
in-process audio; listen by clicking Open latest audition. The session
cleans temporary previews on exit. Save latest audition copies the
gallery into a new directory to retain it.

Add named designs to a collection (1–32 for export). Original
speaker IDs reserved, no duplicate custom IDs; only qualified
trained parent IDs accepted. Save a small schema-1 JSON recipe to
a new filename, load later, edit or remove entries, export a
separate full model. Existing recipe files are not overwritten;
the save uses an exclusive hardlink of a completed temporary file
on the same filesystem. Unsupported filesystems may reject the save.
Export uses the existing pinned graph builder, retains original
speaker IDs, and requires a new destination. Audition publishes
a completed directory only after all clips are rendered; temporary
model and runtime removed after completion. Saving a gallery copy
requires a new directory but can leave a partial copy if disk I/O fails.
No permanent model per slider point; a full temporary derived model
(~228 MiB for the audited release) is still necessary per comparison
or sweep. Multiple preview audio folders retained in the session until
exit, not multiple compiled models. This is offline, explicit design,
not a real-time embedding input, novel training or acoustic evaluation.

## Launch

General command, from repository root with existing Tk and LiteRT
dependencies and the pinned v2-20261020 source available:

    python -m scyllasband.voice_studio --bundle PATH_TO_14_VOICE_LITERT \
      --library PATH_TO_QUALIFIED_NATIVE_LIBRARY gui

Headless example with the same global bundle/library flags:

    python -m scyllasband.voice_studio --bundle PATH --library LIB \
      audition --recipe designs.json --output new-audition \
      --language en_us --text "Hello world."

Use export --recipe designs.json --output NEW_BUNDLE in place of
audition to build a full model. Explicit native library path remains
required by this command-line interface.

On qualification host, the existing ignored model artifact folder
scyllasband/models/voice-design-v2 contains a local executable
launch-studio.sh and native/libscyllasband_native.so copied from the
verified build. The launcher uses the existing repo .venv and the
separate 14-voice source, not the 17-voice derived bundle.
Native library's linked LiteRT dependency remains in that venv.
No global desktop entry or global package/library install.

## Evidence

Red: missing voice_studio module. Five unit cases cover recipe
roundtrip, exclusive save, duplicate/invalid IDs/weights, sweep
endpoints, common locales and invalid preview input, malformed recipe
paths. Full Python unittest discovery: 111 cases, 110 passed and one
existing skip. No native code changed since b42c1f8, so no redundant
full native CTest run this pass.

Real GUI qualification under Xvfb, using actual pinned 14-voice
LiteRT bundle, CPU, two threads, native facade. Programmatically
exercised the Tk controller: select a new 35% Gwen/65% Scylla design,
add to collection, generate A/B/candidate, observe disabled action
buttons while worker runs, verify three nonempty WAVs and saved recipe,
ensure temporary model stage is removed, export 15-voice bundle,
then synthesize exported custom speaker independently and compare exact
PCM16 against audition. Five-point sweep produces seven WAVs
(two parents plus five points). Passed before and after UI polish and
using the retained repo-local library. Native doctor passed on copied
library. No audible quality judgment or actual sound-device playback
test. Test file tests/qualify_voice_studio.py. No mobile/Windows/macOS
GUI qualification; current implementation tested only Linux.

Continuation: independent identity, prosody and vocoder ratios and
single-axis sweeps are implemented and qualified in
`2026-12-02-independent-conditioning.md`.

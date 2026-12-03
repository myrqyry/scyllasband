# Interactive preview, local playback and clip reuse — 2026-12-03

Continuation of ee752d5. No native library or graph changes in this pass.
Voice Studio now offers direct Play current blend, Stop, and a selector
for playing clips from the latest comparison/sweep. Offline browser
gallery, save recipe, and static export remain available. Uses an
installed local WAV player (paplay, pw-play, aplay in that order);
no dependencies installed, no global audio settings altered.
Player process belongs to the Studio; replacing/stopping playback
terminates only that child. Playback errors are reported, no silent
network fallback. Only Linux/PulseAudio path tested.

## Interactive policy

Preview after slider changes is off by default. Enabling it causes
a single candidate audition after 300ms of inactivity. One worker,
one in-flight render, at most one replaceable pending request.
Newer input invalidates previous playback/results; a stale completed
render cannot play. A subsequent slider change replaces the pending
job rather than queueing multiple requests. Stop cancels scheduled/
pending work and invalidates the active result, but does not interrupt
an already running native render. Changes to text, parent, locale,
seed, steps, speed, name or mode invalidate quick playback without
automatically generating new speech. Explicit compare/export invalidates
pending quick work before starting. The worker continues to own the
private preview runtime; compiled models retained until close.
No real-time continuous synthesis, no crossfade, no external audio
device configuration.

## Recording reuse

A single worker-owned LRU ClipCache stores immutable PCM16 WAV bytes,
bounded to 48 entries and 16 MiB total. No persistent file cache.
Keys include the complete immutable PreviewSpec (text, locale, seed,
steps, speed) and effective speaker conditioning ratios. Original
parent endpoints are keyed by actual speaker identity, independent
of the pair/recipe name. Nonendpoint keys include both parents and
the three effective ratios. Same exact recipe under another name
may reuse its bytes; changing any synthesis setting causes a miss.
Oversized clips are not retained. Cache lives only as long as its
associated preview runtime/session. Existing saved galleries remain
separate from the cache. A cache hit writes identical WAV bytes into
the new gallery; a miss synthesizes using existing dynamic graph
inputs. Headless static audition path unchanged.

## Qualification

Red: missing cache/scheduler module. Green: four new deterministic
unit tests covering byte/entry bounds, immutable stored values,
LRU eviction, effective parent/conditioning keys, replacement of
pending requests and invalidation of active/pending results.

Real native LiteRT GUI test under Xvfb using the pinned fourteen-voice
bundle and retained preview library. Repeat same A/B comparison:
identical three WAVs, no graph calls. Change just vocoder ratio:
graph invocation counts exactly equal one independently synthesized
candidate; cached parents unchanged. Alternate Poppy/Scylla endpoint
matches earlier Scylla/Gwen endpoint exactly. Rapid successive quick
requests produce only the newest audio at the playback boundary,
identical to independently rendered final settings. Actual debounce
path produces only final candidate. Stop during in-flight render
prevents stale playback. GUI collection/export parity and independent
five-point sweep still pass. For playback selection/scheduling, test
records real generated WAV bytes instead of audibly playing speech.
Separate system-player test plays a short silent 24kHz mono WAV to
the actual existing PulseAudio/PipeWire server, exits zero, and
verifies Stop reaps its own child. No subjective audio-device/listening
quality assertion. Full Python suite 117 cases, 116 passed, one
pre-existing skip. Native code untouched; prior 23/23 regression
checkpoint remains applicable. No production models/settings touched,
no downloads or upstream push.

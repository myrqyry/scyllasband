# Explicit voice preferences and guided discovery — 2026-12-03

Continuation of acbafc3. No native, graph, playback or synthesis
configuration changes.

Voice preferences opens a local feedback editor for the selected custom
audition candidate. Like, Reject and Clear rating are explicit. Merely
playing, selecting, or adding a design to a collection is not a vote.
Review/remove individual entries, save a new JSON profile, open a
saved profile, or start empty. Unsaved feedback prompts on replacement
or closing Studio. No implicit tracking, auto-save, cloud service,
audio or audition text in the profile. Saves require a new destination;
old profiles remain unchanged. A profile is bound to the qualified
source manifest and limited to 256 entries / 1 MiB on load.

A rating is keyed by audition locale and the three conditioning weight
vectors, embedded in the fixed 14-parent roster (42 coordinates,
rounded to 12 decimal places for feedback matching). Recipe names,
parent ordering and inactive parents do not affect that key; this is
feedback equivalence, not a guarantee of bit-identical audio for all
aliases. Re-rating replaces the prior value; clear removes it.
The exact original recipe is retained in feedback records.

Discovery retains the original seed/count/parent count/Dirichlet
concentration controls. Opt in to Use profile likes / rejects. With no
compatible same-locale feedback the original discovery path is unchanged.
Otherwise generate a bounded recipe-only pool of count + 96 candidates,
remove duplicate keys and already-rated designs, and reserve at least
one (floor(count/3), minimum one) unbiased sample. Rank the rest using
signed radial similarity to rated vectors. With delta the difference
between two 42-dimensional vectors, k = exp(-dot(delta,delta)/0.75).
Score = sum(value*k)/(1+sum(k)). Positive and negative feedback push
selection in opposite directions. Neutral prior prevents a single
rating from implying certainty; no hard parent ban. The actual search
only uses compatible same-locale feedback. When count is one it remains
exploratory. This is a simple recipe-space heuristic, not acoustic
distance, perceptual quality, a trained model, or a probability.
The selected recipes are reproducible for the same seed/profile/settings
in the qualified environment. After synthesis, the existing acoustic
contrast ordering organizes the selected recordings without discarding
any. Static export, cache keys and speech generation are unchanged.

## Qualification

Four unit tests (red: missing module) cover explicit replacement,
clear, exclusive save/load, invalid feedback and locale isolation,
name/order-independent keys, independent axis distinction, guided
selection and deterministic seeds. Full Python discovery: 128 cases,
127 passed, one existing skip.

Actual Tk/Xvfb and native CPU LiteRT workflow: synthesize two designs,
apply test-only like/reject, save/reload, remove and restore feedback,
select guided discovery with seed 23 and 4 two-parent candidates,
synthesize all chosen designs, save one to collection and export.
Independent static synthesis matches audition PCM16 exactly. Repeating
the original rated audition produces identical WAV bytes. For the
synthetic test feedback, mean internal recipe score of neutral proposals
was 0.012317, guided proposals 0.298102. These are heuristic scores
under the test labels, not measured user preference improvements.
No real user ratings fabricated or stored. No listening quality claim,
native rebuild, live assistant change or upstream push.

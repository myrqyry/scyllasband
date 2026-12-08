# Scylla's Band community technical notes — 2026-12-07

Local research notes from Mat's authorized Discord browser session. These
are paraphrases and engineering implications, not a complete server export.
Keep local; do not publish community conversation without appropriate permission.
Channel links identify the source, with dates because message IDs were not
available in the browser read. Developer statements about experimental weights
are not proof of release availability.

## Sources and distinctions

- [#dev](https://discord.com/channels/1530346167194488842/1530347642385858611),
  visible July 25–August 25: developer explains multilingual G2P training,
  contextual heteronyms, distinct duration/autoencoder/latent/vector/vocoder
  training stages, vocoder speaker details, and early v2 emotional/duration
  leakage. Whisper success varied by voice during training. These are historical
  observations, not a capability matrix for newer releases.
- [#general](https://discord.com/channels/1530346167194488842/1530346168201252915),
  November 17: distillation reduces solver steps (roughly 25–32 to four),
  rather than primarily parameter count. Developer prioritized Apple and mobile
  performance; Android NPU distribution is difficult across devices.
- November 18: autoencoder/pitch discontinuities around punctuation, and
  nonverbal events were historically labeled poorly; explicit tagging is under
  development. Do not equate intensity with discrete emotions.
- November 28–December 1: custom NHV-based vocoder developed from
  https://github.com/wavtechyukky/NHVSing training code using their own combined
  speech/singing corpus, trained separately. Export graph includes codec
  conversion from latents to mel features; pitch and noise are also involved.
  This is a report from the developer, not a graph audit. Do not assume the
  same speaker-table layout as Vocos/BigVGAN. Investigate only with actual
  compatible weights. Rap was promising; rock/country/metal/punk failed an
  earlier checkpoint, with further styles under investigation.
- November 29: developer reported v5 RC excessive sentence gaps around
  "Wait. Hello?" (~650 ms) and very short duration for "Haha, hello!"
  (~150 ms total), plus singing/phoneme alignment problems especially Scylla
  and Max. Reported singing throughput 72x -> 186x, CoreML time to first
  singing audio 800 -> 200 ms; speech throughput 172x -> 152x, CoreML
  speech 30 -> 37 ms, LiteRT CPU speech 104 -> 134 ms. Hardware/test settings
  not established for all numbers. No local performance claims from these.
- December 2–3: 67M-parameter flow model; expression-related pitch breaks in
  Scylla/Poppy, residual speech vocoder artifacts, voice-specific singing
  ranges, another vocoder training run planned. Future emotion tags depend
  on corrected labeling. CUDA/Vulkan safetensors were announced, not verified.

## Reconcile with checked-out source

The existing v5-family contract code already defines explicit identity inputs,
nonverbal marks, pace scaling, pitch follow/level, and style capability handling.
Do not duplicate these as custom features before model qualification. Public
Hugging Face refs checked December 7 still show main at
cb0f338cd85ce3aa86fe00da186cf0b8725407fb and v4-web at
7c7fcc18935ac37a95010c02ffe3f034f83e93ce, no visible v5 tags. The currently
qualified weights remain v4-20261106. No claim that v5 weights are unavailable
through every possible distribution channel.

## Local reproducible baseline

Added tests/qualify_conversation.py, actual native LiteRT CPU inference, seed 5,
four steps, speed 0.85, each voice's default English locale. All 30 renders
(six voices x five prompts) produced finite non-silent audio and ordered word
alignment matching actual sample counts. No subjective quality threshold.
Measured model-predicted word gaps, not forced acoustic alignment:

| Voice | Wait. Hello? gap ms | Haha, hello! gap ms | Haha, hello! total ms |
|---|---:|---:|---:|
| Scylla | 362.7 | 128.0 | 1472.0 |
| Max | 256.0 | 170.7 | 1536.0 |
| Poppy | 341.3 | 128.0 | 1472.0 |
| Ink (en_gb) | 448.0 | 170.7 | 1792.0 |
| Priya | 320.0 | 42.7 | 1557.3 |
| Felix | 362.7 | 85.3 | 1450.7 |

The v5 report of 150 ms for the entire utterance was not reproduced on this v4
baseline. v4 "Haha" is ordinary speech, not a v5 nonverbal capability test.
No acoustic listening or quality claims. This harness cannot currently measure
joined decoders without the sample-indexed alignment feature. A newer model
requiring those decoders needs an appropriate timing measurement path.

Auditions and full JSON report:
/media/myrqyry/Windows/scyllasband-qualification/v4-20261106/audio/discord-timing/

## Practical next decisions

1. Preserve the existing live v2/RVC voice; no silent switch.
2. Restore opt-in phoneme-timed punctuation control (the live v2 branch has
   a user-selected floor); qualify short sentences against the baseline.
3. Evaluate voice-specific expression limits through matched listening,
   pitch continuity and timing; do not choose arbitrary clamp values.
4. Requalify actual v5 identity and decoder graphs, singing and nonverbals
   when authorized weights become available. Defer BigVGAN-specific custom
   singing work unless needed for the current v4 branch.
5. Compare actual desktop CUDA/Vulkan/ONNX capabilities and latency using
   a separate local model bundle, not CPU versus vendor benchmark claims.
6. Treat NHVSing as a separate research lead for LLL.Sound; no integration
   assumed until license, model I/O and real inference are audited.

Coverage: visible #dev and #general portions only; #requests and
#serious-questions not yet read. No raw server archive or attachment download.

## Further source: #serious-questions (November 7 and 16)

[Channel](https://discord.com/channels/1530346167194488842/1530347745569935511).
The developer reported roughly 2,000 hours of training audio and 60 hours of
singing, with auxiliary pitch and audio annotation models, mixed real/acted/
synthetic speech, and some manual labeling/blind testing of pitch and duration.
G2P training targets language-rule coverage and vocabulary in both individual
words and contextual phrases. Text normalization handles numbers, units, dates,
punctuation and acronyms separately. LibriTTS-R (transformed voices/pitch/pace)
and Project Gutenberg text were named as planned public-data additions for v5.
The developer stated an intention to avoid restricted training-data licenses;
specific licenses still need independent verification before reuse.

The November 16 developer message specifically said the voice-cloning encoder
would probably not ship with v5, while mentioning possible embedding editing.
Consequently, qualify explicit identity-vector manipulation separately from
reference-audio cloning, which requires an appropriate encoder. No access to
the auxiliary training models or training scripts was established. This
channel's visible history has been inspected; #requests remains unread.

# Engineering evidence

Chronological qualification notes, design decisions, and measured limitations. Historical test counts and local checkpoint IDs identify the original experiments; they are not release tags or universal performance guarantees. For current instructions use the [integration guide](../integration.md) and [Voice Studio guide](../voice-studio.md).

## Runtime correctness and performance

- [Scylla's Band v2 runtime audit — October 23, 2026](2026-10-23-runtime-audit.md)
- [v2 hardening pass — 2026-12-02](2026-12-02-v2-hardening-pass.md)
- [Native scoped flow input binding — 2026-12-02](2026-12-02-native-scoped-flow.md)
- [Bounded native flow/vocoder pipeline — 2026-12-02](2026-12-02-native-flow-vocoder-pipeline.md)
- [Persistent native LiteRT CPU packed weights — 2026-12-02](2026-12-02-native-persistent-weights.md)
- [Local diagnostics and graph profiling — 2026-12-02](2026-12-02-benchmark-profiling.md)
- [Varied-text profiling, native hash caches and explicit graph preparation](2026-12-02-varied-text-warmup.md)

## Speech timing and mobile

- [Experimental expanded delivery and solver budgets — 2026-10-23](2026-10-23-expressive-experimental.md)
- [Exact Scylla duration frames → VRM vowel viseme timing](2026-10-23-phoneme-timed-vrm-showcase.md)
- [Native phoneme-timed punctuation pauses — 2026-12-02](2026-12-02-native-punctuation-timing.md)
- [Native dialogue, group-speak and inter-chain timing — 2026-12-02](2026-12-02-native-dialogue.md)
- [Native sample-indexed alignment — 2026-12-02](2026-12-02-native-alignment.md)
- [Additional native animation profiles — 2026-12-02](2026-12-02-native-viseme-profiles.md)
- [Native model regions and Android APK loading — 2026-12-02](2026-12-02-native-model-regions.md)
- [Mobile wrapper dialogue, timing and alignment — 2026-12-02](2026-12-02-mobile-dialogue-alignment.md)

## Application integration

- [Scylla Lab — private phone audition workbench (2026-10-23)](2026-10-23-remote-scylla-lab.md)
- [Scylla Lab: fair blind A/B comparisons and per-axis Auto](2026-10-23-blind-comparison-and-auto.md)
- [Local speech HTTP and WebSocket API — 2026-12-02](2026-12-02-local-speech-api.md)
- [Python native C ABI backend — 2026-12-02](2026-12-02-python-native-backend.md)

## Voice Studio

- [Experimental speaker expansion — 2026-12-02](2026-12-02-voice-design.md)
- [Local Voice Studio — 2026-12-02](2026-12-02-voice-studio.md)
- [Independent speaker conditioning — 2026-12-02](2026-12-02-independent-conditioning.md)
- [Reusable native voice preview — 2026-12-02](2026-12-02-dynamic-conditioning.md)
- [Interactive preview, local playback and clip reuse — 2026-12-03](2026-12-03-studio-interactive-preview.md)

- [Multi-parent voice design and seeded discovery](2026-12-03-multi-parent-discovery.md)

- [Acoustic voice exploration](2026-12-03-voice-explorer.md)

- [Explicit preferences and guided discovery](2026-12-03-voice-preferences.md)

- [Expressive audition styles](2026-12-03-expressive-styles.md)

## Raw measurements

- [CPU LiteRT benchmark](benchmarks/2026-12-02-cpu-litert.json)
- [Varied corpus and residency](benchmarks/2026-12-02-varied-cpu-litert.json)

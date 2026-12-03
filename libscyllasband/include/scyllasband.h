/*
 * Scylla's Band native runtime: text-to-speech for scyllasband_measured_delivery_v2 bundles.
 *
 * One graph backend is linked into each build: ONNX Runtime (bundle flavor "onnx"), LiteRT ("litert"), or on Apple
 * platforms Core ML and Core AI ("coreml", iOS 18 / macOS 15; "coreai", iOS 27 / macOS 27). scyllasband_backend() names it.
 *
 * Strings are UTF-8. Audio is mono float PCM in [-1, 1] at the bundle sample rate. A runtime serializes its
 * requests; create one runtime per bundle and reuse it. Functions that return a status record a thread-local
 * message for scyllasband_last_error() on failure.
 */
#ifndef SCYLLASBAND_H
#define SCYLLASBAND_H

#include <stdint.h>

#if defined(_WIN32)
#if defined(SCYLLASBAND_BUILDING)
#define SCYLLASBAND_API __declspec(dllexport)
#else
#define SCYLLASBAND_API __declspec(dllimport)
#endif
#else
#define SCYLLASBAND_API __attribute__((visibility("default")))
#endif

#ifdef __cplusplus
extern "C" {
#endif

#define SCYLLASBAND_ABI_VERSION "2.0.0"

typedef struct ScyllasBandRuntime ScyllasBandRuntime;

typedef enum {
    SCYLLASBAND_OK = 0,
    SCYLLASBAND_ERROR_INVALID_ARGUMENT = 1,
    SCYLLASBAND_ERROR_RUNTIME = 2,
    SCYLLASBAND_ERROR_CANCELLED = 3
} ScyllasBandStatus;

typedef enum {
    SCYLLASBAND_ACCELERATOR_CPU = 0,
    SCYLLASBAND_ACCELERATOR_GPU = 1,  /* LiteRT GPU, with CPU for unsupported ops */
    SCYLLASBAND_ACCELERATOR_AUTO = 2,  /* LiteRT: GPU when the graphs compile for it, else CPU. Core ML / Core AI: the bundle's
                                          recommended compute unit per graph */
    SCYLLASBAND_ACCELERATOR_NEURAL_ENGINE = 3  /* Core ML / Core AI: the graphs the bundle lists as accurate on the Neural
                                                  Engine run there, the rest on the CPU (usable from background apps) */
} ScyllasBandAccelerator;

typedef enum {
    SCYLLASBAND_SAMPLER_DEFAULT = 0,  /* the bundle default (Euler for the released bundles) */
    SCYLLASBAND_SAMPLER_HEUN = 1,
    SCYLLASBAND_SAMPLER_EULER = 2,
    SCYLLASBAND_SAMPLER_MIDPOINT = 3,
    SCYLLASBAND_SAMPLER_RK4 = 4
} ScyllasBandSampler;

typedef enum {
    SCYLLASBAND_QUALITY_STANDARD = 0,
    SCYLLASBAND_QUALITY_DRAFT = 1,
    SCYLLASBAND_QUALITY_HIGH = 2,
    SCYLLASBAND_QUALITY_ULTRA = 3
} ScyllasBandQuality;

typedef struct {
    const char* bundle_dir;               /* directory holding manifest.json */
    int32_t threads;                      /* CPU threads per graph; 0: up to 4 (LiteRT), ONNX Runtime's default (ONNX) */
    ScyllasBandAccelerator accelerator;   /* LiteRT and Apple builds; ONNX Runtime builds run on CPU */
} ScyllasBandRuntimeOptions;

/* An immutable, uncompressed graph artifact in a regular file (e.g. APK asset).
   artifact_path is the exact relative path in manifest.json. The runtime
   duplicates fd during creation; the caller may close it immediately afterward.
   The region must remain immutable throughout the runtime's lifetime. */
typedef struct {
    const char* artifact_path;
    int32_t fd;
    uint64_t offset;
    uint64_t size;
} ScyllasBandModelRegion;

typedef struct {
    const char* text;
    const char* voice_id;
    const char* language;     /* NULL or "": the voice's default language ("en" also selects it) */
    /* NULL, "" or "neutral": neutral delivery. "auto": unconditioned. Otherwise axis=value pairs, e.g.
       "energy=2.2,tension=2,valence=2,assertiveness=2": axes on 0-4 (2 = neutral) or "auto", clamped into the supported
       ranges (energy 1.4-2.3, tension 1.0-2.4, valence 1.4-2.2, assertiveness 1.8-2.4); omitted axes stay neutral. */
    const char* delivery;
    float speed;              /* duration scale; 1.0 = the model's own pace; must be positive */
    int32_t steps;            /* flow steps; 0 = bundle default (4 Euler steps) */
    ScyllasBandSampler sampler;
    uint64_t seed;            /* sentence i of the plan draws its noise from seed + i */
    int32_t has_seed;         /* 0: fresh random noise */
    float temperature;        /* noise scale; 1.0 = default */
    int32_t normalize_text;   /* nonzero: expand numbers, dates, symbols and abbreviations before G2P */
} ScyllasBandRequest;

/* Optional per-request extension. Initialize with scyllasband_timing_init.
   Zero preserves training-calibrated timing; reserved must be zero.
   The size tag allows append-only extension without altering ScyllasBandRequest. */
typedef struct {
    uint32_t struct_size;
    uint32_t reserved;
    double punctuation_pause_ms;  /* finite 0..500, relative to a 260 ms statement floor at speed 1 */
} ScyllasBandTiming;

/* Optional append-only timing extension. Use timing_v2_init, then pass
   &timing.base to the existing timed/record/group synthesis entry points.
   Alignment 1 adds sample-exact model phone/word intervals and VRM vowel
   events to AUDIO metadata. 0 preserves legacy metadata. reserved2 = 0.
   No audio or event layout changes. */
typedef struct {
    ScyllasBandTiming base;
    uint32_t alignment;
    uint32_t reserved2;
} ScyllasBandTimingV2;

/* Extra animation tracks, independently selected. Existing VRM output stays
   available when alignment is enabled. These are heuristic phoneme-driven
   poses, not the Meta/Apple/Live2D SDKs or measured facial motion. */
typedef enum {
    SCYLLASBAND_VISEME_OVR = 1,
    SCYLLASBAND_VISEME_ARKIT = 2,
    SCYLLASBAND_VISEME_LIVE2D = 4
} ScyllasBandVisemeProfile;

typedef struct {
    ScyllasBandTimingV2 base;
    uint32_t profiles;   /* bitmask of ScyllasBandVisemeProfile, requires base.alignment = 1 */
    uint32_t reserved3;  /* must be zero */
} ScyllasBandTimingV3;

/* A text record with its own speaker, locale and delivery. Strings borrowed
   for the duration of the call. Voice is required; language/delivery optional. */
typedef struct {
    const char* text;
    const char* voice_id;
    const char* language;
    const char* delivery;
} ScyllasBandRecord;

SCYLLASBAND_API void scyllasband_timing_init(ScyllasBandTiming* timing);
SCYLLASBAND_API void scyllasband_timing_v2_init(ScyllasBandTimingV2* timing);
SCYLLASBAND_API void scyllasband_timing_v3_init(ScyllasBandTimingV3* timing);

typedef struct {
    float* samples;
    int64_t sample_count;
    int32_t sample_rate;
    char* metadata_json;
} ScyllasBandAudio;

typedef enum {
    SCYLLASBAND_EVENT_PLAN = 1,           /* metadata_json: the sentence plan */
    SCYLLASBAND_EVENT_CHUNK_STARTED = 2,  /* metadata_json: the target about to be spoken (whole plan sentences or part of one) */
    SCYLLASBAND_EVENT_AUDIO = 3,          /* samples of one target; they join the previous audio directly */
    SCYLLASBAND_EVENT_DONE = 4            /* metadata_json: timing summary */
} ScyllasBandEventType;

typedef struct {
    ScyllasBandEventType type;
    int32_t chunk_index;   /* plan index of the target's last sentence; -1 for plan and done events */
    int32_t chunk_count;   /* sentences in the plan */
    const char* chunk_id;  /* NULL for plan and done events */
    const char* metadata_json;
    const float* samples;  /* audio events only; valid during the callback */
    int64_t sample_count;
    int32_t sample_rate;
} ScyllasBandEvent;

/* Return 0 to continue, nonzero to stop (the call then returns SCYLLASBAND_ERROR_CANCELLED). */
typedef int32_t (*ScyllasBandEventCallback)(const ScyllasBandEvent* event, void* user_data);

SCYLLASBAND_API const char* scyllasband_version(void);
SCYLLASBAND_API const char* scyllasband_backend(void); /* "onnx", "litert" or "apple" (Core ML and Core AI bundles) */
SCYLLASBAND_API const char* scyllasband_last_error(void);

/* Fills the defaults: speed 1, steps 0, default sampler, no seed, temperature 1, normalize_text 1. */
SCYLLASBAND_API void scyllasband_request_init(ScyllasBandRequest* request);
/* Set steps/sampler/temperature on an existing request; callers may override individual
   fields afterward. No C ABI struct layout change is required. Returns INVALID_ARGUMENT
   for unsupported tiers or a null request. */
SCYLLASBAND_API ScyllasBandStatus scyllasband_request_set_quality(ScyllasBandRequest* request, ScyllasBandQuality quality);

SCYLLASBAND_API ScyllasBandStatus scyllasband_runtime_create(const ScyllasBandRuntimeOptions* options, ScyllasBandRuntime** out_runtime);
/* Linux/Android LiteRT: load registered model regions without extracting graph
   files. Manifest and frontend assets still live in options->bundle_dir.
   Unregistered artifacts use the regular file path. No existing ABI changes. */
SCYLLASBAND_API ScyllasBandStatus scyllasband_runtime_create_with_model_regions(
    const ScyllasBandRuntimeOptions* options, const ScyllasBandModelRegion* regions,
    uint32_t region_count, ScyllasBandRuntime** out_runtime);
/* Opt-in local persistent packed weights, qualified on Linux x86-64 LiteRT CPU.
   NULL selects ordinary loading. cache_dir must be private, owned by the caller,
   or a new directory with an existing parent. Do not copy caches between machines.
   Other backends/accelerators reject non-NULL cache_dir. Not combined with regions. */
SCYLLASBAND_API ScyllasBandStatus scyllasband_runtime_create_with_cache(
    const ScyllasBandRuntimeOptions* options, const char* cache_dir, ScyllasBandRuntime** out_runtime);
SCYLLASBAND_API void scyllasband_runtime_destroy(ScyllasBandRuntime* runtime);
/* Opt-in one-target flow lookahead on qualified Linux x86-64 LiteRT CPU builds.
   Defaults off. Returns INVALID_ARGUMENT if enabling on an unsupported backend.
   Set between requests, never inside a stream callback. No struct layout change. */
SCYLLASBAND_API ScyllasBandStatus scyllasband_runtime_set_pipeline(ScyllasBandRuntime* runtime, int32_t enabled);

/* {"backend", "accelerator", "sample_rate", "release_id", "default_voice", "voices": [{"id", "languages", "default_language"}]}.
   Owned by the runtime. */
SCYLLASBAND_API const char* scyllasband_voices_json(ScyllasBandRuntime* runtime);

/* Optional graph timing, off by default. Setting enabled resets counters,
   without unloading graphs. Snapshot counts successful opens/runs and
   cumulative wall milliseconds inside backend open/run (includes copies).
   Overlapping calls may sum to more than elapsed wall time. Only call
   between requests, never from callbacks. Free JSON with string_free. */
SCYLLASBAND_API ScyllasBandStatus scyllasband_runtime_set_profiling(ScyllasBandRuntime* runtime, int32_t enabled);
SCYLLASBAND_API ScyllasBandStatus scyllasband_runtime_profile_json(ScyllasBandRuntime* runtime, char** out_json);

/* Loads the graphs a short sentence needs so the first request starts quickly. voice_id may be NULL. */
SCYLLASBAND_API ScyllasBandStatus scyllasband_warmup(ScyllasBandRuntime* runtime, const char* voice_id);

/* Explicit CPU LiteRT session preparation (no inference). Names are manifest
   component keys. Validate all names before opening any graph. A backend
   failure/cancellation may leave earlier successfully opened sessions cached.
   Synchronous; call between requests, not from callbacks. */
SCYLLASBAND_API ScyllasBandStatus scyllasband_runtime_prepare_graphs(
    ScyllasBandRuntime* runtime, const char* const* components, uint32_t count);

/* The sentence plan for a request (normalized text split into sentences), without synthesizing.
   Free *out_json with scyllasband_string_free. */
SCYLLASBAND_API ScyllasBandStatus scyllasband_plan_json(ScyllasBandRuntime* runtime, const ScyllasBandRequest* request, char** out_json);

/* Speaks the whole request into one waveform. Free with scyllasband_audio_free. */
SCYLLASBAND_API ScyllasBandStatus scyllasband_synthesize(ScyllasBandRuntime* runtime, const ScyllasBandRequest* request, ScyllasBandAudio* out_audio);

/* Speaks the request target by target, calling `callback` from the calling thread as audio is ready. */
SCYLLASBAND_API ScyllasBandStatus scyllasband_synthesize_stream(ScyllasBandRuntime* runtime, const ScyllasBandRequest* request,
                                                                ScyllasBandEventCallback callback, void* user_data);

/* Same synthesis contracts, with optional per-request timing. NULL selects legacy defaults. */
SCYLLASBAND_API ScyllasBandStatus scyllasband_synthesize_with_timing(ScyllasBandRuntime* runtime,
    const ScyllasBandRequest* request, const ScyllasBandTiming* timing, ScyllasBandAudio* out_audio);
SCYLLASBAND_API ScyllasBandStatus scyllasband_synthesize_stream_with_timing(ScyllasBandRuntime* runtime,
    const ScyllasBandRequest* request, const ScyllasBandTiming* timing, ScyllasBandEventCallback callback, void* user_data);

/* Multi-record requests use the same planner/streamer as text requests.
   The common request supplies speed, steps, sampler, seed, temperature and
   normalize_text only; text/voice_id/language/delivery are ignored.
   Adjacent records with matching resolved voice/language/delivery share a chain.
   Inter-chain pause is independent of punctuation timing, finite 0..60000 ms;
   zeros are prepended to the next chain's first audio event, never at the ends.
   Audio metadata contains absolute sample_start, speech_sample_start,
   pause_samples and exclusive sample_end. No ABI layout changes. */
SCYLLASBAND_API ScyllasBandStatus scyllasband_plan_records_json(ScyllasBandRuntime* runtime,
    const ScyllasBandRecord* records, uint32_t count, int32_t normalize_text, char** out_json);
/* Experimental one-shot preview-only graph contract. Values: duration
   identity[512], baseline[32], delta[32], mask[32], confidence[1],
   speaker[320]; same reference layout + speaker[640] for estimator;
   vocoder speaker[384]. All float32, 2562 values total. Copied at entry.
   Never accepted on an ordinary bundle. Caller supplies qualified rows. */
SCYLLASBAND_API ScyllasBandStatus scyllasband_synthesize_dynamic(
    ScyllasBandRuntime* runtime, const ScyllasBandRequest* request,
    const ScyllasBandTiming* timing, const float* values, uint32_t count, ScyllasBandAudio* out_audio);

SCYLLASBAND_API ScyllasBandStatus scyllasband_synthesize_records(ScyllasBandRuntime* runtime,
    const ScyllasBandRecord* records, uint32_t count, const ScyllasBandRequest* common,
    const ScyllasBandTiming* timing, double inter_chain_pause_ms, ScyllasBandAudio* out_audio);
SCYLLASBAND_API ScyllasBandStatus scyllasband_synthesize_records_stream(ScyllasBandRuntime* runtime,
    const ScyllasBandRecord* records, uint32_t count, const ScyllasBandRequest* common,
    const ScyllasBandTiming* timing, double inter_chain_pause_ms, ScyllasBandEventCallback callback, void* user_data);

/* Group-speak markup uses request.text and optional default voice/language/delivery.
   Tags [voice], [language], [voice:language:delivery] apply within each line,
   resetting to the defaults at the next line. The same record planner is used. */
SCYLLASBAND_API ScyllasBandStatus scyllasband_plan_group_json(ScyllasBandRuntime* runtime,
    const ScyllasBandRequest* request, char** out_json);
SCYLLASBAND_API ScyllasBandStatus scyllasband_synthesize_group(ScyllasBandRuntime* runtime,
    const ScyllasBandRequest* request, const ScyllasBandTiming* timing, double inter_chain_pause_ms, ScyllasBandAudio* out_audio);
SCYLLASBAND_API ScyllasBandStatus scyllasband_synthesize_group_stream(ScyllasBandRuntime* runtime,
    const ScyllasBandRequest* request, const ScyllasBandTiming* timing, double inter_chain_pause_ms,
    ScyllasBandEventCallback callback, void* user_data);

/* Stops requests already issued on `runtime` (running or waiting for it); later requests are unaffected.
   LiteRT CPU can poll during a compiled invocation; other backends/delegated kernels may stop only
   at graph boundaries. Safe to call from any thread. */
SCYLLASBAND_API void scyllasband_cancel(ScyllasBandRuntime* runtime);

SCYLLASBAND_API void scyllasband_audio_free(ScyllasBandAudio* audio);
SCYLLASBAND_API void scyllasband_string_free(char* value);

#ifdef __cplusplus
}
#endif

#endif /* SCYLLASBAND_H */

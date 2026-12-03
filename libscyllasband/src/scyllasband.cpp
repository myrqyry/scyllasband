// C ABI over the engine (include/scyllasband.h) and the parity-harness entry points (src/scyllasband_test_api.h).
#include "scyllasband.h"

#include "scyllasband_engine.h"
#include "scyllasband_test_api.h"
#include "scyllasband_text.h"

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdlib>
#include <cstring>
#include <mutex>
#include <limits>
#include <string>

using namespace scyllasband;

struct ScyllasBandRuntime {
    std::unique_ptr<Engine> engine;
    std::string voices_json;
    std::mutex mutex;
    bool pipeline = false;
    ScyllasBandTestNoise test_noise = nullptr;
    void* test_noise_user = nullptr;
};

namespace {

thread_local std::string g_last_error;

template <typename Fn>
ScyllasBandStatus guarded(Fn&& fn) {
    try {
        fn();
        g_last_error.clear();
        return SCYLLASBAND_OK;
    } catch (const CancelledError& error) {
        g_last_error = error.what();
        return SCYLLASBAND_ERROR_CANCELLED;
    } catch (const std::invalid_argument& error) {
        g_last_error = error.what();
        return SCYLLASBAND_ERROR_INVALID_ARGUMENT;
    } catch (const std::exception& error) {
        g_last_error = error.what();
        return SCYLLASBAND_ERROR_RUNTIME;
    } catch (...) {
        g_last_error = "Unknown native error";
        return SCYLLASBAND_ERROR_RUNTIME;
    }
}

char* copy_string(const std::string& value) {
    char* out = static_cast<char*>(std::malloc(value.size() + 1));
    if (out == nullptr) throw std::bad_alloc();
    std::memcpy(out, value.c_str(), value.size() + 1);
    return out;
}

float* copy_floats(const std::vector<float>& values) {
    float* out = static_cast<float*>(std::malloc(std::max<std::size_t>(1, values.size()) * sizeof(float)));
    if (out == nullptr) throw std::bad_alloc();
    std::copy(values.begin(), values.end(), out);
    return out;
}

void require(bool condition, const char* message) {
    if (!condition) throw std::invalid_argument(message);
}

SynthesisOptions options_from(const ScyllasBandRequest* request, bool common_only = false) {
    require(request != nullptr, "request is required");
    SynthesisOptions options;
    if (!common_only) {
        require(request->voice_id != nullptr && request->voice_id[0] != '\0', "request.voice_id is required");
        options.text = request->text ? request->text : "";
        options.voice = request->voice_id;
        options.language = request->language ? request->language : "";
        options.has_delivery = request->delivery != nullptr;
        options.delivery_spec = request->delivery ? request->delivery : "";
    }
    options.speed = request->speed;
    options.steps = request->steps;
    switch (request->sampler) {
        case SCYLLASBAND_SAMPLER_DEFAULT: break;
        case SCYLLASBAND_SAMPLER_HEUN: options.sampler = "heun"; break;
        case SCYLLASBAND_SAMPLER_EULER: options.sampler = "euler"; break;
        case SCYLLASBAND_SAMPLER_MIDPOINT: options.sampler = "midpoint"; break;
        case SCYLLASBAND_SAMPLER_RK4: options.sampler = "rk4"; break;
        default: throw std::invalid_argument("Unsupported sampler");
    }
    if (request->has_seed) options.seed = request->seed;
    options.temperature = request->temperature;
    options.normalize = request->normalize_text != 0;
    return options;
}

void apply_timing(SynthesisOptions& options, const ScyllasBandTiming* timing) {
    if (!timing) return;
    // Only read the size tag until the known prefix has been validated.
    require(timing->struct_size >= offsetof(ScyllasBandTiming, punctuation_pause_ms) + sizeof(double),
            "ScyllasBandTiming is too small");
    require(timing->reserved == 0, "ScyllasBandTiming reserved must be zero");
    require(std::isfinite(timing->punctuation_pause_ms) && timing->punctuation_pause_ms >= 0 &&
            timing->punctuation_pause_ms <= 500, "punctuation_pause_ms must be finite and within 0–500");
    options.punctuation_pause_ms = timing->punctuation_pause_ms;
    if (timing->struct_size >= sizeof(ScyllasBandTimingV2)) {
        // The v1 initializer continues to write only the original prefix.
        // Read the appended bytes only when the caller declares that size.
        uint32_t alignment = 0, reserved = 0;
        const auto* bytes = reinterpret_cast<const unsigned char*>(timing);
        std::memcpy(&alignment, bytes + offsetof(ScyllasBandTimingV2, alignment), sizeof(alignment));
        std::memcpy(&reserved, bytes + offsetof(ScyllasBandTimingV2, reserved2), sizeof(reserved));
        require(alignment <= 1 && reserved == 0, "Invalid timing alignment extension");
        options.alignment = alignment != 0;
        options.sample_offsets = options.alignment;
    }
    if (timing->struct_size >= sizeof(ScyllasBandTimingV3)) {
        uint32_t profiles = 0, reserved = 0;
        const auto* bytes = reinterpret_cast<const unsigned char*>(timing);
        std::memcpy(&profiles, bytes + offsetof(ScyllasBandTimingV3, profiles), sizeof(profiles));
        std::memcpy(&reserved, bytes + offsetof(ScyllasBandTimingV3, reserved3), sizeof(reserved));
        require((profiles & ~uint32_t{7}) == 0 && reserved == 0 && (!profiles || options.alignment),
                "Invalid viseme profile extension");
        options.viseme_profiles = profiles;
    }
}

std::vector<SpeechRecord> records_from(const ScyllasBandRecord* records, uint32_t count) {
    require(count == 0 || records != nullptr, "records are required");
    require(count <= static_cast<uint32_t>(std::numeric_limits<int>::max()), "Too many records");
    std::vector<SpeechRecord> result;
    result.reserve(count);
    for (uint32_t i = 0; i < count; ++i) {
        const auto& r = records[i];
        result.push_back({r.text ? r.text : "", r.voice_id ? r.voice_id : "", r.language ? r.language : "",
                          r.delivery ? std::optional<std::string>(r.delivery) : std::nullopt});
    }
    return result;
}

SynthesisOptions record_options(const ScyllasBandRequest* common, const ScyllasBandTiming* timing, double pause) {
    auto options = options_from(common, true);
    apply_timing(options, timing);
    require(std::isfinite(pause) && pause >= 0 && pause <= 60000, "inter_chain_pause_ms must be finite and within 0–60000");
    options.inter_chain_pause_ms = pause;
    options.sample_offsets = true;
    return options;
}

ChunkNoiseFn test_noise(ScyllasBandRuntime* runtime) {
    if (runtime->test_noise == nullptr) return nullptr;
    const int dim = runtime->engine->latent_dim();
    return [runtime, dim](int index, uint64_t seed, bool has_seed, int64_t frames, float* out) {
        runtime->test_noise(index, seed, has_seed ? 1 : 0, dim, frames, out, runtime->test_noise_user);
    };
}

Json annotate(Engine& engine, Json metadata, const SynthesisOptions& options, const std::string& language, const Json& delivery, int steps,
              const std::string& sampler) {
    metadata.set("backend", Json(engine.backend_name()));
    metadata.set("accelerator", Json(engine.accelerator()));
    metadata.set("bundle_dir", Json(engine.bundle_dir()));
    metadata.set("voice_id", Json(options.voice));
    metadata.set("language", Json(language));
    metadata.set("delivery", delivery);
    metadata.set("steps", Json(steps));
    metadata.set("sampler", Json(sampler));
    metadata.set("speed", Json(options.speed));
    if (options.punctuation_pause_ms > 0) metadata.set("punctuation_pause_ms", Json(options.punctuation_pause_ms));
    metadata.set("seed", options.seed ? Json(static_cast<int64_t>(*options.seed)) : Json());
    return metadata;
}

std::vector<int64_t> int_list(const Json& value) {
    std::vector<int64_t> out;
    for (const Json& item : value.elements()) out.push_back(item.integer());
    return out;
}

}  // namespace

extern "C" {

const char* scyllasband_version(void) { return SCYLLASBAND_ABI_VERSION; }

const char* scyllasband_backend(void) {
#if defined(SCYLLASBAND_WITH_LITERT)
    return "litert";
#elif defined(SCYLLASBAND_WITH_APPLE)
    return "apple";
#else
    return "onnx";
#endif
}

const char* scyllasband_last_error(void) { return g_last_error.c_str(); }

void scyllasband_request_init(ScyllasBandRequest* request) {
    if (request == nullptr) return;
    std::memset(request, 0, sizeof(*request));
    request->speed = 1.0f;
    request->temperature = 1.0f;
    request->normalize_text = 1;
}

ScyllasBandStatus scyllasband_request_set_quality(ScyllasBandRequest* request, ScyllasBandQuality quality) {
    return guarded([&] {
        require(request != nullptr, "request is required");
        switch (quality) {
            case SCYLLASBAND_QUALITY_STANDARD:
                request->steps = 0;
                request->sampler = SCYLLASBAND_SAMPLER_DEFAULT;
                request->temperature = 1.0f;
                break;
            case SCYLLASBAND_QUALITY_DRAFT:
                request->steps = 2;
                request->sampler = SCYLLASBAND_SAMPLER_EULER;
                request->temperature = 1.0f;
                break;
            case SCYLLASBAND_QUALITY_HIGH:
                request->steps = 8;
                request->sampler = SCYLLASBAND_SAMPLER_HEUN;
                request->temperature = 0.92f;
                break;
            case SCYLLASBAND_QUALITY_ULTRA:
                request->steps = 16;
                request->sampler = SCYLLASBAND_SAMPLER_RK4;
                request->temperature = 0.88f;
                break;
            default:
                throw std::invalid_argument("Unknown quality tier");
        }
    });
}

ScyllasBandStatus scyllasband_runtime_create(const ScyllasBandRuntimeOptions* options, ScyllasBandRuntime** out_runtime) {
    return scyllasband_runtime_create_with_model_regions(options, nullptr, 0, out_runtime);
}

static ScyllasBandStatus create_runtime(const ScyllasBandRuntimeOptions* options,
                                       const ScyllasBandModelRegion* regions, uint32_t region_count,
                                       const char* cache_dir, ScyllasBandRuntime** out_runtime) {
    return guarded([&] {
        require(out_runtime != nullptr, "out_runtime is required");
        *out_runtime = nullptr;
        require(options != nullptr && options->bundle_dir != nullptr && options->bundle_dir[0] != '\0', "options.bundle_dir is required");
        require(options->threads >= 0, "options.threads must be zero or positive");
        require(region_count == 0 || regions != nullptr, "model regions are required");
#if !defined(SCYLLASBAND_WITH_LITERT) || !defined(__linux__)
        require(region_count == 0, "model regions require Linux/Android LiteRT");
#endif
        BackendOptions backend{options->bundle_dir, options->threads, static_cast<int>(options->accelerator)};
        if (cache_dir) {
#if defined(SCYLLASBAND_WITH_LITERT) && defined(__linux__) && !defined(__ANDROID__) && defined(__x86_64__)
            require(options->accelerator == SCYLLASBAND_ACCELERATOR_CPU && region_count == 0 && cache_dir[0],
                    "cache requires Linux x86-64 LiteRT CPU file models and a nonempty directory");
            backend.cache_dir = cache_dir;
#else
            require(false, "persistent cache requires Linux x86-64 LiteRT CPU");
#endif
        }
        backend.model_regions.reserve(region_count);
        for (uint32_t i = 0; i < region_count; ++i) {
            require(regions[i].artifact_path != nullptr, "model region artifact_path is required");
            backend.model_regions.push_back({regions[i].artifact_path, regions[i].fd, regions[i].offset, regions[i].size});
        }
        auto runtime = std::make_unique<ScyllasBandRuntime>();
        runtime->engine = std::make_unique<Engine>(backend);
        Engine& engine = *runtime->engine;
        Json info{Json::Object{}};
        info.set("backend", Json(engine.backend_name()));
        info.set("accelerator", Json(engine.accelerator()));
        info.set("sample_rate", Json(engine.sample_rate()));
        info.set("release_id", Json(engine.release()));
        info.set("default_voice", Json(engine.voices().front().id));
        Json::Array voices;
        for (const Voice& voice : engine.voices()) {
            Json item{Json::Object{}};
            item.set("id", Json(voice.id));
            item.set("languages", Json::array_of(voice.languages));
            item.set("default_language", Json(voice.default_language));
            voices.push_back(std::move(item));
        }
        info.set("voices", Json(std::move(voices)));
        runtime->voices_json = info.dump();
        *out_runtime = runtime.release();
    });
}

ScyllasBandStatus scyllasband_runtime_create_with_model_regions(const ScyllasBandRuntimeOptions* options,
                                                              const ScyllasBandModelRegion* regions, uint32_t region_count,
                                                              ScyllasBandRuntime** out_runtime) {
    return create_runtime(options, regions, region_count, nullptr, out_runtime);
}

ScyllasBandStatus scyllasband_runtime_create_with_cache(const ScyllasBandRuntimeOptions* options, const char* cache_dir,
                                                        ScyllasBandRuntime** out_runtime) {
    return create_runtime(options, nullptr, 0, cache_dir, out_runtime);
}

void scyllasband_runtime_destroy(ScyllasBandRuntime* runtime) { delete runtime; }

ScyllasBandStatus scyllasband_runtime_set_pipeline(ScyllasBandRuntime* runtime, int32_t enabled) {
    return guarded([&] {
        require(runtime != nullptr, "runtime is required");
        require(enabled == 0 || enabled == 1, "pipeline must be 0 or 1");
        std::lock_guard<std::mutex> lock(runtime->mutex);
        require(!enabled || runtime->engine->supports_pipeline(), "pipeline is not qualified for this backend/accelerator");
        runtime->pipeline = enabled != 0;
    });
}

ScyllasBandStatus scyllasband_runtime_set_profiling(ScyllasBandRuntime* runtime, int32_t enabled) {
    return guarded([&] {
        require(runtime != nullptr && (enabled == 0 || enabled == 1), "Invalid profiling request");
        std::lock_guard<std::mutex> lock(runtime->mutex);
        runtime->engine->set_profiling(enabled != 0);
    });
}

ScyllasBandStatus scyllasband_runtime_profile_json(ScyllasBandRuntime* runtime, char** out_json) {
    return guarded([&] {
        require(runtime != nullptr && out_json != nullptr, "runtime and out_json are required");
        *out_json = nullptr;
        std::lock_guard<std::mutex> lock(runtime->mutex);
        *out_json = copy_string(runtime->engine->profile_snapshot().dump());
    });
}

const char* scyllasband_voices_json(ScyllasBandRuntime* runtime) { return runtime == nullptr ? "{}" : runtime->voices_json.c_str(); }

ScyllasBandStatus scyllasband_runtime_prepare_graphs(
    ScyllasBandRuntime* runtime, const char* const* components, uint32_t count) {
    return guarded([&] {
        require(runtime && components && count, "Select at least one graph");
        const uint64_t generation = runtime->engine->cancel_generation();
        std::lock_guard<std::mutex> lock(runtime->mutex);
        require(std::string(runtime->engine->backend_name()) == "litert" &&
                runtime->engine->accelerator() == "cpu", "Graph preparation requires CPU LiteRT");
        require(count <= runtime->engine->manifest().get("components").size(), "Too many graph components");
        std::vector<std::string> names;
        names.reserve(count);
        for (uint32_t i = 0; i < count; ++i) {
            require(components[i] && components[i][0], "Invalid component name");
            names.emplace_back(components[i]);
        }
        runtime->engine->begin_request(generation);
        runtime->engine->prepare_graphs(names);
    });
}

ScyllasBandStatus scyllasband_warmup(ScyllasBandRuntime* runtime, const char* voice_id) {
    return guarded([&] {
        require(runtime != nullptr, "runtime is required");
        const uint64_t generation = runtime->engine->cancel_generation();
        std::lock_guard<std::mutex> lock(runtime->mutex);
        runtime->engine->begin_request(generation);
        SynthesisOptions options;
        options.text = "Hello.";
        options.voice = voice_id && voice_id[0] ? voice_id : runtime->engine->voices().front().id;
        options.steps = 1;
        options.sampler = "euler";
        options.seed = 0;
        synthesize_stream(*runtime->engine, options, [](const StreamEvent&) { return true; });
    });
}

ScyllasBandStatus scyllasband_plan_json(ScyllasBandRuntime* runtime, const ScyllasBandRequest* request, char** out_json) {
    return guarded([&] {
        require(runtime != nullptr && out_json != nullptr, "runtime and out_json are required");
        *out_json = nullptr;
        SynthesisOptions options = options_from(request);
        std::lock_guard<std::mutex> lock(runtime->mutex);
        *out_json = copy_string(plan_text(*runtime->engine, options).to_json().dump());
    });
}

void scyllasband_timing_init(ScyllasBandTiming* timing) {
    if (timing) *timing = ScyllasBandTiming{sizeof(ScyllasBandTiming), 0, 0.0};
}

void scyllasband_timing_v2_init(ScyllasBandTimingV2* timing) {
    if (timing) *timing = ScyllasBandTimingV2{{sizeof(ScyllasBandTimingV2), 0, 0.0}, 0, 0};
}

void scyllasband_timing_v3_init(ScyllasBandTimingV3* timing) {
    if (timing) *timing = ScyllasBandTimingV3{{{sizeof(ScyllasBandTimingV3), 0, 0.0}, 0, 0}, 0, 0};
}

ScyllasBandStatus scyllasband_synthesize(ScyllasBandRuntime* runtime, const ScyllasBandRequest* request, ScyllasBandAudio* out_audio) {
    return scyllasband_synthesize_with_timing(runtime, request, nullptr, out_audio);
}

ScyllasBandStatus scyllasband_synthesize_with_timing(ScyllasBandRuntime* runtime, const ScyllasBandRequest* request,
                                                    const ScyllasBandTiming* timing, ScyllasBandAudio* out_audio) {
    return guarded([&] {
        require(runtime != nullptr && out_audio != nullptr, "runtime and out_audio are required");
        *out_audio = ScyllasBandAudio{};
        SynthesisOptions options = options_from(request);
        apply_timing(options, timing);
        const uint64_t generation = runtime->engine->cancel_generation();
        std::lock_guard<std::mutex> lock(runtime->mutex);
        Engine& engine = *runtime->engine;
        engine.begin_request(generation);
        options.pipeline = runtime->pipeline;
        std::vector<float> samples;
        std::string language;
        Json delivery;
        Json summary = synthesize_stream(engine, options, [&](const StreamEvent& event) {
            if (event.type == StreamEvent::kAudio) samples.insert(samples.end(), event.audio->begin(), event.audio->end());
            if (event.type == StreamEvent::kPlan) {
                const Json& first = event.metadata.get("chunks")[0];
                language = first.get("language").str();
                delivery = first.get("delivery");
            }
            return true;
        }, test_noise(runtime));
        const int steps = options.steps > 0 ? options.steps : engine.default_steps();
        std::string sampler = options.sampler.empty() ? engine.default_sampler() : options.sampler;
        Json metadata = annotate(engine, std::move(summary), options, language, delivery, steps, sampler);
        out_audio->samples = copy_floats(samples);
        out_audio->sample_count = static_cast<int64_t>(samples.size());
        out_audio->sample_rate = engine.sample_rate();
        out_audio->metadata_json = copy_string(metadata.dump());
    });
}

ScyllasBandStatus scyllasband_synthesize_stream(ScyllasBandRuntime* runtime, const ScyllasBandRequest* request, ScyllasBandEventCallback callback,
                                                void* user_data) {
    return scyllasband_synthesize_stream_with_timing(runtime, request, nullptr, callback, user_data);
}

ScyllasBandStatus scyllasband_synthesize_stream_with_timing(ScyllasBandRuntime* runtime, const ScyllasBandRequest* request,
                                                            const ScyllasBandTiming* timing, ScyllasBandEventCallback callback, void* user_data) {
    return guarded([&] {
        require(runtime != nullptr && callback != nullptr, "runtime and callback are required");
        SynthesisOptions options = options_from(request);
        apply_timing(options, timing);
        const uint64_t generation = runtime->engine->cancel_generation();
        std::lock_guard<std::mutex> lock(runtime->mutex);
        Engine& engine = *runtime->engine;
        engine.begin_request(generation);
        options.pipeline = runtime->pipeline;
        synthesize_stream(engine, options, [&](const StreamEvent& event) {
            const std::string metadata = event.metadata.dump();
            ScyllasBandEvent out{};
            out.type = static_cast<ScyllasBandEventType>(event.type);
            out.chunk_index = event.chunk ? event.chunk->index : -1;
            out.chunk_count = event.chunk_count;
            out.chunk_id = event.chunk ? event.chunk->chunk_id.c_str() : nullptr;
            out.metadata_json = metadata.c_str();
            out.samples = event.audio ? event.audio->data() : nullptr;
            out.sample_count = event.audio ? static_cast<int64_t>(event.audio->size()) : 0;
            out.sample_rate = engine.sample_rate();
            return callback(&out, user_data) == 0;
        }, test_noise(runtime));
    });
}

ScyllasBandStatus scyllasband_plan_records_json(ScyllasBandRuntime* runtime, const ScyllasBandRecord* records,
                                                 uint32_t count, int32_t normalize_text, char** out_json) {
    return guarded([&] {
        require(runtime != nullptr && out_json != nullptr, "runtime and out_json are required");
        *out_json = nullptr;
        const auto rows = records_from(records, count);
        std::lock_guard<std::mutex> lock(runtime->mutex);
        *out_json = copy_string(plan_records(*runtime->engine, rows, normalize_text != 0).to_json().dump());
    });
}

static std::vector<SpeechRecord> group_rows(const ScyllasBandRequest* request) {
    require(request != nullptr, "request is required");
    return parse_group_records({request->text ? request->text : "", request->voice_id ? request->voice_id : "",
        request->language ? request->language : "", request->delivery ? std::optional<std::string>(request->delivery) : std::nullopt});
}

// Shared implementation for structured records and group markup; callers hold no lock.
static void render_rows(ScyllasBandRuntime* runtime, const std::vector<SpeechRecord>& rows,
                        SynthesisOptions options, uint64_t generation, ScyllasBandAudio* out_audio, const float* dynamic_values = nullptr) {
    std::lock_guard<std::mutex> lock(runtime->mutex);
    Engine& engine = *runtime->engine;
    engine.begin_request(generation);
    options.pipeline = runtime->pipeline;
    require(engine.dynamic_conditioning() == (dynamic_values != nullptr), "Preview conditioning payload does not match runtime");
    struct ScopedConditioning {
        Engine& engine;
        ~ScopedConditioning() { engine.set_dynamic_conditioning(nullptr); }
    } clear{engine};
    engine.set_dynamic_conditioning(dynamic_values);
    const auto plan = plan_records(engine, rows, options.normalize);
    std::vector<float> samples;
    auto metadata = synthesize_plan_stream(engine, plan, options, [&](const StreamEvent& event) {
        if (event.type == StreamEvent::kAudio) samples.insert(samples.end(), event.audio->begin(), event.audio->end());
        return true;
    }, test_noise(runtime));
    metadata.set("backend", Json(engine.backend_name()));
    metadata.set("accelerator", Json(engine.accelerator()));
    metadata.set("sample_count", Json(samples.size()));
    metadata.set("inter_chain_pause_ms", Json(options.inter_chain_pause_ms));
    metadata.set("punctuation_pause_ms", Json(options.punctuation_pause_ms));
    metadata.set("steps", Json(options.steps > 0 ? options.steps : engine.default_steps()));
    metadata.set("sampler", Json(options.sampler.empty() ? engine.default_sampler() : options.sampler));
    metadata.set("speed", Json(options.speed));
    // Allocate both results before publishing ownership to the caller.
    std::unique_ptr<char, decltype(&std::free)> json(copy_string(metadata.dump()), &std::free);
    out_audio->samples = copy_floats(samples);
    out_audio->sample_count = static_cast<int64_t>(samples.size());
    out_audio->sample_rate = engine.sample_rate();
    out_audio->metadata_json = json.release();
}

static void stream_rows(ScyllasBandRuntime* runtime, const std::vector<SpeechRecord>& rows,
                         SynthesisOptions options, uint64_t generation, ScyllasBandEventCallback callback, void* user_data) {
    std::lock_guard<std::mutex> lock(runtime->mutex);
    Engine& engine = *runtime->engine;
    engine.begin_request(generation);
    options.pipeline = runtime->pipeline;
    synthesize_plan_stream(engine, plan_records(engine, rows, options.normalize), options, [&](const StreamEvent& event) {
        const std::string metadata = event.metadata.dump();
        ScyllasBandEvent out{};
        out.type = static_cast<ScyllasBandEventType>(event.type);
        out.chunk_index = event.chunk ? event.chunk->index : -1;
        out.chunk_count = event.chunk_count;
        out.chunk_id = event.chunk ? event.chunk->chunk_id.c_str() : nullptr;
        out.metadata_json = metadata.c_str();
        out.samples = event.audio ? event.audio->data() : nullptr;
        out.sample_count = event.audio ? static_cast<int64_t>(event.audio->size()) : 0;
        out.sample_rate = engine.sample_rate();
        return callback(&out, user_data) == 0;
    }, test_noise(runtime));
}

ScyllasBandStatus scyllasband_synthesize_dynamic(ScyllasBandRuntime* runtime, const ScyllasBandRequest* request,
    const ScyllasBandTiming* timing, const float* values, uint32_t count, ScyllasBandAudio* out_audio) {
    return guarded([&] {
        require(runtime && out_audio, "runtime and out_audio are required");
        *out_audio = ScyllasBandAudio{};
        require(values && count == 2562, "Preview conditioning requires 2562 floats");
        const std::vector<float> owned(values, values + count);
        require(std::all_of(owned.begin(), owned.end(), [](float v) { return std::isfinite(v); }), "Nonfinite preview conditioning");
        const auto generation = runtime->engine->cancel_generation();
        auto options = options_from(request);
        apply_timing(options, timing);
        const std::vector<SpeechRecord> rows{{options.text, options.voice, options.language,
            options.has_delivery ? std::optional<std::string>(options.delivery_spec) : std::nullopt}};
        render_rows(runtime, rows, options, generation, out_audio, owned.data());
    });
}

ScyllasBandStatus scyllasband_synthesize_records(ScyllasBandRuntime* runtime, const ScyllasBandRecord* records,
    uint32_t count, const ScyllasBandRequest* common, const ScyllasBandTiming* timing, double pause, ScyllasBandAudio* out_audio) {
    return guarded([&] {
        require(runtime != nullptr && out_audio != nullptr, "runtime and out_audio are required");
        *out_audio = ScyllasBandAudio{};
        const auto generation = runtime->engine->cancel_generation();
        const auto options = record_options(common, timing, pause);
        render_rows(runtime, records_from(records, count), options, generation, out_audio);
    });
}

ScyllasBandStatus scyllasband_synthesize_records_stream(ScyllasBandRuntime* runtime, const ScyllasBandRecord* records,
    uint32_t count, const ScyllasBandRequest* common, const ScyllasBandTiming* timing, double pause,
    ScyllasBandEventCallback callback, void* user_data) {
    return guarded([&] {
        require(runtime != nullptr && callback != nullptr, "runtime and callback are required");
        const auto generation = runtime->engine->cancel_generation();
        const auto options = record_options(common, timing, pause);
        stream_rows(runtime, records_from(records, count), options, generation, callback, user_data);
    });
}

ScyllasBandStatus scyllasband_plan_group_json(ScyllasBandRuntime* runtime, const ScyllasBandRequest* request, char** out_json) {
    return guarded([&] {
        require(runtime != nullptr && out_json != nullptr, "runtime and out_json are required");
        *out_json = nullptr;
        const auto rows = group_rows(request);
        std::lock_guard<std::mutex> lock(runtime->mutex);
        *out_json = copy_string(plan_records(*runtime->engine, rows, request->normalize_text != 0).to_json().dump());
    });
}

ScyllasBandStatus scyllasband_synthesize_group(ScyllasBandRuntime* runtime, const ScyllasBandRequest* request,
    const ScyllasBandTiming* timing, double pause, ScyllasBandAudio* out_audio) {
    return guarded([&] {
        require(runtime != nullptr && out_audio != nullptr, "runtime and out_audio are required");
        *out_audio = ScyllasBandAudio{};
        const auto generation = runtime->engine->cancel_generation();
        const auto options = record_options(request, timing, pause);
        render_rows(runtime, group_rows(request), options, generation, out_audio);
    });
}

ScyllasBandStatus scyllasband_synthesize_group_stream(ScyllasBandRuntime* runtime, const ScyllasBandRequest* request,
    const ScyllasBandTiming* timing, double pause, ScyllasBandEventCallback callback, void* user_data) {
    return guarded([&] {
        require(runtime != nullptr && callback != nullptr, "runtime and callback are required");
        const auto generation = runtime->engine->cancel_generation();
        const auto options = record_options(request, timing, pause);
        stream_rows(runtime, group_rows(request), options, generation, callback, user_data);
    });
}

void scyllasband_cancel(ScyllasBandRuntime* runtime) {
    if (runtime != nullptr) runtime->engine->request_cancel();
}

void scyllasband_audio_free(ScyllasBandAudio* audio) {
    if (audio == nullptr) return;
    std::free(audio->samples);
    std::free(audio->metadata_json);
    *audio = ScyllasBandAudio{};
}

void scyllasband_string_free(char* value) { std::free(value); }

// --- parity harness entry points ------------------------------------------------------------------------------------

void scyllasband_test_free(void* pointer) { std::free(pointer); }

int32_t scyllasband_test_normalize(const char* text, const char* language, char** out_text) {
    return guarded([&] { *out_text = copy_string(normalize_spoken_text(text ? text : "", language ? language : "en_us")); });
}

int32_t scyllasband_test_split_sentences(const char* text, char** out_json) {
    return guarded([&] {
        Json::Array out;
        for (const Text& sentence : split_sentences(unicode::decode(text ? text : ""))) out.emplace_back(unicode::encode(sentence));
        *out_json = copy_string(Json(std::move(out)).dump());
    });
}

int32_t scyllasband_test_punctuated_segments(const char* text, int32_t max_chars, char** out_json) {
    return guarded([&] {
        Json::Array out;
        for (const auto& [segment, tokens] : punctuated_segments(unicode::decode(text ? text : ""), static_cast<std::size_t>(max_chars))) {
            out.push_back(Json(Json::Array{Json(unicode::encode(segment)), Json::array_of(tokens)}));
        }
        *out_json = copy_string(Json(std::move(out)).dump());
    });
}

int32_t scyllasband_test_unicode(const char* text, const char* operation, char** out_text) {
    return guarded([&] {
        unicode::Text value = unicode::decode(text ? text : "");
        std::string op = operation ? operation : "";
        require(op == "lower" || op == "nfc", "operation must be lower or nfc");
        *out_text = copy_string(unicode::encode(op == "lower" ? unicode::lower(value) : unicode::nfc(value)));
    });
}

int32_t scyllasband_test_phonemize(ScyllasBandRuntime* runtime, const char* text, const char* language, char** out_json) {
    return guarded([&] {
        require(runtime != nullptr && out_json != nullptr, "runtime and out_json are required");
        std::lock_guard<std::mutex> lock(runtime->mutex);
        Phonemized result = runtime->engine->phonemize(text ? text : "", language ? language : "en_us");
        Json out{Json::Object{}};
        out.set("phones", Json::array_of(result.phones));
        out.set("word_starts", Json::array_of(result.word_starts));
        out.set("word_boundary_candidates", Json::array_of(result.word_boundary_candidates));
        out.set("punctuation", result.punctuation);
        out.set("g2p_segments", Json::array_of(result.segments));
        *out_json = copy_string(out.dump());
    });
}

int32_t scyllasband_test_synthesize_sentence(ScyllasBandRuntime* runtime, const char* request_json, const float* noise, int64_t noise_frames,
                                             const float* prefix, int64_t prefix_frames, char** out_json, float** out_latents,
                                             int64_t* out_latent_count, float** out_audio, int64_t* out_sample_count) {
    return guarded([&] {
        require(runtime != nullptr && request_json != nullptr && out_json != nullptr, "runtime, request_json and out_json are required");
        const uint64_t generation = runtime->engine->cancel_generation();
        std::lock_guard<std::mutex> lock(runtime->mutex);
        Engine& engine = *runtime->engine;
        engine.begin_request(generation);
        Json request = Json::parse(request_json);
        Sentence sentence;
        for (const Json& phone : request.get("phones").elements()) sentence.phones.push_back(phone.str());
        for (int64_t index : int_list(request.get("word_starts"))) sentence.word_starts.push_back(static_cast<int>(index));
        sentence.before_ids = int_list(request.get("before_ids"));
        sentence.after_ids = int_list(request.get("after_ids"));
        const std::string voice = request.get("voice").str(), language = request.get("language").str();
        const std::string delivery_spec = request.get("delivery").str();
        DeliveryTensors delivery{};
        Delivery::parse(request.get("delivery").is_null() ? nullptr : delivery_spec.c_str()).tensors(delivery.values, delivery.present);
        const double speed = request.get("speed").num(1.0);
        Json out{Json::Object{}};
        std::vector<int> forced;
        if (request.get("durations").is_array()) {
            for (int64_t frames : int_list(request.get("durations"))) forced.push_back(static_cast<int>(frames));
        }
        if (noise == nullptr) {
            std::vector<int> durations = forced.empty()
                ? engine.durations(sentence, engine.voice_index(voice), engine.language_index(language), delivery, speed)
                : forced;
            out.set("durations", Json::array_of(durations));
            *out_json = copy_string(out.dump());
            return;
        }
        const std::size_t dim = static_cast<std::size_t>(engine.latent_dim());
        std::vector<float> prefix_values(prefix ? prefix : nullptr, prefix ? prefix + dim * static_cast<std::size_t>(prefix_frames) : nullptr);
        SentenceResult result = engine.synthesize_sentence(
            sentence, voice, language, delivery, prefix_values, prefix ? prefix_frames : 0, static_cast<int>(request.get("steps").integer(8)),
            request.get("sampler").str("heun"), speed,
            [&](int64_t frames, float* values) {
                if (frames != noise_frames) throw std::invalid_argument("noise has " + std::to_string(noise_frames) + " frames; the sentence needs " + std::to_string(frames));
                std::copy_n(noise, dim * static_cast<std::size_t>(frames), values);
            },
            forced.empty() ? nullptr : &forced);
        std::vector<float> audio = engine.decode(result.latents, result.frames, voice, language, prefix_values, prefix ? prefix_frames : 0);
        out = result.metadata;
        *out_json = copy_string(out.dump());
        if (out_latents) *out_latents = copy_floats(result.latents);
        if (out_latent_count) *out_latent_count = static_cast<int64_t>(result.latents.size());
        if (out_audio) *out_audio = copy_floats(audio);
        if (out_sample_count) *out_sample_count = static_cast<int64_t>(audio.size());
    });
}

void scyllasband_test_set_noise(ScyllasBandRuntime* runtime, ScyllasBandTestNoise noise, void* user_data) {
    if (runtime == nullptr) return;
    std::lock_guard<std::mutex> lock(runtime->mutex);
    runtime->test_noise = noise;
    runtime->test_noise_user = user_data;
}

}  // extern "C"

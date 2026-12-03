#include "scyllasband_engine.h"

#include "scyllasband_text.h"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <filesystem>
#include <future>
#include <iterator>
#include <random>
#include <set>
#include <tuple>
#include <limits>

namespace scyllasband {

const char* const kGraphContract = "scyllasband_measured_delivery_v2";

namespace {

const char* const kContractVersion = "1.0.0";
const char* const kDynamicContract = "scyllasband_preview_conditioning_v1";
const std::vector<std::string> kReferenceInputs = {"preview_identity", "preview_baseline",
    "preview_delta", "preview_mask", "preview_confidence", "preview_speaker"};
const std::vector<std::string> kDurationInputs = {"span_phone_ids", "span_segment_ids", "span_mask", "voice_id", "language_id",
                                                  "delivery_values", "delivery_present"};
const std::vector<std::string> kContextInputs = {"span_context_phone_ids", "span_context_segment_ids", "span_context_mask"};
const std::vector<std::string> kVectorInputs = {"noise", "time", "expanded_phone_ids", "voice_id", "language_id", "delivery_values",
                                                "delivery_present", "latent_mask", "span_context_hidden", "prefix_latents", "prefix_mask",
                                                "expanded_boundary_event_ids", "expanded_modifier_event_ids", "expanded_phone_phase",
                                                "expanded_phone_log_duration", "expanded_sentence_type_ids"};
const std::vector<std::string> kVocoderInputs = {"latents", "latent_mask", "voice_id", "language_id", "emotion_id"};
const std::vector<std::string> kRequiredAssets = {"phone_vocab", "voice_index", "language_index", "g2p_config", "g2p_tokenizer", "g2p_language_map"};

std::map<std::string, int64_t> load_index(const std::string& path) {
    std::map<std::string, int64_t> out;
    const Json rows = Json::parse_file(path);
    for (const Json& row : rows.elements()) out[row.get("id").str()] = row.get("index").integer();
    return out;
}

template <typename T>
std::vector<T> pad(const std::vector<T>& values, std::size_t width, T fill = T{}) {
    std::vector<T> out(width, fill);
    std::copy_n(values.begin(), std::min(values.size(), width), out.begin());
    return out;
}

TensorView view(DType type, std::vector<int64_t> shape, const void* data) { return TensorView{type, std::move(shape), data}; }

double elapsed_ms(std::chrono::steady_clock::time_point start) {
    return std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - start).count();
}

double round1(double value) { return std::nearbyint(value * 10.0) / 10.0; }

uint64_t splitmix64(uint64_t& state) {
    uint64_t z = (state += 0x9E3779B97F4A7C15ULL);
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
    return z ^ (z >> 31);
}

}  // namespace

void gaussian_noise(uint64_t seed, int64_t count, float temperature, float* out) {
    uint64_t s[4];
    uint64_t state = seed;
    for (uint64_t& word : s) word = splitmix64(state);
    auto next = [&s]() {
        auto rotl = [](uint64_t x, int k) { return (x << k) | (x >> (64 - k)); };
        const uint64_t result = rotl(s[1] * 5, 7) * 9, t = s[1] << 17;
        s[2] ^= s[0];
        s[3] ^= s[1];
        s[1] ^= s[2];
        s[0] ^= s[3];
        s[2] ^= t;
        s[3] = rotl(s[3], 45);
        return result;
    };
    auto uniform = [&]() { return (static_cast<double>(next() >> 11) + 1.0) * (1.0 / 9007199254740992.0); };  // (0, 1]
    const double two_pi = 6.283185307179586;
    for (int64_t i = 0; i < count; i += 2) {
        const double radius = std::sqrt(-2.0 * std::log(uniform())), angle = two_pi * uniform();
        out[i] = static_cast<float>(radius * std::cos(angle)) * temperature;
        if (i + 1 < count) out[i + 1] = static_cast<float>(radius * std::sin(angle)) * temperature;
    }
}

// ---------------------------------------------------------------------------------------------------------------
// Engine

Engine::Engine(const BackendOptions& options) : Engine(options, make_backend(options)) {}

Engine::Engine(const BackendOptions& options, std::unique_ptr<Backend> backend) : backend_(std::move(backend)), bundle_dir_(options.bundle_dir) {
    backend_->set_cancel_check([state = cancellation_]() noexcept { return state->cancelled(); });
    const std::filesystem::path manifest_path = std::filesystem::path(bundle_dir_) / "manifest.json";
    if (!std::filesystem::is_regular_file(manifest_path)) throw std::invalid_argument("No manifest.json in " + bundle_dir_);
    manifest_ = Json::parse_file(manifest_path.string());
    dynamic_conditioning_ = manifest_.get("controls").get("graph_input_contract").str() == kDynamicContract;
    validate();
    for (const auto& region : options.model_regions) {
        bool known = false;
        for (const auto& entry : manifest_.get("components").items()) {
            if (entry.second.get("artifacts").get(backend_->name()).get("path").str() == region.path) {
                known = true;
                break;
            }
        }
        if (!known) throw std::invalid_argument("Unknown model region: " + region.path);
    }
    const Json& assets = manifest_.get("assets");
    const Json& controls = manifest_.get("controls");
    auto asset = [&](const std::string& key) { return bundle_dir_ + "/" + assets.get(key).str(); };

    Json vocab = Json::parse_file(asset("phone_vocab"));
    const Json& token_to_id = vocab.has("token_to_id") ? vocab.get("token_to_id") : vocab;
    for (const auto& [token, id] : token_to_id.items()) {
        phone_to_id_[token] = static_cast<int>(id.integer());
        if (id.integer() >= static_cast<int64_t>(id_to_token_.size())) id_to_token_.resize(static_cast<std::size_t>(id.integer()) + 1);
        id_to_token_[static_cast<std::size_t>(id.integer())] = token;
    }
    voice_to_id_ = load_index(asset("voice_index"));
    language_to_id_ = load_index(asset("language_index"));
    bits_ = modifier_bits(phone_to_id_);

    const Json& span = controls.get("span_conditioning");
    span_width_ = static_cast<std::size_t>(span.get("context_max_phones").integer(512));
    context_phones_ = static_cast<std::size_t>(span.get("context_phones_each_side").integer(180));
    prefix_frames_ = static_cast<int>(controls.get("prefix_conditioning").get("max_frames").integer(96));
    decode_context_ = static_cast<int>(controls.get("decoding").get("context_frames").integer(48));
    latent_dim_ = static_cast<int>(manifest_.get("audio").get("latent_dim").integer(24));
    latent_hop_ = static_cast<int>(manifest_.get("audio").get("latent_hop_length").integer(512));
    sample_rate_ = static_cast<int>(manifest_.get("audio").get("sample_rate").integer(24000));
    default_steps_ = static_cast<int>(controls.get("steps").get("default").integer(4));
    default_sampler_ = controls.get("sampler").get("default").str("euler");
    for (const Json& b : controls.get("target_buckets").get("buckets").elements()) {
        buckets_.push_back(Bucket{b.get("latent_frames").integer(), b.get("vector_estimator").str(), b.get("vocoder").str(),
                                  b.get("vector_flow").str()});
    }
    std::sort(buckets_.begin(), buckets_.end(), [](const Bucket& a, const Bucket& b) { return a.frames < b.frames; });
    // v2 was trained on targets of 64 to 420 latent frames (about 1.4 to 9 seconds): shorter targets lose their prosody and
    // longer ones their intelligibility. A bundle can state its own as controls.chunking.min/max_target_frames.
    min_target_frames_ = controls.get("chunking").get("min_target_frames").integer(64);
    max_target_frames_ = controls.get("chunking").get("max_target_frames").integer(420);
    if (!buckets_.empty()) max_target_frames_ = std::min(max_target_frames_, buckets_.back().frames);
    // Optional (Apple bundles): fused flow graphs for one sampler and step count, and narrower G2P inputs.
    fused_sampler_ = controls.get("fused_flow").get("sampler").str();
    fused_steps_ = static_cast<int>(controls.get("fused_flow").get("steps").integer(0));
    for (const Json& b : controls.get("g2p_buckets").elements()) g2p_buckets_.emplace_back(b.get("text_tokens").integer(), b.get("component").str());
    std::sort(g2p_buckets_.begin(), g2p_buckets_.end());
    for (const Json& v : manifest_.get("voices").elements()) {
        Voice voice{v.get("id").str(), {}, v.get("default_language").str()};
        for (const Json& language : v.get("languages").elements()) voice.languages.push_back(language.str());
        voices_.push_back(std::move(voice));
    }
    g2p_ = std::make_unique<G2P>(bundle_dir_, manifest_, phone_to_id_, [this](const std::vector<int64_t>& ids, int64_t& symbols) {
        // Padding is masked, so the narrowest G2P graph that holds the text gives the same logits.
        int64_t length = static_cast<int64_t>(ids.size()), used = length;
        while (used > 1 && ids[static_cast<std::size_t>(used - 1)] == g2p_->text_pad()) --used;
        std::string component = "g2p";
        for (const auto& [tokens, name] : g2p_buckets_) {
            if (tokens >= used && tokens < length) {
                component = name;
                length = tokens;
                break;
            }
        }
        GraphOutput out = run(component, {view(DType::i64, {1, length}, ids.data())});
        symbols = out.shape.empty() ? 0 : out.shape.back();
        return std::move(out.values);
    });
}

Engine::~Engine() {
    graphs_.clear();
    g2p_.reset();
}

void Engine::validate() const {
    if (manifest_.get("contract_version").str() != kContractVersion) {
        throw std::invalid_argument("Bundle contract_version '" + manifest_.get("contract_version").str() + "' != '" + kContractVersion + "'");
    }
    const Json& controls = manifest_.get("controls");
    const bool dynamic = dynamic_conditioning();
    if (dynamic && (std::string(backend_->name()) != "litert" || backend_->accelerator() != "cpu"))
        throw std::invalid_argument("Preview conditioning requires CPU LiteRT");
    if (!dynamic && controls.get("graph_input_contract").str() != kGraphContract) {
        throw std::invalid_argument("Bundle graph contract '" + controls.get("graph_input_contract").str() +
                                    "' is not supported by this runtime (expected '" + kGraphContract + "'). Download the current model.");
    }
    const Json& assets = manifest_.get("assets");
    for (const std::string& key : kRequiredAssets) {
        const std::string rel = assets.get(key).str();
        if (rel.empty() || !std::filesystem::is_regular_file(std::filesystem::path(bundle_dir_) / rel)) {
            throw std::invalid_argument("Bundle asset '" + key + "' is missing (" + rel + ")");
        }
    }
    const Json& buckets = controls.get("target_buckets").get("buckets");
    if (buckets.size() == 0) throw std::invalid_argument("Bundle declares no latent-frame buckets");
    std::vector<std::pair<std::string, const std::vector<std::string>*>> expected = {
        {"g2p", nullptr}, {"duration_predictor", &kDurationInputs}, {"vector_context_encoder", &kContextInputs}};
    std::vector<std::string> flow_inputs;
    std::copy_if(kVectorInputs.begin(), kVectorInputs.end(), std::back_inserter(flow_inputs),
                 [](const std::string& input) { return input != "time"; });
    for (const Json& b : buckets.elements()) {
        expected.emplace_back(b.get("vector_estimator").str(), &kVectorInputs);
        expected.emplace_back(b.get("vocoder").str(), &kVocoderInputs);
        const std::string flow = b.get("vector_flow").str();
        if (!flow.empty()) expected.emplace_back(flow, &flow_inputs);
    }
    for (const Json& b : controls.get("g2p_buckets").elements()) {
        expected.emplace_back(b.get("component").str(), nullptr);
    }
    const Json& components = manifest_.get("components");
    const std::string backend = backend_->name();
    for (const auto& [name, inputs] : expected) {
        const Json& spec = components.get(name);
        if (spec.is_null()) throw std::invalid_argument("Bundle component '" + name + "' is missing");
        std::vector<std::string> declared;
        for (const Json& input : spec.get("inputs").elements()) declared.push_back(input.str());
        std::vector<std::string> want = inputs ? *inputs : std::vector<std::string>{"text"};
        if (dynamic) {
            if (inputs == &kDurationInputs || inputs == &kVectorInputs)
                want.insert(want.end(), kReferenceInputs.begin(), kReferenceInputs.end());
            else if (inputs == &kVocoderInputs)
                want.push_back("preview_speaker");
            else if (inputs == &flow_inputs)
                throw std::invalid_argument("Preview conditioning does not support fused flow");
        }
        if (declared != want) throw std::invalid_argument("Bundle component '" + name + "' inputs differ from the contract");
        const Json& artifact = spec.get("artifacts").get(backend);
        if (artifact.is_null()) {
            throw std::invalid_argument("Bundle component '" + name + "' has no " + backend + " artifact; this runtime was built for " + backend +
                                        " bundles");
        }
        const std::string path = artifact.get("path").str();
        if (path.empty() || (!backend_->has_model_region(path) &&
                             !std::filesystem::exists(std::filesystem::path(bundle_dir_) / path))) {  // Apple assets are directories
            throw std::invalid_argument("Bundle component '" + name + "' has no " + backend + " artifact at " + artifact.get("path").str());
        }
    }
    const Json& voices = manifest_.get("voices");
    if (voices.size() == 0) throw std::invalid_argument("Bundle voices must each declare their languages");
    for (const Json& v : voices.elements()) {
        if (v.get("languages").size() == 0) throw std::invalid_argument("Bundle voices must each declare their languages");
    }
}

std::string Engine::release() const { return manifest_.get("controls").get("delivery").get("release_id").str(); }

std::vector<int64_t> Engine::bucket_frames() const {
    std::vector<int64_t> out;
    for (const Bucket& b : buckets_) out.push_back(b.frames);
    return out;
}

const Voice& Engine::voice(const std::string& id) const {
    for (const Voice& v : voices_) {
        if (v.id == id) return v;
    }
    std::vector<std::string> names;
    for (const Voice& v : voices_) names.push_back(v.id);
    std::sort(names.begin(), names.end());
    std::string list;
    for (const std::string& name : names) list += (list.empty() ? "" : ", ") + name;
    throw std::invalid_argument("Unknown voice '" + id + "'; available: " + list);
}

std::string Engine::resolve_language(const std::string& voice_id, const std::string& language) const {
    const Voice& v = voice(voice_id);
    std::string value = unicode::encode(unicode::lower(unicode::strip(unicode::decode(language))));
    if (value.empty()) return v.default_language;
    std::replace(value.begin(), value.end(), '-', '_');
    if (value == "en" || value == "english") return v.default_language;
    if (std::find(v.languages.begin(), v.languages.end(), value) == v.languages.end()) {
        std::string list;
        for (const std::string& l : v.languages) list += (list.empty() ? "" : ", ") + l;
        throw std::invalid_argument("Voice '" + voice_id + "' supports " + list + "; got '" + language + "'");
    }
    return value;
}

int64_t Engine::voice_index(const std::string& voice) const {
    auto it = voice_to_id_.find(voice);
    if (it == voice_to_id_.end()) throw std::invalid_argument("Unknown voice '" + voice + "'");
    return it->second;
}

int64_t Engine::language_index(const std::string& language) const {
    auto it = language_to_id_.find(language);
    if (it == language_to_id_.end()) throw std::invalid_argument("Unknown language '" + language + "'");
    return it->second;
}

Phonemized Engine::phonemize(const std::string& text, const std::string& language) { return g2p_->phonemize(text, language); }

std::vector<int64_t> Engine::context_ids(const std::vector<std::string>& phones) const {
    std::vector<int64_t> out;
    for (const std::string& phone : phones) {
        if (phone != kSilencePhone) out.push_back(phone_to_id_.at(phone));
    }
    return out;
}

Graph& Engine::graph(const std::string& component) {
    std::lock_guard<std::mutex> lock(graphs_mutex_);
    std::unique_ptr<Graph>& slot = graphs_[component];
    if (!slot) {
        if (profiling_) {
            const auto start = std::chrono::steady_clock::now();
            slot = backend_->open(component, manifest_.get("components").get(component));
            const double ms = elapsed_ms(start);
            std::lock_guard<std::mutex> profile_lock(profile_mutex_);
            auto& entry = profile_[component];
            ++entry.opens;
            entry.open_ms += ms;
        } else slot = backend_->open(component, manifest_.get("components").get(component));
    }
    return *slot;
}

void Engine::check_cancelled() const {
    if (cancellation_->cancelled()) throw CancelledError();
}

GraphOutput Engine::run(const std::string& component, const std::vector<TensorView>& inputs,
                        const std::shared_ptr<BindingScope>& scope) {
    check_cancelled();
    std::vector<TensorView> augmented;
    const auto* actual = &inputs;
    if (dynamic_conditioning()) {
        if (!dynamic_values_) throw std::invalid_argument("Preview conditioning payload required");
        const auto& names = manifest_.get("components").get(component).get("inputs");
        if (names.size() > inputs.size()) {
            augmented = inputs;
            if (names.size() == inputs.size() + 6) {
                const bool duration = component == "duration_predictor";
                const float* p = dynamic_values_ + (duration ? 0 : 929);
                for (int n : {512,32,32,32,1,duration ? 320 : 640}) {
                    augmented.push_back(view(DType::f32, n == 1 ? std::vector<int64_t>{1} : std::vector<int64_t>{1,n}, p));
                    p += n;
                }
            } else if (names.size() == inputs.size() + 1) {
                augmented.push_back(view(DType::f32,{1,384},dynamic_values_ + 2178));
            } else throw std::invalid_argument("Unexpected preview signature");
            actual = &augmented;
        }
    }
    Graph& session = graph(component);
    check_cancelled();  // graph creation may be expensive
    if (!profiling_) {
        auto output = scope ? session.run_scoped(*actual, scope) : session.run(*actual);
        check_cancelled();
        return output;
    }
    const auto start = std::chrono::steady_clock::now();
    auto output = scope ? session.run_scoped(*actual, scope) : session.run(*actual);
    const double ms = elapsed_ms(start);
    {
        std::lock_guard<std::mutex> lock(profile_mutex_);
        auto& entry = profile_[component];
        ++entry.runs;
        entry.run_ms += ms;
    }
    check_cancelled();  // never emit cancelled output, even if the delegate cannot interrupt
    return output;
}

void Engine::prepare_graphs(const std::vector<std::string>& components) {
    if (components.empty()) throw std::invalid_argument("Select at least one graph");
    std::set<std::string> unique;
    for (const auto& name : components) {
        if (!manifest_.get("components").has(name) || !unique.insert(name).second)
            throw std::invalid_argument("Unknown or duplicate graph component: " + name);
    }
    for (const auto& name : components) {
        check_cancelled();
        (void)graph(name);
        check_cancelled();
    }
}

void Engine::set_profiling(bool enabled) {
    std::lock_guard<std::mutex> lock(profile_mutex_);
    profile_.clear();
    profiling_ = enabled;
}

Json Engine::profile_snapshot() {
    std::lock_guard<std::mutex> lock(profile_mutex_);
    Json components{Json::Object{}};
    for (const auto& [name, entry] : profile_) {
        Json row{Json::Object{}};
        row.set("opens", Json(entry.opens));
        row.set("runs", Json(entry.runs));
        row.set("open_ms", Json(entry.open_ms));
        row.set("run_ms", Json(entry.run_ms));
        components.set(name, std::move(row));
    }
    Json result{Json::Object{}};
    result.set("enabled", Json(profiling_));
    result.set("components", std::move(components));
    return result;
}

const Engine::Bucket& Engine::bucket(int64_t frames) const {
    for (const Bucket& b : buckets_) {
        if (b.frames >= frames) return b;
    }
    throw OverlongError("Predicted " + std::to_string(frames) + " latent frames, but this bundle supports at most " +
                        std::to_string(buckets_.back().frames) + ". Split the text into shorter sentences.");
}

std::vector<int> Engine::durations(const Sentence& sentence, int64_t voice, int64_t language, const DeliveryTensors& delivery, double speed, double punctuation_pause_ms) {
    std::vector<int64_t> target;
    for (const std::string& phone : sentence.phones) target.push_back(phone_to_id_.at(phone));
    if (target.size() > span_width_) {
        throw OverlongError("Sentence has " + std::to_string(target.size()) + " phones, but this bundle supports at most " +
                            std::to_string(span_width_) + ".");
    }
    std::vector<int64_t> before(sentence.before_ids.end() - static_cast<std::ptrdiff_t>(std::min(sentence.before_ids.size(), context_phones_)),
                                sentence.before_ids.end());
    std::vector<int64_t> after(sentence.after_ids.begin(), sentence.after_ids.begin() + static_cast<std::ptrdiff_t>(std::min(sentence.after_ids.size(), context_phones_)));
    auto [span, segments] = balanced_context(before, target, after, span_width_);
    const int64_t width = static_cast<int64_t>(span_width_);
    std::vector<int64_t> ids = pad(span, span_width_), segs = pad(segments, span_width_);
    std::vector<uint8_t> mask = pad(std::vector<uint8_t>(span.size(), 1), span_width_);
    int64_t voice_id = voice, language_id = language;
    GraphOutput frames = run("duration_predictor", {view(DType::i64, {1, width}, ids.data()), view(DType::i64, {1, width}, segs.data()),
                                                    view(DType::b8, {1, width}, mask.data()), view(DType::i64, {1}, &voice_id),
                                                    view(DType::i64, {1}, &language_id), view(DType::f32, {1, 5}, delivery.values),
                                                    view(DType::b8, {1, 5}, delivery.present)});
    std::size_t offset = static_cast<std::size_t>(std::count(segments.begin(), segments.end(), int64_t{0}));
    std::vector<float> values(frames.values.begin() + static_cast<std::ptrdiff_t>(offset),
                              frames.values.begin() + static_cast<std::ptrdiff_t>(offset + target.size()));
    return enforce_punctuation_pause_floor(sentence.phones, frames_to_durations(values, sentence.phones, 1.0 / speed),
                                          punctuation_pause_ms, speed, sample_rate_, latent_hop_);
}

SentenceResult Engine::synthesize_sentence(const Sentence& sentence, const std::string& voice, const std::string& language,
                                           const DeliveryTensors& delivery, const std::vector<float>& prefix, int64_t prefix_frames, int steps,
                                           const std::string& sampler, double speed, const NoiseFn& noise, const std::vector<int>* forced_durations) {
    int64_t voice_id = voice_index(voice), language_id = language_index(language);
    std::vector<int> durations = forced_durations ? *forced_durations : this->durations(sentence, voice_id, language_id, delivery, speed);
    if (durations.size() != sentence.phones.size()) throw std::invalid_argument("Durations must match the phones");
    int64_t length = 0;
    for (int frames : durations) length += frames;
    if (length <= 0) throw std::invalid_argument("Predicted zero latent frames; cannot synthesize");
    const Bucket& chosen = bucket(length);
    const int64_t frames = chosen.frames;
    const std::size_t F = static_cast<std::size_t>(frames), D = static_cast<std::size_t>(latent_dim_), P = static_cast<std::size_t>(prefix_frames_);

    std::vector<int64_t> target;
    for (const std::string& phone : sentence.phones) target.push_back(phone_to_id_.at(phone));
    std::vector<int64_t> after(sentence.after_ids.begin(), sentence.after_ids.begin() + static_cast<std::ptrdiff_t>(std::min(sentence.after_ids.size(), context_phones_)));
    std::vector<int64_t> before(sentence.before_ids.end() - static_cast<std::ptrdiff_t>(std::min(sentence.before_ids.size(), context_phones_)),
                                sentence.before_ids.end());
    std::vector<std::string> following;
    for (int64_t id : after) following.push_back(id_to_token_.at(static_cast<std::size_t>(id)));
    FrameEvents events = frame_events(sentence.phones, durations, sentence.word_starts, following, phone_to_id_, bits_);

    auto [span, segments] = balanced_context(before, target, after, span_width_);
    const int64_t width = static_cast<int64_t>(span_width_);
    std::vector<int64_t> span_ids = pad(span, span_width_), span_segs = pad(segments, span_width_);
    std::vector<uint8_t> span_mask = pad(std::vector<uint8_t>(span.size(), 1), span_width_);
    GraphOutput hidden = run("vector_context_encoder", {view(DType::i64, {1, width}, span_ids.data()), view(DType::i64, {1, width}, span_segs.data()),
                                                        view(DType::b8, {1, width}, span_mask.data())});

    std::vector<float> prefix_latents(D * P, 0.0f);
    std::vector<uint8_t> prefix_mask(P, 0);
    const std::size_t kept = static_cast<std::size_t>(std::min<int64_t>(prefix_frames, prefix_frames_));
    for (std::size_t d = 0; d < D && kept; ++d) {
        for (std::size_t t = 0; t < kept; ++t) {
            prefix_latents[d * P + (P - kept) + t] = prefix[d * static_cast<std::size_t>(prefix_frames) + (static_cast<std::size_t>(prefix_frames) - kept) + t];
        }
    }
    for (std::size_t t = P - kept; t < P; ++t) prefix_mask[t] = 1;

    std::vector<uint8_t> latent_mask(F, 0);
    std::fill_n(latent_mask.begin(), static_cast<std::size_t>(length), uint8_t{1});
    std::vector<int64_t> expanded;
    for (std::size_t i = 0; i < target.size(); ++i) expanded.insert(expanded.end(), static_cast<std::size_t>(durations[i]), target[i]);
    expanded = pad(expanded, F);
    std::vector<int64_t> boundary = pad(events.boundary, F), modifier = pad(events.modifier, F), sentence_type = pad(events.sentence, F);
    std::vector<float> phase = pad(events.phase, F), log_duration = pad(events.log_duration, F);

    std::vector<float> x(D * F, 0.0f), noise_values(D * static_cast<std::size_t>(length));
    noise(length, noise_values.data());
    for (std::size_t d = 0; d < D; ++d) {
        std::copy_n(noise_values.begin() + static_cast<std::ptrdiff_t>(d * static_cast<std::size_t>(length)), static_cast<std::size_t>(length),
                    x.begin() + static_cast<std::ptrdiff_t>(d * F));
    }
    float time_value = 0.0f;
    std::vector<float> probe(D * F);
    const auto scope = std::make_shared<BindingScope>(2);
    std::vector<TensorView> estimator_inputs =
                   {view(DType::f32, {1, latent_dim_, frames}, x.data()), view(DType::f32, {1}, &time_value),
                    view(DType::i64, {1, frames}, expanded.data()), view(DType::i64, {1}, &voice_id), view(DType::i64, {1}, &language_id),
                    view(DType::f32, {1, 5}, delivery.values), view(DType::b8, {1, 5}, delivery.present), view(DType::b8, {1, frames}, latent_mask.data()),
                    view(DType::f32, hidden.shape, hidden.values.data()), view(DType::f32, {1, latent_dim_, prefix_frames_}, prefix_latents.data()),
                    view(DType::b8, {1, prefix_frames_}, prefix_mask.data()), view(DType::i64, {1, frames}, boundary.data()),
                    view(DType::i64, {1, frames}, modifier.data()), view(DType::f32, {1, frames}, phase.data()),
                    view(DType::f32, {1, frames}, log_duration.data()), view(DType::i64, {1, frames}, sentence_type.data())};
    auto velocity = [&](const std::vector<float>& state, float time) {
        time_value = time;
        estimator_inputs[0].data = state.data();
        return run(chosen.vector_estimator, estimator_inputs, scope).values;
    };
    const bool fused = !chosen.vector_flow.empty() && sampler == fused_sampler_ && steps == fused_steps_;
    if (fused) {
        x = run(chosen.vector_flow,
                {view(DType::f32, {1, latent_dim_, frames}, x.data()), view(DType::i64, {1, frames}, expanded.data()), view(DType::i64, {1}, &voice_id),
                 view(DType::i64, {1}, &language_id), view(DType::f32, {1, 5}, delivery.values), view(DType::b8, {1, 5}, delivery.present),
                 view(DType::b8, {1, frames}, latent_mask.data()), view(DType::f32, hidden.shape, hidden.values.data()),
                 view(DType::f32, {1, latent_dim_, prefix_frames_}, prefix_latents.data()), view(DType::b8, {1, prefix_frames_}, prefix_mask.data()),
                 view(DType::i64, {1, frames}, boundary.data()), view(DType::i64, {1, frames}, modifier.data()), view(DType::f32, {1, frames}, phase.data()),
                 view(DType::f32, {1, frames}, log_duration.data()), view(DType::i64, {1, frames}, sentence_type.data())})
                .values;
    }
    const float dt = 1.0f / static_cast<float>(steps);
    auto stage = [&](const std::vector<float>& source, const std::vector<float>& slope, float amount) -> const std::vector<float>& {
        for (std::size_t i = 0; i < source.size(); ++i) {
            const std::size_t frame = i % F;
            probe[i] = (source[i] + slope[i] * amount) * static_cast<float>(latent_mask[frame]);
        }
        return probe;
    };
    for (int step = 0; step < (fused ? 0 : steps); ++step) {
        const float t = static_cast<float>(static_cast<double>(step) / steps);
        std::vector<float> k1 = velocity(x, t);
        if (sampler == "heun") {
            std::vector<float> k2 = velocity(stage(x, k1, dt), t + dt);
            for (std::size_t i = 0; i < x.size(); ++i) x[i] += (k1[i] + k2[i]) * (dt * 0.5f);
        } else if (sampler == "midpoint") {
            std::vector<float> k2 = velocity(stage(x, k1, dt * 0.5f), t + dt * 0.5f);
            for (std::size_t i = 0; i < x.size(); ++i) x[i] += k2[i] * dt;
        } else if (sampler == "rk4") {
            std::vector<float> k2 = velocity(stage(x, k1, dt * 0.5f), t + dt * 0.5f);
            std::vector<float> k3 = velocity(stage(x, k2, dt * 0.5f), t + dt * 0.5f);
            std::vector<float> k4 = velocity(stage(x, k3, dt), t + dt);
            for (std::size_t i = 0; i < x.size(); ++i) x[i] +=
                (k1[i] + 2.0f * k2[i] + 2.0f * k3[i] + k4[i]) * (dt / 6.0f);
        } else {
            for (std::size_t i = 0; i < x.size(); ++i) x[i] += k1[i] * dt;
        }
        for (std::size_t i = 0; i < x.size(); ++i) x[i] *= static_cast<float>(latent_mask[i % F]);
    }

    SentenceResult result;
    result.frames = length;
    result.bucket = frames;
    result.durations = durations;
    result.latents.resize(D * static_cast<std::size_t>(length));
    for (std::size_t d = 0; d < D; ++d) {
        std::copy_n(x.begin() + static_cast<std::ptrdiff_t>(d * F), static_cast<std::size_t>(length),
                    result.latents.begin() + static_cast<std::ptrdiff_t>(d * static_cast<std::size_t>(length)));
    }
    Json metadata{Json::Object{}};
    metadata.set("phones", Json::array_of(sentence.phones));
    metadata.set("durations", Json::array_of(durations));
    metadata.set("latent_frames", Json(length));
    metadata.set("bucket", Json(frames));
    metadata.set("steps", Json(steps));
    metadata.set("sampler", Json(sampler));
    metadata.set("fused_flow", Json(fused));
    metadata.set("prefix_frames", Json(static_cast<int64_t>(kept)));
    metadata.set("context_before", Json(std::min(sentence.before_ids.size(), context_phones_)));
    metadata.set("context_after", Json(std::min(sentence.after_ids.size(), context_phones_)));
    result.metadata = std::move(metadata);
    return result;
}

std::vector<float> Engine::decode(const std::vector<float>& latents, int64_t frames, const std::string& voice, const std::string& language,
                                  const std::vector<float>& left, int64_t left_frames) {
    const int64_t max_frames = buckets_.back().frames;
    // Up to decode_context frames of left context, and one spare frame: the vocoder returns frames * hop - hop / 2 samples.
    int64_t context = std::min<int64_t>(left_frames, decode_context_);
    context = std::max<int64_t>(0, std::min(context, max_frames - 1 - frames));
    const int64_t joined = context + frames;
    const Bucket& chosen = bucket(std::min(joined + 1, max_frames));
    const std::size_t F = static_cast<std::size_t>(chosen.frames), D = static_cast<std::size_t>(latent_dim_);
    std::vector<float> padded(D * F, 0.0f);
    for (std::size_t d = 0; d < D; ++d) {
        for (int64_t t = 0; t < context; ++t) {
            padded[d * F + static_cast<std::size_t>(t)] = left[d * static_cast<std::size_t>(left_frames) + static_cast<std::size_t>(left_frames - context + t)];
        }
        std::copy_n(latents.begin() + static_cast<std::ptrdiff_t>(d * static_cast<std::size_t>(frames)), static_cast<std::size_t>(frames),
                    padded.begin() + static_cast<std::ptrdiff_t>(d * F + static_cast<std::size_t>(context)));
    }
    std::vector<uint8_t> mask(F, 0);
    std::fill_n(mask.begin(), static_cast<std::size_t>(joined), uint8_t{1});
    int64_t voice_id = voice_index(voice), language_id = language_index(language), emotion_id = 0;
    GraphOutput audio = run(chosen.vocoder, {view(DType::f32, {1, latent_dim_, chosen.frames}, padded.data()), view(DType::b8, {1, chosen.frames}, mask.data()),
                                             view(DType::i64, {1}, &voice_id), view(DType::i64, {1}, &language_id), view(DType::i64, {1}, &emotion_id)});
    const std::size_t start = static_cast<std::size_t>(context * latent_hop_), count = static_cast<std::size_t>(frames * latent_hop_);
    std::vector<float> out(count, 0.0f);
    for (std::size_t i = 0; i < count && start + i < audio.values.size(); ++i) out[i] = std::clamp(audio.values[start + i], -1.0f, 1.0f);
    return out;
}

// ---------------------------------------------------------------------------------------------------------------
// Planning and streaming

Json PlanChunk::to_json() const {
    Json out{Json::Object{}};
    out.set("chunk_id", Json(chunk_id));
    out.set("index", Json(index));
    out.set("record_index", Json(record_index));
    out.set("chain_id", Json(chain_id));
    out.set("voice", Json(voice));
    out.set("language", Json(language));
    out.set("delivery", delivery.to_json());
    out.set("text", Json(text));
    out.set("source_text", Json(source_text));
    out.set("paragraph_end", Json(paragraph_end));
    out.set("expand_delivery_range", Json(delivery.expanded_range));
    return out;
}

Json Plan::to_json() const {
    Json out{Json::Object{}};
    out.set("source_kind", Json("text"));
    Json::Array items;
    std::set<std::string> chains;
    for (const PlanChunk& chunk : chunks) {
        items.push_back(chunk.to_json());
        chains.insert(chunk.chain_id);
    }
    out.set("chunks", Json(std::move(items)));
    out.set("chains", Json(chains.size()));
    return out;
}

Plan plan_records(Engine& engine, const std::vector<SpeechRecord>& records, bool normalize) {
    if (records.size() > static_cast<std::size_t>(std::numeric_limits<int>::max()))
        throw std::invalid_argument("Too many records");
    Plan plan;
    std::optional<std::tuple<std::string, std::string, std::string>> chain_key;
    int chain_serial = 0;
    for (std::size_t r = 0; r < records.size(); ++r) {
        const auto& record = records[r];
        const std::string voice = unicode::encode(unicode::strip(unicode::decode(record.voice)));
        if (voice.empty()) throw std::invalid_argument("Record " + std::to_string(r + 1) + " has no voice");
        const std::string language = engine.resolve_language(voice, record.language);
        const Delivery delivery = Delivery::parse(record.delivery ? record.delivery->c_str() : nullptr);
        const auto key = std::make_tuple(voice, language, delivery.spec());
        if (chain_key != key) {
            chain_key = key;
            ++chain_serial;
        }
        char chain_id[32];
        std::snprintf(chain_id, sizeof(chain_id), "chain_%03d", chain_serial);
        const auto paragraphs = split_paragraphs(unicode::decode(record.text));
        for (std::size_t p = 0; p < paragraphs.size(); ++p) {
            const std::string paragraph = unicode::encode(paragraphs[p]);
            const Text spoken = normalize ? unicode::decode(normalize_spoken_text(paragraph, language)) : paragraphs[p];
            const auto sentences = split_sentences(spoken);
            for (std::size_t j = 0; j < sentences.size(); ++j) {
                if (plan.chunks.size() >= static_cast<std::size_t>(std::numeric_limits<int>::max()))
                    throw std::invalid_argument("Too many sentences");
                PlanChunk chunk;
                chunk.index = static_cast<int>(plan.chunks.size());
                chunk.record_index = static_cast<int>(r);
                char chunk_id[32];
                std::snprintf(chunk_id, sizeof(chunk_id), "chunk_%04d", chunk.index + 1);
                chunk.chunk_id = chunk_id;
                chunk.chain_id = chain_id;
                chunk.voice = voice;
                chunk.language = language;
                chunk.delivery = delivery;
                chunk.text = unicode::encode(sentences[j]);
                chunk.source_text = unicode::encode(unicode::strip(paragraphs[p]));
                chunk.paragraph_end = j == sentences.size() - 1 && p < paragraphs.size() - 1;
                plan.chunks.push_back(std::move(chunk));
            }
        }
    }
    return plan;
}

std::vector<SpeechRecord> parse_group_records(const SpeechRecord& defaults) {
    // Python splitlines semantics, including CRLF and Unicode line separators.
    const Text text = unicode::decode(defaults.text);
    auto newline = [](char32_t c) {
        return c == U'\n' || c == U'\r' || c == U'\v' || c == U'\f' ||
               c == 0x1c || c == 0x1d || c == 0x1e || c == 0x85 || c == 0x2028 || c == 0x2029;
    };
    // Match the reference's ASCII tag alphabet with a linear scan; unlike
    // recursive regex engines it also handles arbitrarily long labels safely.
    auto tag_char = [](unsigned char c) {
        return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
               (c >= '0' && c <= '9') || c == '-' || c == '_' ||
               c == '.' || c == ',' || c == ':' || c == '=';
    };
    static const std::set<std::string> languages{"en", "en_us", "en_gb", "es", "it", "de", "fr", "vi"};
    std::vector<SpeechRecord> rows;
    std::size_t from = 0;
    int line_number = 0;
    while (from < text.size()) {
        std::size_t end = from;
        while (end < text.size() && !newline(text[end])) ++end;
        const auto line = unicode::encode(unicode::strip(text.substr(from, end - from)));
        from = end + 1;
        if (end < text.size() && text[end] == U'\r' && from < text.size() && text[from] == U'\n') ++from;
        ++line_number;
        if (line.empty()) continue;
        SpeechRecord active{"", defaults.voice, defaults.language, defaults.delivery};
        auto append = [&](std::string piece) {
            piece = unicode::encode(unicode::strip(unicode::decode(piece)));
            if (piece.empty()) return;
            if (active.voice.empty()) throw std::invalid_argument("Group-speak line " + std::to_string(line_number) +
                                                                  " needs a [voice] label or voice default");
            rows.push_back({std::move(piece), active.voice, active.language, active.delivery});
        };
        std::size_t position = 0, search = 0;
        while (true) {
            const auto start = line.find('[', search);
            if (start == std::string::npos) break;
            auto close = start + 1;
            while (close < line.size() && tag_char(line[close])) ++close;
            if (close == start + 1 || close == line.size() || line[close] != ']') {
                search = close;
                continue;
            }
            append(line.substr(position, start - position));
            const std::string label = line.substr(start + 1, close - start - 1);
            const auto colon = label.find(':');
            if (colon != std::string::npos) {
                const auto second = label.find(':', colon + 1);
                const auto voice = label.substr(0, colon);
                const auto language = label.substr(colon + 1, second == std::string::npos ? second : second - colon - 1);
                if (!voice.empty()) active.voice = voice;
                if (!language.empty()) active.language = language;
                if (second != std::string::npos && second + 1 < label.size())
                    active.delivery = Delivery::parse(label.substr(second + 1).c_str()).spec();
            } else if (languages.count(label)) {
                active.language = label;
            } else {
                active.voice = label;
            }
            position = search = close + 1;
        }
        append(line.substr(position));
    }
    return rows;
}

Plan plan_text(Engine& engine, const SynthesisOptions& options) {
    return plan_records(engine, {{options.text, options.voice, options.language,
        options.has_delivery ? std::optional<std::string>(options.delivery_spec) : std::nullopt}}, options.normalize);
}

namespace {

const std::set<std::string> kSentenceEnd = {"<end_stmt>", "<end_question>", "<end_exclaim>", "<ellipsis>"};
const std::set<std::string> kClausePause = {"<pause_comma>", "<pause_semicolon>", "<pause_colon>", "<pause_dash>"};
constexpr std::size_t kWindowPhones = 200;      // phones measured ahead to choose a target's end; past the trained maximum at any speed
constexpr std::size_t kFirstWindowPhones = 48;  // the first target looks only this far ahead at first, so little text is phonemized early
constexpr double kFillShare = 0.5;              // a later target prefers a sentence end in the upper half of the trained range

int64_t total_frames(const std::vector<int>& durations) {
    int64_t frames = 0;
    for (int value : durations) frames += value;
    return frames;
}

// Alignment words carry G2P positions and optional source labels. Never
// assign a text label by proportional interpolation when the counts differ.
struct AlignmentWord {
    std::size_t phone_start;
    int record_index;
    std::string sentence_id;
    std::optional<std::string> text;
};

int vrm_code(const std::string& phone) {
    // Match the existing Python VRM-1 vowel layer (not a full facial rig).
    const auto value = unicode::decode(phone);
    if (value.size() == 1) {
        const char32_t c = value.front();
        if (std::u32string_view(U"aæɐɑɒʌ").find(c) != std::u32string_view::npos) return 1;
        if (std::u32string_view(U"ɪɛəɚɜᵻ").find(c) != std::u32string_view::npos) return 2;
        if (std::u32string_view(U"uʊɯ").find(c) != std::u32string_view::npos) return 3;
        if (std::u32string_view(U"ieyøœ").find(c) != std::u32string_view::npos) return 4;
        if (std::u32string_view(U"oɔ").find(c) != std::u32string_view::npos) return 5;
        if (std::u32string_view(U"bcdfhjklmnprstvwxyzçðŋɗɟɡɣɲɹɾʁʃʎʐʒʔʝβθ124567ˈˌː̩̪̃ʲ").find(c) != std::u32string_view::npos) return 0;
    }
    if (phone == "<sil>" || phone == "<pad>" || phone == "<unk>" || phone == "<ellipsis>" ||
        phone.rfind("<pause_", 0) == 0 || phone.rfind("<end_", 0) == 0) return 0;
    return -1;
}

// OVR channel order follows Meta's 15-viseme interface. Extended IPA
// categories are local heuristic choices; acoustic tone tokens are neutral.
int ovr_code(const std::string& phone) {
    if (vrm_code(phone) < 0) return -1;
    const auto value = unicode::decode(phone);
    if (value.size() != 1) return 0;
    static constexpr std::u32string_view classes[] = {
        U"hʔ124567ˈˌː̩̪̃ʲ", U"pbm", U"fvβ", U"θð", U"tdɗɾ", U"kgɡŋcɟxɣ",
        U"ʃʒçʐʝ", U"sz", U"nlɲʎ", U"rɹʁɚɜ", U"aɐɑɒʌə", U"æɛeœ",
        U"iɪjᵻ", U"oɔø", U"uʊɯwy"
    };
    for (int i = 0; i < 15; ++i)
        if (classes[i].find(value.front()) != std::u32string_view::npos) return i;
    return -1;
}

// Ordered pose vectors. ARKit and Live2D weights are deliberately simple
// local presets, not facial capture predictions. Every event is a full
// replacement vector so consumers never accidentally retain stale weights.
struct MouthTrack {
    std::vector<std::string> channels;
    Json::Array events;
    std::vector<double> previous;
    bool valid = true;

    void append(int64_t end, std::vector<double> values) {
        if (!events.empty() && values == previous) {
            events.back() = Json(Json::Array{Json(end), Json::array_of(values)});
        } else {
            events.emplace_back(Json::Array{Json(end), Json::array_of(values)});
            previous = std::move(values);
        }
    }
    Json finish() {
        if (!valid) return Json();
        Json out{Json::Object{}};
        out.set("channels", Json::array_of(channels));
        out.set("events", Json(std::move(events)));
        return out;
    }
};

std::vector<double> arkit_pose(int code) {
    // jawOpen, mouthClose, mouthFunnel, mouthPucker, stretch L/R,
    // press L/R, mouthRollLower. Symmetric mouth-only controls.
    static constexpr int poses[15][9] = {
        {0,0,0,0,0,0,0,0,0}, {6,65,0,0,0,0,70,70,0}, {12,0,0,0,12,12,0,0,70},
        {18,0,0,0,18,18,0,0,0}, {20,0,0,0,10,10,0,0,0}, {28,0,0,0,0,0,0,0,0},
        {24,0,38,20,0,0,0,0,0}, {12,0,0,0,38,38,0,0,0}, {22,0,0,0,10,10,0,0,0},
        {24,0,22,18,0,0,0,0,0}, {82,0,0,0,4,4,0,0,0}, {48,0,0,0,55,55,0,0,0},
        {26,0,0,0,65,65,0,0,0}, {58,0,78,18,0,0,0,0,0}, {24,0,38,82,0,0,0,0,0}
    };
    std::vector<double> out;
    for (int value : poses[code]) out.push_back(value / 100.0);
    return out;
}

std::vector<double> live2d_pose(int code) {
    // Mouth opening and mouth form; negative form approximates rounding
    // on a conventionally rigged model, not a universal Cubism geometry.
    static constexpr int poses[15][2] = {
        {0,0}, {0,0}, {10,15}, {20,15}, {20,10}, {30,0},
        {25,-25}, {12,40}, {22,10}, {25,-20}, {85,0},
        {50,55}, {28,70}, {60,-65}, {28,-85}
    };
    return {poses[code][0]/100.0, poses[code][1]/100.0};
}

Json build_alignment(const std::vector<std::string>& phones, const std::vector<int>& durations,
                     const std::vector<AlignmentWord>& words, int hop, int64_t start, int64_t pause, int64_t end, uint32_t profiles) {
    if (phones.size() != durations.size() || hop <= 0 || pause < 0 || end < start || pause > end - start)
        throw std::logic_error("Invalid alignment timing");
    std::vector<int64_t> offsets{start + pause};
    Json::Array phone_intervals, word_intervals, visemes;
    int last_code = -1;
    bool supported = true;
    MouthTrack ovr{{"sil","PP","FF","TH","DD","kk","CH","SS","nn","RR","aa","E","ih","oh","ou"}};
    MouthTrack arkit{{"jawOpen","mouthClose","mouthFunnel","mouthPucker","mouthStretchLeft","mouthStretchRight",
                       "mouthPressLeft","mouthPressRight","mouthRollLower"}};
    MouthTrack live2d{{"ParamMouthOpenY","ParamMouthForm"}};
    auto emit_profiles = [&](int64_t to, int code) {
        if (!profiles) return;
        if (code < 0) { ovr.valid = arkit.valid = live2d.valid = false; return; }
        if (profiles & 1) {
            std::vector<double> values(15, 0);
            values[static_cast<std::size_t>(code)] = 1;
            ovr.append(to, std::move(values));
        }
        if (profiles & 2) arkit.append(to, arkit_pose(code));
        if (profiles & 4) live2d.append(to, live2d_pose(code));
    };
    auto emit_viseme = [&](int64_t to, int code) {
        if (code < 0) { supported = false; return; }
        if (last_code == code) visemes.back() = Json(Json::Array{Json(to), Json(code)});
        else visemes.emplace_back(Json::Array{Json(to), Json(code)});
        last_code = code;
    };
    if (pause) { emit_viseme(start + pause, 0); emit_profiles(start + pause, 0); }
    for (std::size_t i = 0; i < phones.size(); ++i) {
        const auto from = offsets.back();
        if (durations[i] < 0 || static_cast<int64_t>(durations[i]) > (end - from) / hop)
            throw std::logic_error("Phone durations exceed decoded audio");
        const auto to = from + static_cast<int64_t>(durations[i]) * hop;
        offsets.push_back(to);
        phone_intervals.emplace_back(Json::Array{Json(from), Json(to)});
        const int code = vrm_code(phones[i]);
        if (code < 0 || (is_non_acoustic_modifier(phones[i]) && durations[i] != 0)) supported = false;
        if (to > from) emit_viseme(to, code);
        if (profiles) {
            const int pose = ovr_code(phones[i]);
            if (pose < 0 || (is_non_acoustic_modifier(phones[i]) && durations[i] != 0))
                ovr.valid = arkit.valid = live2d.valid = false;
            if (to > from) emit_profiles(to, pose);
        }
    }
    if (offsets.back() != end) throw std::logic_error("Phone durations do not cover decoded audio");
    for (std::size_t i = 0; i < words.size(); ++i) {
        const auto first = words[i].phone_start;
        auto last = i + 1 < words.size() ? words[i + 1].phone_start : phones.size();
        if (first >= last || last > phones.size()) throw std::logic_error("Invalid G2P word positions");
        while (last > first && (phones[last - 1] == kSilencePhone || is_punctuation_phone(phones[last - 1]))) --last;
        if (last == first) continue;
        Json word{Json::Object{}};
        word.set("phone_start", Json(first));
        word.set("phone_end", Json(last));
        word.set("sample_start", Json(offsets[first]));
        word.set("sample_end", Json(offsets[last]));
        word.set("record_index", Json(words[i].record_index));
        word.set("sentence_id", Json(words[i].sentence_id));
        word.set("text", words[i].text ? Json(*words[i].text) : Json());
        word_intervals.push_back(std::move(word));
    }
    Json result{Json::Object{}};
    result.set("version", Json(1));
    result.set("hop", Json(hop));
    result.set("phones", Json(std::move(phone_intervals)));
    result.set("words", Json(std::move(word_intervals)));
    result.set("vrm1", supported ? Json(std::move(visemes)) : Json());
    if (profiles & 1) result.set("ovr", ovr.finish());
    if (profiles & 2) result.set("arkit", arkit.finish());
    if (profiles & 4) result.set("live2d", live2d.finish());
    return result;
}

// One plan sentence in its chain's phone stream.
struct Piece {
    const PlanChunk* chunk;
    std::size_t start, end;                // stream positions of its leading and trailing silences
    std::vector<std::size_t> word_phones;  // stream position of each word's first phone
    int parts = 0;                         // targets that took part of the sentence so far
};

// One chain's sentences joined as connected text (one shared silence between sentences), phonemized only as far as the
// targets and their context need. `cuts` maps the silences that can end a target to their kind.
class ChainStream {
public:
    ChainStream(Engine& engine, std::vector<const PlanChunk*> chunks) : engine_(engine), chunks_(std::move(chunks)) {}

    const PlanChunk& front() const { return *chunks_.front(); }
    const std::vector<std::string>& phones() const { return phones_; }
    const std::map<std::size_t, TargetCut>& cuts() const { return cuts_; }
    bool complete() const { return pieces_.size() == chunks_.size(); }

    void extend(std::size_t length) {
        while (phones_.size() < length && !complete()) append(*chunks_[pieces_.size()]);
    }

    // Phonemizes until the context budget of phones (silences excluded) follows `end`, or the chain is complete.
    void extend_context(std::size_t end) {
        while (!complete() && spoken_after(end) < engine_.context_phones()) append(*chunks_[pieces_.size()]);
    }

    bool at_end(std::size_t index) {
        extend(index + 2);
        return complete() && index + 1 == phones_.size();
    }

    // The target [start, end] (silence to silence) with its context.
    Sentence sentence(std::size_t start, std::size_t end) {
        const std::size_t reach = engine_.context_phones();
        extend_context(end);
        std::size_t first_word = start;
        while (first_word <= end && phones_[first_word] == kSilencePhone) ++first_word;
        Sentence out;
        out.phones.assign(phones_.begin() + static_cast<std::ptrdiff_t>(start), phones_.begin() + static_cast<std::ptrdiff_t>(end + 1));
        for (std::size_t word : word_starts_) {
            if (start < word && word <= end && word != first_word) out.word_starts.push_back(static_cast<int>(word - start));
        }
        out.before_ids = engine_.context_ids(slice(start > 3 * reach ? start - 3 * reach : 0, start));
        if (out.before_ids.size() > reach) out.before_ids.erase(out.before_ids.begin(), out.before_ids.end() - static_cast<std::ptrdiff_t>(reach));
        out.after_ids = engine_.context_ids(slice(end + 1, end + 1 + 3 * reach));
        if (out.after_ids.size() > reach) out.after_ids.resize(reach);
        return out;
    }

    // A plan chunk describing the target: its sentences' ids and text (part of a sentence gets `id.n`).
    PlanChunk target_chunk(std::size_t start, std::size_t end, std::vector<AlignmentWord>* alignment = nullptr) {
        std::vector<std::string> labels, texts;
        const Piece* last = nullptr;
        for (Piece& piece : pieces_) {
            if (piece.start >= end || piece.end <= start) continue;
            last = &piece;
            std::vector<std::size_t> inside;
            for (std::size_t i = 0; i < piece.word_phones.size(); ++i) {
                if (start < piece.word_phones[i] && piece.word_phones[i] < end) inside.push_back(i);
            }
            if (alignment) {
                const auto words = unicode::split_whitespace(unicode::decode(piece.chunk->text));
                for (const auto i : inside) {
                    std::optional<std::string> label;
                    if (words.size() == piece.word_phones.size()) label = unicode::encode(words[i]);
                    alignment->push_back({piece.word_phones[i] - start, piece.chunk->record_index,
                                          piece.chunk->chunk_id, std::move(label)});
                }
            }
            if (inside.size() == piece.word_phones.size()) {
                labels.push_back(piece.chunk->chunk_id);
                texts.push_back(piece.chunk->text);
                continue;
            }
            piece.parts += 1;
            labels.push_back(piece.chunk->chunk_id + "." + std::to_string(piece.parts));
            const std::vector<Text> words = unicode::split_whitespace(unicode::decode(piece.chunk->text));
            std::size_t from = 0, to = 0;
            if (!inside.empty() && words.size() == piece.word_phones.size()) {
                from = inside.front();
                to = inside.back() + 1;
            } else if (!inside.empty()) {  // the text's words do not line up with the G2P's: share them out evenly
                const double share = static_cast<double>(words.size()) / static_cast<double>(std::max<std::size_t>(1, piece.word_phones.size()));
                from = static_cast<std::size_t>(std::nearbyint(static_cast<double>(inside.front()) * share));
                to = static_cast<std::size_t>(std::nearbyint(static_cast<double>(inside.back() + 1) * share));
            }
            std::string text;
            for (std::size_t i = from; i < std::min(to, words.size()); ++i) text += (text.empty() ? "" : " ") + unicode::encode(words[i]);
            texts.push_back(std::move(text));
        }
        if (last == nullptr) throw std::logic_error("Target outside its chain");
        PlanChunk chunk = *last->chunk;
        chunk.chunk_id = labels.size() == 1 ? labels.front() : labels.front() + "+" + labels.back();
        chunk.text.clear();
        for (const std::string& text : texts) {
            if (!text.empty()) chunk.text += (chunk.text.empty() ? "" : " ") + text;
        }
        return chunk;
    }

private:
    std::vector<std::string> slice(std::size_t from, std::size_t to) const {
        to = std::min(to, phones_.size());
        if (from >= to) return {};
        return std::vector<std::string>(phones_.begin() + static_cast<std::ptrdiff_t>(from), phones_.begin() + static_cast<std::ptrdiff_t>(to));
    }

    std::size_t spoken_after(std::size_t end) const {
        std::size_t count = 0;
        for (std::size_t i = end + 1; i < phones_.size(); ++i) count += phones_[i] != kSilencePhone;
        return count;
    }

    void append(const PlanChunk& chunk) {
        const Phonemized result = engine_.phonemize(chunk.text, chunk.language);
        const std::vector<std::string>& phones = result.phones;
        const std::size_t base = phones_.empty() ? 0 : phones_.size() - 1;
        if (!phones_.empty()) {
            const PlanChunk& previous = *pieces_.back().chunk;
            cuts_[base] = previous.paragraph_end || previous.record_index != chunk.record_index ? TargetCut::kParagraph : TargetCut::kSentence;
            phones_.insert(phones_.end(), phones.begin() + 1, phones.end());
        } else {
            phones_.insert(phones_.end(), phones.begin(), phones.end());
        }
        std::size_t first = 0;
        while (first < phones.size() && phones[first] == kSilencePhone) ++first;
        Piece piece{&chunk, base, base + phones.size() - 1, {base + first}, 0};
        if (!pieces_.empty()) word_starts_.push_back(base + first);
        for (int word : result.word_starts) {
            word_starts_.push_back(base + static_cast<std::size_t>(word));
            piece.word_phones.push_back(base + static_cast<std::size_t>(word));
        }
        const std::set<int> candidates(result.word_boundary_candidates.begin(), result.word_boundary_candidates.end());
        for (std::size_t j = 1; j + 1 < phones.size(); ++j) {
            if (phones[j] != kSilencePhone) continue;
            if (kSentenceEnd.count(phones[j - 1])) cuts_[base + j] = TargetCut::kSentence;
            else if (kClausePause.count(phones[j - 1])) cuts_[base + j] = TargetCut::kClause;
            else if (candidates.count(static_cast<int>(j))) cuts_[base + j] = TargetCut::kWord;
        }
        cuts_[base + phones.size() - 1] = TargetCut::kEnd;
        pieces_.push_back(std::move(piece));
    }

    Engine& engine_;
    std::vector<const PlanChunk*> chunks_;
    std::vector<std::string> phones_;
    std::vector<std::size_t> word_starts_;  // every word's first phone but the chain's first
    std::map<std::size_t, TargetCut> cuts_;
    std::vector<Piece> pieces_;
};

struct Target {
    std::size_t end = 0;
    Sentence sentence;
    std::vector<int> durations;
};

// The next target of `stream` from `start`: its end, sentence and durations.
// A sentence end, a paragraph or record end, or the end of the chain: where the first target prefers to stop.
bool ends_sentence(TargetCut kind) { return kind == TargetCut::kSentence || kind == TargetCut::kParagraph || kind == TargetCut::kEnd; }

Target next_target(Engine& engine, ChainStream& stream, std::size_t start, bool first, const DeliveryTensors& delivery, double speed, double punctuation_pause_ms) {
    const int64_t shortest = engine.min_target_frames(), longest = engine.max_target_frames();
    const int64_t voice = engine.voice_index(stream.front().voice), language = engine.language_index(stream.front().language);
    auto measure = [&](std::size_t end) {
        Target target{end, stream.sentence(start, end), {}};
        target.durations = engine.durations(target.sentence, voice, language, delivery, speed, punctuation_pause_ms);
        return target;
    };
    std::size_t window = first ? kFirstWindowPhones : kWindowPhones;
    std::vector<TargetCandidate> stops;
    Target measured;
    while (true) {
        stream.extend(start + window + 2);
        const std::size_t last = std::min(stream.phones().size() - 1, start + window);
        const auto next = stream.cuts().upper_bound(start);
        if (next == stream.cuts().end()) throw std::logic_error("No silence ends the target");
        stops.clear();
        for (auto cut = next; cut != stream.cuts().end() && cut->first <= last; ++cut) stops.push_back({cut->first, cut->second, 0});
        if (stops.empty()) stops.push_back({next->first, next->second, 0});  // no silence within the window: run to the next one
        const bool no_sentence_end = std::none_of(stops.begin(), stops.end(), [](const TargetCandidate& c) { return ends_sentence(c.kind); });
        if (first && window < kWindowPhones && !stream.at_end(stops.back().index) && no_sentence_end) {
            window *= 2;  // no sentence end in view yet: widen before measuring
            continue;
        }
        measured = measure(stops.back().index);
        int64_t reach = 0;
        std::size_t position = start;
        for (TargetCandidate& stop : stops) {
            for (; position <= stop.index; ++position) reach += measured.durations[position - start];
            stop.frames = reach;
        }
        // The first target widens its window until a sentence end past the minimum is in view.
        if (!first || window >= kWindowPhones || stream.at_end(stops.back().index) ||
            std::any_of(stops.begin(), stops.end(), [&](const TargetCandidate& c) { return ends_sentence(c.kind) && c.frames >= shortest; })) {
            break;
        }
        window *= 2;
    }
    std::vector<TargetCandidate> candidates;
    for (const TargetCandidate& stop : stops) {  // a paragraph or record ends the target once it is long enough
        candidates.push_back(stop);
        if (stop.kind == TargetCut::kEnd || (stop.kind == TargetCut::kParagraph && stop.frames >= shortest)) break;
    }
    while (true) {
        const std::size_t end = choose_target(candidates, first, shortest, longest);
        // Reuse only the exact measured boundary; earlier cuts have different context.
        Target target = end == measured.end ? std::move(measured) : measure(end);
        std::vector<TargetCandidate> earlier;
        for (const TargetCandidate& c : candidates) {
            if (c.index < end) earlier.push_back(c);
        }
        if (total_frames(target.durations) <= longest || earlier.empty()) return target;
        candidates = std::move(earlier);  // over the maximum: the furthest earlier boundary that fits
        first = false;
    }
}

struct StreamSettings {
    std::string sampler;
    int steps;
};

StreamSettings stream_settings(const Engine& engine, const SynthesisOptions& options) {
    std::string sampler = unicode::encode(unicode::lower(unicode::decode(options.sampler.empty() ? engine.default_sampler() : options.sampler)));
    if (sampler != "heun" && sampler != "euler" && sampler != "midpoint" && sampler != "rk4")
        throw std::invalid_argument("Unsupported sampler '" + sampler + "'; choose one of heun, euler, midpoint, rk4");
    if (!(options.speed > 0.0) || !std::isfinite(options.speed)) throw std::invalid_argument("speed must be positive");
    if (!std::isfinite(options.punctuation_pause_ms) || options.punctuation_pause_ms < 0 || options.punctuation_pause_ms > 500)
        throw std::invalid_argument("punctuation_pause_ms must be finite and within 0–500");
    if (!std::isfinite(options.inter_chain_pause_ms) || options.inter_chain_pause_ms < 0 || options.inter_chain_pause_ms > 60000)
        throw std::invalid_argument("inter_chain_pause_ms must be finite and within 0–60000");
    if (options.steps < 0) throw std::invalid_argument("steps must be positive");
    if (!std::isfinite(options.temperature)) throw std::invalid_argument("temperature must be finite");
    return StreamSettings{sampler, options.steps > 0 ? options.steps : engine.default_steps()};
}

template <typename Keep>
std::vector<TargetCandidate> only(const std::vector<TargetCandidate>& candidates, Keep keep) {
    std::vector<TargetCandidate> out;
    std::copy_if(candidates.begin(), candidates.end(), std::back_inserter(out), keep);
    return out;
}

}  // namespace

std::size_t choose_target(const std::vector<TargetCandidate>& candidates, bool first, int64_t shortest, int64_t longest) {
    if (candidates.empty()) throw std::invalid_argument("No target candidates");
    std::vector<TargetCandidate> fit = only(candidates, [&](const TargetCandidate& c) { return c.frames <= longest; });
    if (fit.empty()) fit.push_back(candidates.front());
    const std::vector<TargetCandidate> long_enough = only(fit, [&](const TargetCandidate& c) { return c.frames >= shortest; });
    const TargetCandidate& stop = candidates.back();
    const bool has_stop = stop.kind == TargetCut::kEnd || stop.kind == TargetCut::kParagraph;
    const bool stop_fits = has_stop && std::any_of(fit.begin(), fit.end(), [&](const TargetCandidate& c) { return c.index == stop.index; });
    if (stop_fits && !first) return stop.index;
    const std::vector<TargetCandidate> marks = only(long_enough, [](const TargetCandidate& c) { return c.kind != TargetCut::kWord; });
    TargetCandidate choice{};
    if (first) {
        const std::vector<TargetCandidate> ends = only(long_enough, [](const TargetCandidate& c) { return ends_sentence(c.kind); });
        choice = !ends.empty() ? ends.front() : stop_fits ? stop : !marks.empty() ? marks.front() : (long_enough.empty() ? fit : long_enough).front();
    } else {
        const std::vector<TargetCandidate> full =
            only(marks, [&](const TargetCandidate& c) { return static_cast<double>(c.frames) >= kFillShare * static_cast<double>(longest); });
        const std::vector<TargetCandidate> sentences =
            only(full, [](const TargetCandidate& c) { return c.kind == TargetCut::kSentence || c.kind == TargetCut::kParagraph; });
        const std::vector<TargetCandidate>* preference[] = {&sentences, &full, &marks, &long_enough, &fit};
        for (const std::vector<TargetCandidate>* group : preference) {
            if (!group->empty()) {
                choice = group->back();
                break;
            }
        }
    }
    if (has_stop && choice.index != stop.index && stop.frames - choice.frames < shortest) {  // never leave a short remainder
        if (stop_fits) return stop.index;
        const std::vector<TargetCandidate> balanced = only(long_enough, [&](const TargetCandidate& c) { return stop.frames - c.frames >= shortest; });
        if (!balanced.empty()) {
            const std::vector<TargetCandidate> marked = only(balanced, [](const TargetCandidate& c) { return c.kind != TargetCut::kWord; });
            choice = (marked.empty() ? balanced : marked).back();
        }
    }
    return choice.index;
}

Json synthesize_stream(Engine& engine, const SynthesisOptions& options, const std::function<bool(const StreamEvent&)>& emit,
                       const ChunkNoiseFn& chunk_noise) {
    stream_settings(engine, options);
    return synthesize_plan_stream(engine, plan_text(engine, options), options, emit, chunk_noise);
}

Json synthesize_plan_stream(Engine& engine, const Plan& plan, const SynthesisOptions& options, const std::function<bool(const StreamEvent&)>& emit,
                            const ChunkNoiseFn& chunk_noise) {
    const StreamSettings settings = stream_settings(engine, options);
    if (plan.chunks.empty()) throw std::invalid_argument("Nothing to speak: the text has no words");
    const auto started = std::chrono::steady_clock::now();
    const int chunk_count = static_cast<int>(plan.chunks.size());
    const bool pipeline = options.pipeline && engine.supports_pipeline() && !chunk_noise;
    auto send = [&](StreamEvent event) {
        engine.check_cancelled();
        event.chunk_count = chunk_count;
        if (!emit(event)) throw CancelledError();
    };
    send(StreamEvent{StreamEvent::kPlan, nullptr, 0, nullptr, plan.to_json()});

    const std::size_t D = static_cast<std::size_t>(engine.latent_dim());
    const int64_t keep = std::max(engine.prefix_frames(), engine.decode_context());
    int spoken = 0;
    int64_t sample_offset = 0;
    std::string previous_chain;
    const auto chain_pause_samples = static_cast<int64_t>(engine.sample_rate() * options.inter_chain_pause_ms / 1000.0);
    std::optional<double> first_audio_ms;
    Json chunk_metadata{Json::Array{}};
    std::random_device entropy;

    for (std::size_t begin = 0; begin < plan.chunks.size();) {
        std::vector<const PlanChunk*> chain;  // consecutive plan sentences that share a chain
        for (; begin < plan.chunks.size() && (chain.empty() || plan.chunks[begin].chain_id == chain.front()->chain_id); ++begin) {
            chain.push_back(&plan.chunks[begin]);
        }
        ChainStream stream(engine, std::move(chain));
        DeliveryTensors delivery{};
        stream.front().delivery.tensors(delivery.values, delivery.present);
        std::vector<float> tail;  // [D, tail_frames]: the chain's last latents, the next target's prefix and decode context
        int64_t tail_frames = 0;
        std::size_t start = 0;
        struct Prepared {
            PlanChunk chunk;
            std::optional<uint64_t> seed;
            SentenceResult result;
            std::vector<float> left;
            int64_t left_frames;
            std::size_t end;
            std::vector<AlignmentWord> words;
            std::vector<std::string> phones;
        };
        // Exactly one speculative flow task. Its destructor stops only this request,
        // then joins before the chain, tail, noise generator or engine can go away.
        struct Lookahead {
            Engine& engine;
            std::future<Prepared> future;
            ~Lookahead() {
                if (future.valid()) {
                    engine.stop_lookahead();
                    future.wait();
                    engine.reset_lookahead_stop();
                }
            }
        };
        auto prepare = [&](bool first, bool notify) -> Prepared {
            if (pipeline) engine.check_cancelled();
            Target target = next_target(engine, stream, start, first, delivery, options.speed, options.punctuation_pause_ms);
            std::vector<AlignmentWord> words;
            const PlanChunk chunk = stream.target_chunk(start, target.end, options.alignment ? &words : nullptr);
            const std::optional<uint64_t> seed = options.seed ? std::optional<uint64_t>(*options.seed + static_cast<uint64_t>(chunk.index)) : std::nullopt;
            if (notify) send(StreamEvent{StreamEvent::kChunkStarted, &chunk, 0, nullptr, chunk.to_json()});

            const uint64_t draw_seed = seed ? *seed : (static_cast<uint64_t>(entropy()) << 32) ^ entropy();
            NoiseFn noise = [&](int64_t frames, float* out) {
                if (chunk_noise) chunk_noise(chunk.index, seed.value_or(0), seed.has_value(), frames, out);
                else gaussian_noise(draw_seed, static_cast<int64_t>(D) * frames, static_cast<float>(options.temperature), out);
            };
            SentenceResult result = engine.synthesize_sentence(target.sentence, chunk.voice, chunk.language, delivery, tail, tail_frames,
                                                               settings.steps, settings.sampler, options.speed, noise, &target.durations);
            const int64_t joined_frames = tail_frames + result.frames, kept = std::min(joined_frames, keep);
            std::vector<float> next_tail(D * static_cast<std::size_t>(kept));
            for (std::size_t d = 0; d < D; ++d) {
                for (int64_t t = 0; t < kept; ++t) {
                    const int64_t source = joined_frames - kept + t;
                    next_tail[d * static_cast<std::size_t>(kept) + static_cast<std::size_t>(t)] =
                        source < tail_frames ? tail[d * static_cast<std::size_t>(tail_frames) + static_cast<std::size_t>(source)]
                                             : result.latents[d * static_cast<std::size_t>(result.frames) + static_cast<std::size_t>(source - tail_frames)];
                }
            }
            Prepared prepared{chunk, seed, std::move(result), std::move(tail), tail_frames, target.end,
                              std::move(words), options.alignment ? std::move(target.sentence.phones) : std::vector<std::string>{}};
            tail = std::move(next_tail);
            tail_frames = kept;
            start = target.end;
            return prepared;
        };
        Lookahead lookahead{engine, {}};
        Prepared current = prepare(spoken == 0, true);
        while (true) {
            // Only the worker accesses the mutable stream/tail while it runs.
            // The caller decodes owned latent/context snapshots and delivers callbacks.
            bool more = false;
            if (pipeline) {
                more = !stream.at_end(current.end);
                if (more) lookahead.future = std::async(std::launch::async, [&] { return prepare(false, false); });
            }
            const PlanChunk& chunk = current.chunk;
            const SentenceResult& result = current.result;
            const auto& seed = current.seed;
            std::vector<float> audio = engine.decode(result.latents, result.frames, chunk.voice, chunk.language,
                                                      current.left, current.left_frames);
            const int64_t pause = !previous_chain.empty() && previous_chain != chunk.chain_id ? chain_pause_samples : 0;
            if (pause > 0) audio.insert(audio.begin(), static_cast<std::size_t>(pause), 0.0f);
            previous_chain = chunk.chain_id;
            if (audio.size() > static_cast<uint64_t>(std::numeric_limits<int64_t>::max() - sample_offset))
                throw std::overflow_error("Audio sample count exceeds int64");
            ++spoken;
            if (!first_audio_ms) first_audio_ms = elapsed_ms(started);
            Json metadata{Json::Object{}};
            metadata.set("chunk", chunk.to_json());
            for (const auto& [key, value] : result.metadata.items()) metadata.set(key, value);
            metadata.set("seed", seed ? Json(static_cast<int64_t>(*seed)) : Json());
            metadata.set("first_audio_ms", Json(round1(*first_audio_ms)));
            if (options.punctuation_pause_ms > 0) metadata.set("punctuation_pause_ms", Json(options.punctuation_pause_ms));
            if (options.sample_offsets) {
                metadata.set("sample_start", Json(sample_offset));
                metadata.set("pause_samples", Json(pause));
                metadata.set("speech_sample_start", Json(sample_offset + pause));
                metadata.set("sample_end", Json(sample_offset + static_cast<int64_t>(audio.size())));
            }
            if (options.alignment) metadata.set("alignment",
                build_alignment(current.phones, result.durations, current.words, engine.latent_hop(),
                                sample_offset, pause, sample_offset + static_cast<int64_t>(audio.size()), options.viseme_profiles));
            sample_offset += static_cast<int64_t>(audio.size());
            chunk_metadata.push(metadata);
            send(StreamEvent{StreamEvent::kAudio, &chunk, 0, &audio, metadata});
            if (pipeline) {
                if (!more) break;
                current = lookahead.future.get();
                send(StreamEvent{StreamEvent::kChunkStarted, &current.chunk, 0, nullptr, current.chunk.to_json()});
            } else {
                if (stream.at_end(current.end)) break;
                current = prepare(false, true);
            }
        }
    }
    Json summary{Json::Object{}};
    summary.set("chunks", Json(spoken));
    if (options.sample_offsets) summary.set("sample_count", Json(sample_offset));
    summary.set("first_audio_ms", first_audio_ms ? Json(round1(*first_audio_ms)) : Json());
    summary.set("elapsed_ms", Json(round1(elapsed_ms(started))));
    send(StreamEvent{StreamEvent::kDone, nullptr, 0, nullptr, summary});
    summary.set("chunks", chunk_metadata);
    return summary;
}

}  // namespace scyllasband

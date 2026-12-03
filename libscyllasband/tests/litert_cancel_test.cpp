// Qualify the SDK callback on a real compiled graph, without relying on sleeps.
#include "scyllasband_engine.h"
#include <atomic>
#include <cstring>
#include <iostream>

using namespace scyllasband;

int main(int argc, char** argv) {
    try {
        if (argc != 2) throw std::runtime_error("usage: litert_cancel_test BUNDLE");
        BackendOptions opts{argv[1], 2, 0};
        auto backend = make_backend(opts);
        std::atomic<int> cancel_at{0};
        std::atomic<int> polls{0};
        // This predicate is only evaluated by the SDK during invocation.
        backend->set_cancel_check([&]() noexcept {
            const auto poll = ++polls;
            return cancel_at.load() != 0 && poll >= cancel_at.load();
        });
        const auto manifest = Json::parse_file(opts.bundle_dir + "/manifest.json");
        auto graph = backend->open("vocoder_128", manifest.get("components").get("vocoder_128"));
        std::vector<float> latent(24 * 128, 0.1f);
        std::vector<uint8_t> mask(128, 1);
        int64_t voice = 0, lang = 0, emotion = 0;
        const std::vector<TensorView> inputs{
            {DType::f32, {1, 24, 128}, latent.data()},
            {DType::b8, {1, 128}, mask.data()},
            {DType::i64, {1}, &voice},
            {DType::i64, {1}, &lang},
            {DType::i64, {1}, &emotion}
        };
        auto baseline = graph->run(inputs);
        if (baseline.values.empty() || polls.load() < 3) throw std::runtime_error("no SDK cancellation polls observed");
        const int before = polls.load();
        // Allow two successful SDK polls before cancelling the same invocation.
        cancel_at = before + 3;
        bool cancelled = false;
        try { graph->run(inputs); }
        catch (const CancelledError&) { cancelled = true; }
        if (!cancelled || polls.load() < before + 3) throw std::runtime_error("SDK cancellation was not propagated");
        cancel_at = 0;
        auto recovered = graph->run(inputs);
        if (baseline.shape != recovered.shape || baseline.values.size() != recovered.values.size() ||
            std::memcmp(baseline.values.data(), recovered.values.data(), baseline.values.size()*sizeof(float)) != 0)
            throw std::runtime_error("cancelled model failed to recover exact PCM");
        std::cout << "SDK polls=" << polls << " cancelled invocation and byte-identical recovery passed\n";
        return 0;
    } catch (const std::exception& e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}

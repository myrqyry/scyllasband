// Real model qualification: compare the scoped engine to the same backend with full writes.
#include "scyllasband_engine.h"
#include "scyllasband_graph.h"
#include <cstring>
#include <iostream>
#include <stdexcept>

using namespace scyllasband;

namespace {
void require(bool condition, const char* message) {
    if (!condition) throw std::runtime_error(message);
}

struct Probe {
    std::size_t evaluations = 0, writes = 0, targets = 0;
    std::weak_ptr<BindingScope> previous;
    bool interrupt = false, interrupted = false;
    Engine* cancel_after_evaluation = nullptr;
};

class ObservedGraph final : public Graph {
public:
    ObservedGraph(std::unique_ptr<Graph> inner, Probe& probe, bool full)
        : inner_(std::move(inner)), probe_(probe), full_(full) {}
    GraphOutput run(const std::vector<TensorView>& inputs) override { return inner_->run(inputs); }
    GraphOutput run_scoped(const std::vector<TensorView>& inputs, const std::shared_ptr<BindingScope>& scope) override {
        require(scope && inputs.size() == 16 && scope->varying_inputs == 2, "invalid estimator scope");
        if (full_) return inner_->run(inputs);
        bool fresh = probe_.previous.lock() != scope;
        if (fresh) ++probe_.targets;
        if (probe_.interrupt && !fresh) {
            // An unscoped invocation on the same signature must force rebinding.
            auto reference = inner_->run(inputs);
            auto before = scope->input_writes;
            auto rebound = inner_->run_scoped(inputs, scope);
            require(scope->input_writes - before == 16, "ordinary invocation did not invalidate bindings");
            require(reference.values == rebound.values, "ordinary invocation changed rebound output");
            // Fail after the first dynamic input was written, then retry.
            auto invalid = inputs;
            invalid[1].shape = {2};
            bool rejected = false;
            try { inner_->run_scoped(invalid, scope); }
            catch (const std::runtime_error&) { rejected = true; }
            require(rejected, "invalid input was accepted");
            fresh = true;
            probe_.interrupt = false;
            probe_.interrupted = true;
        }
        auto before = scope->input_writes;
        auto result = inner_->run_scoped(inputs, scope);
        auto writes = scope->input_writes - before;
        require(writes == (fresh ? 16 : 2), "unexpected real input write count");
        probe_.writes += writes;
        ++probe_.evaluations;
        probe_.previous = scope;
        if (probe_.cancel_after_evaluation) {
            probe_.cancel_after_evaluation->request_cancel();
            probe_.cancel_after_evaluation = nullptr;
        }
        return result;
    }
private:
    std::unique_ptr<Graph> inner_;
    Probe& probe_;
    bool full_;
};

class ObservedBackend final : public Backend {
public:
    ObservedBackend(const BackendOptions& options, Probe& probe, bool full)
        : inner_(make_backend(options)), probe_(probe), full_(full) {}
    const char* name() const override { return inner_->name(); }
    void set_cancel_check(std::function<bool()> predicate) override { inner_->set_cancel_check(std::move(predicate)); }
    std::unique_ptr<Graph> open(const std::string& component, const Json& spec) override {
        auto graph = inner_->open(component, spec);
        if (component.rfind("vector_estimator", 0) != 0) return graph;
        return std::make_unique<ObservedGraph>(std::move(graph), probe_, full_);
    }
private:
    std::unique_ptr<Backend> inner_;
    Probe& probe_;
    bool full_;
};

bool same_pcm(const std::vector<float>& a, const std::vector<float>& b) {
    return a.size() == b.size() && std::memcmp(a.data(), b.data(), a.size() * sizeof(float)) == 0;
}

std::vector<float> speak(Engine& engine, const SynthesisOptions& options) {
    std::vector<float> pcm;
    synthesize_stream(engine, options, [&](const StreamEvent& event) {
        if (event.type == StreamEvent::kAudio) pcm.insert(pcm.end(), event.audio->begin(), event.audio->end());
        return true;
    });
    require(!pcm.empty(), "no real audio generated");
    return pcm;
}
}

int main(int argc, char** argv) {
    try {
        require(argc == 2, "usage: litert_binding_test BUNDLE");
        BackendOptions backend{argv[1], 2, 0};
        Probe scoped_probe, full_probe;
        Engine scoped(backend, std::make_unique<ObservedBackend>(backend, scoped_probe, false));
        Engine full(backend, std::make_unique<ObservedBackend>(backend, full_probe, true));
        SynthesisOptions options;
        options.voice = "scylla";
        options.seed = 5;
        options.steps = 2;
        for (const auto& [solver, stages] : std::vector<std::pair<std::string, int>>{
                 {"euler", 1}, {"heun", 2}, {"midpoint", 2}, {"rk4", 4}}) {
            options.sampler = solver;
            options.text = "Hello. This is a test of the streaming speech engine.";
            options.voice = "scylla";
            auto previous = scoped_probe.evaluations;
            auto targets = scoped_probe.targets;
            require(same_pcm(speak(scoped, options), speak(full, options)), "scoped PCM differs from full-write PCM");
            require(scoped_probe.targets > targets, "no fresh binding scope observed");
            require(scoped_probe.evaluations - previous == (scoped_probe.targets - targets) * 2 * stages,
                    "wrong solver evaluation count");
            options.voice = "ink";
            options.text = "Well, the clock is ticking. Are you ready?";
            options.has_delivery = true;
            options.delivery_spec = "energy=1.4,tension=1.2,valence=2.3";
            require(same_pcm(speak(scoped, options), speak(full, options)), "conditioning leaked across requests");
            options.has_delivery = false;
            std::cout << solver << " PCM identical" << std::endl;
        }
        require(scoped_probe.writes == 14 * scoped_probe.targets + 2 * scoped_probe.evaluations,
                "incorrect aggregate actual writes");
        std::cout << "evaluations=" << scoped_probe.evaluations << " targets=" << scoped_probe.targets
                  << " input_writes=" << scoped_probe.writes << " full_writes=" << 16 * scoped_probe.evaluations << std::endl;
        options.sampler = "rk4";
        scoped_probe.interrupt = true;
        require(same_pcm(speak(scoped, options), speak(full, options)), "rebound PCM differs");
        require(scoped_probe.interrupted, "invalidation regression did not execute");
        scoped_probe.cancel_after_evaluation = &scoped;
        bool cancelled = false;
        try { speak(scoped, options); }
        catch (const CancelledError&) { cancelled = true; }
        require(cancelled && scoped_probe.cancel_after_evaluation == nullptr, "mid-solve cancellation not observed");
        scoped.begin_request(scoped.cancel_generation());
        options.voice = "scylla";
        options.text = "A fresh request after cancellation.";
        require(same_pcm(speak(scoped, options), speak(full, options)), "stale conditioning after cancellation");
        std::cout << "ordinary-call invalidation, failed-write recovery and cancellation recovery passed" << std::endl;
        return 0;
    } catch (const std::exception& error) {
        std::cerr << error.what() << std::endl;
        return 1;
    }
}

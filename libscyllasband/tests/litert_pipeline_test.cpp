#include "scyllasband_engine.h"
#include <atomic>
#include <chrono>
#include <cstring>
#include <condition_variable>
#include <iostream>
#include <thread>

using namespace scyllasband;

namespace {
void require(bool condition, const char* what) {
    if (!condition) throw std::runtime_error(what);
}
struct Probe {
    const std::thread::id caller = std::this_thread::get_id();
    std::atomic<int> worker_calls{0};
    std::atomic<int> workers_active{0};
    std::atomic<int> overlap{0};
    std::atomic<bool> vocoder_active{false};
    std::atomic<bool> fail_worker{false};
    // A bounded rendezvous makes the first-audio/worker-lifetime test independent
    // of how fast either graph runs on a particular machine.
    std::mutex gate_mutex;
    std::condition_variable gate_cv;
    bool gate = false, waiting = false, release = false;
    void arm() {
        std::lock_guard<std::mutex> lock(gate_mutex);
        gate = true; waiting = false; release = false;
    }
    void unblock() {
        std::lock_guard<std::mutex> lock(gate_mutex);
        release = true; gate = false; gate_cv.notify_all();
    }
    bool paused() {
        std::lock_guard<std::mutex> lock(gate_mutex);
        return waiting && !release;
    }
    void rendezvous(bool worker, bool vocoder, bool estimator) {
        std::unique_lock<std::mutex> lock(gate_mutex);
        if (!gate) return;
        if (worker && estimator) {
            waiting = true; gate_cv.notify_all();
            require(gate_cv.wait_for(lock, std::chrono::seconds(10), [&] { return release; }),
                    "first audio callback waited for speculative flow completion");
        } else if (vocoder) {
            require(gate_cv.wait_for(lock, std::chrono::seconds(10), [&] { return waiting; }),
                    "vocoder did not overlap speculative estimator");
        }
    }
};
class ObservedGraph final : public Graph {
public:
    ObservedGraph(std::unique_ptr<Graph> graph, Probe& probe, bool vocoder, bool estimator)
        : graph_(std::move(graph)), probe_(probe), vocoder_(vocoder), estimator_(estimator) {}
    GraphOutput run(const std::vector<TensorView>& inputs) override {
        return observe([&] { return graph_->run(inputs); });
    }
    GraphOutput run_scoped(const std::vector<TensorView>& inputs, const std::shared_ptr<BindingScope>& scope) override {
        return observe([&] { return graph_->run_scoped(inputs, scope); });
    }
private:
    template<class Fn> GraphOutput observe(Fn fn) {
        const bool worker = std::this_thread::get_id() != probe_.caller;
        if (worker) {
            ++probe_.worker_calls;
            ++probe_.workers_active;
            if (probe_.vocoder_active.load()) ++probe_.overlap;
        }
        if (vocoder_) {
            probe_.vocoder_active = true;
            if (probe_.workers_active.load()) ++probe_.overlap;
        }
        try {
            if (worker && probe_.fail_worker.exchange(false)) throw std::runtime_error("injected flow failure");
            probe_.rendezvous(worker, vocoder_, estimator_);
            auto out = fn();
            if (worker) --probe_.workers_active;
            if (vocoder_) probe_.vocoder_active = false;
            return out;
        } catch (...) {
            if (worker) --probe_.workers_active;
            if (vocoder_) probe_.vocoder_active = false;
            throw;
        }
    }
    std::unique_ptr<Graph> graph_;
    Probe& probe_;
    bool vocoder_, estimator_;
};
class ObservedBackend final : public Backend {
public:
    ObservedBackend(const BackendOptions& options, Probe& probe)
        : graph_(make_backend(options)), probe_(probe) {}
    const char* name() const override { return graph_->name(); }
    void set_cancel_check(std::function<bool()> predicate) override { graph_->set_cancel_check(std::move(predicate)); }
    bool supports_pipeline() const override { return graph_->supports_pipeline(); }
    std::unique_ptr<Graph> open(const std::string& component, const Json& spec) override {
        return std::make_unique<ObservedGraph>(graph_->open(component, spec), probe_, component.rfind("vocoder", 0) == 0, component.rfind("vector_estimator", 0) == 0);
    }
private:
    std::unique_ptr<Backend> graph_;
    Probe& probe_;
};
struct Recording {
    std::vector<float> pcm;
    std::vector<std::string> events;
    int audio_count = 0;
};
Recording record(Engine& engine, const SynthesisOptions& options, Probe& probe, bool stop = false, bool external_cancel = false,
                 const ChunkNoiseFn& noise = nullptr) {
    Recording result;
    synthesize_stream(engine, options, [&](const StreamEvent& event) {
        require(std::this_thread::get_id() == probe.caller, "callback moved off calling thread");
        result.events.push_back(std::to_string(event.type) + ":" + (event.chunk ? event.chunk->chunk_id : ""));
        if (event.type == StreamEvent::kAudio) {
            ++result.audio_count;
            result.pcm.insert(result.pcm.end(), event.audio->begin(), event.audio->end());
            if (result.audio_count == 1 && (stop || external_cancel)) {
                require(probe.paused(), "first audio waited for speculative worker");
                if (external_cancel) engine.request_cancel();
                probe.unblock();
                if (stop) return false;
            }
        }
        return true;
    }, noise);
    return result;
}
void same(const Recording& a, const Recording& b) {
    require(a.events == b.events, "event ordering changed");
    require(a.pcm.size() == b.pcm.size() && std::memcmp(a.pcm.data(), b.pcm.data(), a.pcm.size()*sizeof(float)) == 0, "PCM changed");
}
}
int main(int argc, char** argv) {
    try {
        require(argc == 2, "usage: litert_pipeline_test BUNDLE");
        BackendOptions backend{argv[1], 2, 0};
        Probe probe;
        Engine engine(backend, std::make_unique<ObservedBackend>(backend, probe));
        SynthesisOptions options;
        options.voice = "scylla";
        options.seed = 5;
        options.steps = 4;
        options.sampler = "heun";
        options.text = "Hello. The clock is ticking. Did you hear what I said? "
                       "There were children waiting by the old stone bridge at the edge of the forest, "
                       "but nobody knew how long they would have to wait before the ferryman finally returned.\n\n"
                       "The rain stopped. The sun came out. We went home.";
        auto sequential = record(engine, options, probe);
        require(sequential.audio_count > 2, "test needs multiple targets");
        require(probe.worker_calls == 0, "default path changed");
        options.pipeline = true;
        auto pipelined = record(engine, options, probe);
        same(sequential, pipelined);
        require(probe.worker_calls > 0, "no speculative flow on worker");
        // Natural overlap is reported, not a timing-dependent assertion. The gated
        // tests below prove overlap and prompt delivery deterministically.
        require(probe.workers_active == 0, "worker escaped request lifetime");
        std::cout << "targets=" << pipelined.audio_count << " worker_calls=" << probe.worker_calls
                  << " overlapping_graph_intervals=" << probe.overlap << std::endl;
        bool cancelled = false;
        probe.arm();
        try { record(engine, options, probe, true); }
        catch (const CancelledError&) { cancelled = true; }
        require(cancelled && probe.workers_active == 0, "callback cancellation did not drain worker");
        same(sequential, record(engine, options, probe));
        const auto generation = engine.cancel_generation();
        probe.arm();
        cancelled = false;
        try { record(engine, options, probe, false, true); }
        catch (const CancelledError&) { cancelled = true; }
        require(cancelled && probe.workers_active == 0, "generation cancellation did not drain worker");
        require(engine.cancel_generation() == generation + 1, "wrong cancellation generation");
        engine.begin_request(engine.cancel_generation());
        same(sequential, record(engine, options, probe));
        probe.fail_worker = true;
        bool failed = false;
        try { record(engine, options, probe); }
        catch (const std::runtime_error& e) { failed = std::string(e.what()) == "injected flow failure"; }
        require(failed && !probe.fail_worker && probe.workers_active == 0, "worker failure not propagated/drained");
        same(sequential, record(engine, options, probe));
        auto calls = probe.worker_calls.load();
        const ChunkNoiseFn noise = [&](int, uint64_t, bool, int64_t frames, float* out) {
            require(std::this_thread::get_id() == probe.caller, "injected noise moved off caller");
            std::fill_n(out, static_cast<std::size_t>(frames) * engine.latent_dim(), 0.1f);
        };
        auto injected = record(engine, options, probe, false, false, noise);
        require(probe.worker_calls == calls, "test noise must use the sequential path");
        options.pipeline = false;
        same(injected, record(engine, options, probe, false, false, noise));
        options.pipeline = true;
        options.text = "Hello.";
        calls = probe.worker_calls.load();
        auto single = record(engine, options, probe);
        require(single.audio_count == 1 && probe.worker_calls == calls, "single target created a worker");
        options.pipeline = false;
        same(single, record(engine, options, probe));
        std::cout << "gated first-audio delivery, both cancellation paths, worker exception, recovery, noise and single-target fallback passed" << std::endl;
        return 0;
    } catch (const std::exception& e) {
        std::cerr << e.what() << std::endl;
        return 1;
    }
}

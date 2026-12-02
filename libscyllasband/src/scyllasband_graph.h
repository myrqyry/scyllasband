// Graph sessions: one backend (ONNX Runtime or LiteRT) is linked into each build.
#pragma once

#include "scyllasband_json.h"

#include <cstdint>
#include <functional>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

namespace scyllasband {

class CancelledError : public std::runtime_error {
public:
    CancelledError() : std::runtime_error("Synthesis was cancelled") {}
};

enum class DType { f32, i64, b8 };

struct TensorView {
    DType type;
    std::vector<int64_t> shape;
    const void* data;
};

struct GraphOutput {
    std::vector<int64_t> shape;
    std::vector<float> values;
};

// One synchronous solver sequence: only the first varying_inputs may change.
// The caller owns the scope and all invariant data until the sequence ends.
struct BindingScope {
    explicit BindingScope(std::size_t varying) : varying_inputs(varying) {}
    const std::size_t varying_inputs;
    std::size_t input_writes = 0;  // actual scoped backend writes, for qualification
};

class Graph {
public:
    virtual ~Graph() = default;
    // `inputs` follow the component's contract input order; returns the first output.
    virtual GraphOutput run(const std::vector<TensorView>& inputs) = 0;
    // Backends without qualified persistent buffers keep the full-input path.
    virtual GraphOutput run_scoped(const std::vector<TensorView>& inputs, const std::shared_ptr<BindingScope>&) {
        return run(inputs);
    }
};

struct ModelRegion {
    std::string path;
    int fd;
    uint64_t offset, size;
};

struct BackendOptions {
    std::string bundle_dir;
    int threads = 0;
    int accelerator = 0;  // ScyllasBandAccelerator
    std::vector<ModelRegion> model_regions;  // borrowed during backend construction
    std::string cache_dir;  // opt-in machine-local CPU packed weights
};

class Backend {
public:
    virtual ~Backend() = default;
    virtual const char* name() const = 0;  // the manifest artifact key: "onnx" or "litert"
    virtual std::string accelerator() const { return "cpu"; }
    virtual bool supports_pipeline() const { return false; }
    virtual bool has_model_region(const std::string&) const { return false; }
    // Set once before opening graphs; predicate is noexcept and thread-safe.
    virtual void set_cancel_check(std::function<bool()>) {}
    virtual std::unique_ptr<Graph> open(const std::string& component, const Json& spec) = 0;
};

std::unique_ptr<Backend> make_backend(const BackendOptions& options);

}  // namespace scyllasband

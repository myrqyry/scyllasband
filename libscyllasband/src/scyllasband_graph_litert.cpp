// LiteRT graph sessions: one compiled model per .tflite file, one signature per graph. The flow and the
// vocoder hold every latent bucket as a signature of one file, so their weights are loaded once.
#include "scyllasband_graph.h"

#include "scyllasband.h"

#include "litert/c/litert_common.h"
#include "litert/c/litert_compiled_model.h"
#include "litert/c/litert_environment.h"
#include "litert/c/litert_model.h"
#include "litert/c/litert_opaque_options.h"
#include "litert/c/litert_options.h"
#include "litert/c/litert_tensor_buffer.h"

#include <algorithm>
#include <atomic>
#include <cctype>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <limits>
#include <map>
#include <mutex>
#include <stdexcept>
#include <thread>

#if defined(__linux__) || defined(__APPLE__)
#include <dlfcn.h>
#endif
#if defined(__linux__)
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#endif

namespace scyllasband {
namespace {

void check(LiteRtStatus status, const std::string& what) {
    if (status != kLiteRtStatusOk) throw std::runtime_error("LiteRT " + what + " failed (status " + std::to_string(static_cast<int>(status)) + ")");
}

std::size_t element_size(LiteRtElementType type) {
    switch (type) {
        case kLiteRtElementTypeFloat32: case kLiteRtElementTypeInt32: return 4;
        case kLiteRtElementTypeInt64: return 8;
        case kLiteRtElementTypeBool: case kLiteRtElementTypeInt8: case kLiteRtElementTypeUInt8: return 1;
        default: return 0;
    }
}

std::size_t byte_size(const LiteRtRankedTensorType& type) {
    std::size_t count = 1;
    for (unsigned d = 0; d < type.layout.rank; ++d) {
        if (type.layout.dimensions[d] <= 0) throw std::runtime_error("LiteRT signature has a dynamic dimension");
        count *= static_cast<std::size_t>(type.layout.dimensions[d]);
    }
    return count * element_size(type.element_type);
}

int arg_index(const std::string& name) {
    std::size_t underscore = name.rfind('_');
    if (underscore == std::string::npos) return 0;
    std::string tail = name.substr(underscore + 1);
    return !tail.empty() && std::all_of(tail.begin(), tail.end(), [](unsigned char c) { return std::isdigit(c) != 0; }) ? std::atoi(tail.c_str()) : 0;
}

// The directory holding libLiteRt, where LiteRT looks for its accelerator plugins.
std::string runtime_library_dir() {
#if defined(__linux__) || defined(__APPLE__)
    Dl_info info{};
    if (dladdr(reinterpret_cast<void*>(&LiteRtCreateEnvironment), &info) && info.dli_fname) {
        std::string path(info.dli_fname);
        std::size_t slash = path.rfind('/');
        if (slash != std::string::npos) return path.substr(0, slash);
    }
#endif
    return {};
}

// Runtime owns its descriptor from creation until all lazily opened models retire.
class OwnedRegion {
public:
    explicit OwnedRegion(const ModelRegion& region) : offset(region.offset), size(region.size) {
#if defined(__linux__)
        const std::filesystem::path rel(region.path);
        if (rel.empty() || rel.is_absolute() || rel.lexically_normal().generic_string() != region.path ||
            std::any_of(rel.begin(), rel.end(), [](const auto& part) { return part == ".." || part == "."; }))
            throw std::invalid_argument("Invalid model region path: " + region.path);
        struct stat st{};
        if (region.fd < 0 || fstat(region.fd, &st) != 0 || !S_ISREG(st.st_mode) || st.st_size < 0 ||
            !region.size || region.offset > static_cast<uint64_t>(st.st_size) ||
            region.size > static_cast<uint64_t>(st.st_size) - region.offset ||
            region.offset > std::numeric_limits<std::size_t>::max() || region.size > std::numeric_limits<std::size_t>::max())
            throw std::invalid_argument("Invalid model region bounds or descriptor: " + region.path);
        // LiteRT maps the bytes read-only; reject a write-only descriptor early.
        const int flags = fcntl(region.fd, F_GETFL);
        if (flags < 0 || (flags & O_ACCMODE) == O_WRONLY)
            throw std::invalid_argument("Unreadable model region: " + region.path);
        fd = fcntl(region.fd, F_DUPFD_CLOEXEC, 0);
        if (fd < 0) throw std::runtime_error("Cannot duplicate model region: " + region.path);
#else
        throw std::invalid_argument("Model regions require Linux/Android LiteRT");
#endif
    }
    ~OwnedRegion() {
#if defined(__linux__)
        if (fd >= 0) close(fd);
#endif
    }
    OwnedRegion(const OwnedRegion&) = delete;
    OwnedRegion& operator=(const OwnedRegion&) = delete;
    int fd = -1;
    const uint64_t offset, size;
};

class Model {
public:
    Model(LiteRtEnvironment env, const std::string& path, int threads, int accelerator,
          std::function<bool()> cancel_check, const OwnedRegion* region)
        : env_(env), cancel_check_(std::move(cancel_check)) {
#if defined(__linux__)
        if (region) {
            check(LiteRtCreateModelFromFd(env, region->fd, static_cast<std::size_t>(region->offset),
                                          static_cast<std::size_t>(region->size), &model_), "loading region " + path);
        } else
#endif
        {
            check(LiteRtCreateModelFromFile(env, path.c_str(), &model_), "loading " + path);
        }
        LiteRtHwAcceleratorSet hardware = kLiteRtHwAcceleratorCpu;
        if (accelerator == SCYLLASBAND_ACCELERATOR_GPU || accelerator == SCYLLASBAND_ACCELERATOR_AUTO) hardware = kLiteRtHwAcceleratorGpu | kLiteRtHwAcceleratorCpu;
        LiteRtStatus status = compile(hardware, threads);
        if (status != kLiteRtStatusOk && accelerator == SCYLLASBAND_ACCELERATOR_AUTO) status = compile(kLiteRtHwAcceleratorCpu, threads);
        if (status != kLiteRtStatusOk) {
            LiteRtDestroyModel(model_);
            check(status, "compiling " + path);
        }
        // CPU callback registration is best-effort on SDKs that cannot support it;
        // the Engine retains pre/post graph cancellation checks on every backend.
        if (accelerator == SCYLLASBAND_ACCELERATOR_CPU && cancel_check_)
            LiteRtSetCompiledModelCancellationFunction(compiled_, this, &Model::poll_cancel);
    }
    ~Model() {
        for (auto& [name, signature] : signatures_) {
            for (LiteRtTensorBuffer buffer : signature.inputs) LiteRtDestroyTensorBuffer(buffer);
            for (LiteRtTensorBuffer buffer : signature.outputs) LiteRtDestroyTensorBuffer(buffer);
        }
        if (compiled_) LiteRtDestroyCompiledModel(compiled_);
        if (model_) LiteRtDestroyModel(model_);
    }

    struct Signature {
        LiteRtParamIndex index = 0;
        std::vector<std::string> input_names;
        std::vector<LiteRtRankedTensorType> input_types;
        LiteRtRankedTensorType output_type{};
        std::vector<LiteRtTensorBuffer> inputs, outputs;
        std::weak_ptr<BindingScope> bound_scope;
    };

    Signature& signature(const std::string& key) {
        auto found = signatures_.find(key);
        if (found != signatures_.end()) return found->second;
        LiteRtParamIndex count = 0;
        check(LiteRtGetNumModelSignatures(model_, &count), "listing signatures");
        for (LiteRtParamIndex i = 0; i < count; ++i) {
            LiteRtSignature handle = nullptr;
            const char* name = nullptr;
            check(LiteRtGetModelSignature(model_, i, &handle), "reading a signature");
            check(LiteRtGetSignatureKey(handle, &name), "reading a signature key");
            if (key != name) continue;
            Signature sig;
            sig.index = i;
            LiteRtParamIndex inputs = 0, outputs = 0;
            check(LiteRtGetNumSignatureInputs(handle, &inputs), "reading inputs");
            for (LiteRtParamIndex k = 0; k < inputs; ++k) {
                const char* input_name = nullptr;
                LiteRtTensor tensor = nullptr;
                LiteRtRankedTensorType type{};
                check(LiteRtGetSignatureInputName(handle, k, &input_name), "reading an input name");
                check(LiteRtGetSignatureInputTensorByIndex(handle, k, &tensor), "reading an input tensor");
                check(LiteRtGetRankedTensorType(tensor, &type), "reading an input type");
                sig.input_names.emplace_back(input_name);
                sig.input_types.push_back(type);
                LiteRtTensorBuffer buffer = nullptr;
                check(LiteRtCreateManagedTensorBuffer(env_, kLiteRtTensorBufferTypeHostMemory, &type, byte_size(type), &buffer), "allocating an input");
                sig.inputs.push_back(buffer);
            }
            check(LiteRtGetNumSignatureOutputs(handle, &outputs), "reading outputs");
            for (LiteRtParamIndex k = 0; k < outputs; ++k) {
                LiteRtTensor tensor = nullptr;
                LiteRtRankedTensorType type{};
                check(LiteRtGetSignatureOutputTensorByIndex(handle, k, &tensor), "reading an output tensor");
                check(LiteRtGetRankedTensorType(tensor, &type), "reading an output type");
                if (k == 0) sig.output_type = type;
                LiteRtTensorBuffer buffer = nullptr;
                check(LiteRtCreateManagedTensorBuffer(env_, kLiteRtTensorBufferTypeHostMemory, &type, byte_size(type), &buffer), "allocating an output");
                sig.outputs.push_back(buffer);
            }
            return signatures_.emplace(key, std::move(sig)).first->second;
        }
        throw std::runtime_error("LiteRT model has no signature '" + key + "'");
    }

    void run(Signature& sig) {
        observed_cancel_.store(false);
        const auto status = LiteRtRunCompiledModel(compiled_, sig.index, sig.inputs.size(), sig.inputs.data(),
                                                   sig.outputs.size(), sig.outputs.data());
        if (observed_cancel_.load() || status == kLiteRtStatusCancelled) throw CancelledError();
        check(status, "running");
    }

    std::mutex mutex;

private:
    static bool poll_cancel(void* data) noexcept {
        auto& self = *static_cast<Model*>(data);
        if (!self.cancel_check_()) return false;
        self.observed_cancel_.store(true);
        return true;
    }

    LiteRtStatus compile(LiteRtHwAcceleratorSet hardware, int threads) {
        LiteRtOptions options = nullptr;
        check(LiteRtCreateOptions(&options), "creating options");
        LiteRtStatus status = LiteRtSetOptionsHardwareAccelerators(options, hardware);
        if (status == kLiteRtStatusOk && threads > 0) {
            // CPU accelerator options are a TOML payload under the "xnnpack" identifier.
            std::string toml = "num_threads = " + std::to_string(threads) + "\n";
            char* payload = new char[toml.size() + 1];
            std::memcpy(payload, toml.c_str(), toml.size() + 1);
            LiteRtOpaqueOptions cpu = nullptr;
            status = LiteRtCreateOpaqueOptions("xnnpack", payload, [](void* data) { delete[] static_cast<char*>(data); }, &cpu);
            if (status == kLiteRtStatusOk) {
                status = LiteRtAddOpaqueOptions(options, cpu);
                // Successful append transfers ownership; failed append leaves it with us.
                if (status != kLiteRtStatusOk) LiteRtDestroyOpaqueOptions(cpu);
            } else {
                delete[] payload;
            }
        }
        if (status == kLiteRtStatusOk) status = LiteRtCreateCompiledModel(env_, model_, options, &compiled_);
        LiteRtDestroyOptions(options);
        return status;
    }

    LiteRtEnvironment env_;
    std::function<bool()> cancel_check_;
    std::atomic<bool> observed_cancel_{false};
    LiteRtModel model_ = nullptr;
    LiteRtCompiledModel compiled_ = nullptr;
    std::map<std::string, Signature> signatures_;
};

class LiteRtGraph final : public Graph {
public:
    LiteRtGraph(std::shared_ptr<Model> model, const std::string& signature, const Json& spec, bool allow_reuse)
        : model_(std::move(model)), allow_reuse_(allow_reuse) {
        std::lock_guard<std::mutex> lock(model_->mutex);
        Model::Signature& sig = model_->signature(signature);
        signature_ = signature;
        std::vector<std::string> contract;
        for (const Json& name : spec.get("inputs").elements()) contract.push_back(name.str());
        if (contract.size() != sig.input_names.size()) throw std::runtime_error("LiteRT signature '" + signature + "' does not match the contract inputs");
        // LiteRT keeps traced argument names when it can, else args_0..N in contract order.
        bool by_name = std::all_of(contract.begin(), contract.end(), [&](const std::string& name) {
            return std::find(sig.input_names.begin(), sig.input_names.end(), name) != sig.input_names.end();
        });
        std::vector<std::size_t> slots(sig.input_names.size());
        for (std::size_t i = 0; i < slots.size(); ++i) slots[i] = i;
        if (!by_name) {
            std::stable_sort(slots.begin(), slots.end(), [&](std::size_t a, std::size_t b) { return arg_index(sig.input_names[a]) < arg_index(sig.input_names[b]); });
        }
        slot_for_contract_.resize(contract.size());
        for (std::size_t c = 0; c < contract.size(); ++c) {
            if (by_name) {
                slot_for_contract_[c] = static_cast<std::size_t>(std::find(sig.input_names.begin(), sig.input_names.end(), contract[c]) - sig.input_names.begin());
            } else {
                slot_for_contract_[c] = slots[c];
            }
        }
    }

    GraphOutput run(const std::vector<TensorView>& inputs) override {
        return run_scoped(inputs, nullptr);
    }

    GraphOutput run_scoped(const std::vector<TensorView>& inputs, const std::shared_ptr<BindingScope>& scope) override {
        std::lock_guard<std::mutex> lock(model_->mutex);
        Model::Signature& sig = model_->signature(signature_);
        const bool reuse = allow_reuse_ && scope && sig.bound_scope.lock() == scope;
        // Invalidate before touching buffers; exceptions and ordinary invocations cannot leave a valid binding.
        sig.bound_scope.reset();
        if (inputs.size() != slot_for_contract_.size() || (scope && scope->varying_inputs > inputs.size()))
            throw std::runtime_error("LiteRT input count does not match signature '" + signature_ + "'");
        const std::size_t writes = reuse ? scope->varying_inputs : inputs.size();
        for (std::size_t c = 0; c < writes; ++c) {
            const std::size_t slot = slot_for_contract_.at(c);
            const TensorView& view = inputs[c];
            const LiteRtRankedTensorType& type = sig.input_types[slot];
            const std::size_t bytes = byte_size(type), count = bytes / element_size(type.element_type);
            std::size_t given = 1;
            for (int64_t dim : view.shape) given *= static_cast<std::size_t>(dim);
            if (given != count) throw std::runtime_error("LiteRT input " + std::to_string(c) + " of '" + signature_ + "' has the wrong size");
            void* host = nullptr;
            check(LiteRtLockTensorBuffer(sig.inputs[slot], &host, kLiteRtTensorBufferLockModeWrite), "locking an input");
            const bool i64_to_i32 = view.type == DType::i64 && type.element_type == kLiteRtElementTypeInt32;
            if (i64_to_i32) {
                for (std::size_t k = 0; k < count; ++k) static_cast<int32_t*>(host)[k] = static_cast<int32_t>(static_cast<const int64_t*>(view.data)[k]);
            } else {
                const bool same = (view.type == DType::f32 && type.element_type == kLiteRtElementTypeFloat32) ||
                                  (view.type == DType::i64 && type.element_type == kLiteRtElementTypeInt64) ||
                                  (view.type == DType::b8 && type.element_type == kLiteRtElementTypeBool);
                if (!same) {
                    LiteRtUnlockTensorBuffer(sig.inputs[slot]);
                    throw std::runtime_error("LiteRT input " + std::to_string(c) + " of '" + signature_ + "' has an unsupported element type");
                }
                std::memcpy(host, view.data, bytes);
            }
            check(LiteRtUnlockTensorBuffer(sig.inputs[slot]), "unlocking an input");
            if (scope) ++scope->input_writes;
        }
        model_->run(sig);
        GraphOutput out;
        for (unsigned d = 0; d < sig.output_type.layout.rank; ++d) out.shape.push_back(sig.output_type.layout.dimensions[d]);
        if (sig.output_type.element_type != kLiteRtElementTypeFloat32) throw std::runtime_error("LiteRT output is not float32");
        out.values.resize(byte_size(sig.output_type) / 4);
        void* host = nullptr;
        check(LiteRtLockTensorBuffer(sig.outputs[0], &host, kLiteRtTensorBufferLockModeRead), "locking the output");
        std::memcpy(out.values.data(), host, out.values.size() * 4);
        check(LiteRtUnlockTensorBuffer(sig.outputs[0]), "unlocking the output");
        if (allow_reuse_ && scope) sig.bound_scope = scope;
        return out;
    }

private:
    std::shared_ptr<Model> model_;
    bool allow_reuse_;
    std::string signature_;
    std::vector<std::size_t> slot_for_contract_;
};

class LiteRtBackend final : public Backend {
public:
    explicit LiteRtBackend(BackendOptions options) : options_(std::move(options)) {
        for (const auto& region : options_.model_regions) {
            if (regions_.count(region.path)) throw std::invalid_argument("Duplicate model region: " + region.path);
            regions_.emplace(region.path, std::make_unique<OwnedRegion>(region));
        }
        options_.model_regions.clear();  // no borrowed descriptors survive initialization
        std::vector<LiteRtEnvOption> env_options;
        auto int_option = [&](LiteRtEnvOptionTag tag, int64_t value) {
            LiteRtEnvOption option{};
            option.tag = tag;
            option.value.type = kLiteRtAnyTypeInt;
            option.value.int_value = value;
            env_options.push_back(option);
        };
        int_option(kLiteRtEnvOptionTagMinLoggerSeverity, 3);  // errors only
        if (options_.accelerator == SCYLLASBAND_ACCELERATOR_CPU) {
            int_option(kLiteRtEnvOptionTagAutoRegisterAccelerators, kLiteRtHwAcceleratorCpu);  // no GPU/NPU plugin loading
        }
        library_dir_ = runtime_library_dir();
        if (!library_dir_.empty()) {
            LiteRtEnvOption option{};
            option.tag = kLiteRtEnvOptionTagRuntimeLibraryDir;
            option.value.type = kLiteRtAnyTypeString;
            option.value.str_value = library_dir_.c_str();
            env_options.push_back(option);
        }
        check(LiteRtCreateEnvironment(static_cast<int>(env_options.size()), env_options.data(), &env_), "creating the environment");
    }
    ~LiteRtBackend() override {
        models_.clear();
        if (env_) LiteRtDestroyEnvironment(env_);
    }
    const char* name() const override { return "litert"; }
    std::string accelerator() const override {
        switch (options_.accelerator) {
            case SCYLLASBAND_ACCELERATOR_GPU: return "gpu";
            case SCYLLASBAND_ACCELERATOR_AUTO: return "auto";
            default: return "cpu";
        }
    }
    bool supports_pipeline() const override {
#if defined(__linux__) && !defined(__ANDROID__) && defined(__x86_64__)
        return options_.accelerator == SCYLLASBAND_ACCELERATOR_CPU;
#else
        return false;
#endif
    }
    bool has_model_region(const std::string& path) const override { return regions_.count(path) != 0; }
    void set_cancel_check(std::function<bool()> predicate) override {
        if (!models_.empty()) throw std::logic_error("Set cancellation before opening LiteRT models");
        cancel_check_ = std::move(predicate);
    }
    std::unique_ptr<Graph> open(const std::string& component, const Json& spec) override {
        const Json& artifact = spec.get("artifacts").get("litert");
        const std::string rel = artifact.get("path").str();
        const std::string path = options_.bundle_dir + "/" + rel;
        const auto region = regions_.find(rel);
        std::shared_ptr<Model>& model = models_[path];
        if (!model) model = std::make_shared<Model>(env_, path, threads(), options_.accelerator, cancel_check_,
                                                     region == regions_.end() ? nullptr : region->second.get());
        std::string signature = artifact.get("signature").str("serving_default");
        try {
            return std::make_unique<LiteRtGraph>(model, signature, spec, options_.accelerator == SCYLLASBAND_ACCELERATOR_CPU);
        } catch (const std::exception& error) {
            throw std::runtime_error("Cannot open " + component + ": " + error.what());
        }
    }

private:
    // LiteRT runs CPU graphs on one thread unless told otherwise; default to up to four.
    int threads() const {
        if (options_.threads > 0) return options_.threads;
        return static_cast<int>(std::max(1u, std::min(4u, std::thread::hardware_concurrency())));
    }

    BackendOptions options_;
    std::function<bool()> cancel_check_;
    std::string library_dir_;
    LiteRtEnvironment env_ = nullptr;
    std::map<std::string, std::unique_ptr<OwnedRegion>> regions_;
    std::map<std::string, std::shared_ptr<Model>> models_;
};

}  // namespace

std::unique_ptr<Backend> make_backend(const BackendOptions& options) { return std::make_unique<LiteRtBackend>(options); }

}  // namespace scyllasband

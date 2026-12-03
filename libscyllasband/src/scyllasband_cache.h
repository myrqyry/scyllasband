// Internal bounded hash-indexed recency cache. Callers serialize access.
#pragma once
#include <cstddef>
#include <list>
#include <string>
#include <unordered_map>
#include <utility>

namespace scyllasband {
template<class T>
class BoundedCache {
    using List = std::list<std::pair<std::string, T>>;
    const std::size_t capacity_;
    const bool touch_;
    List items_;
    std::unordered_map<std::string, typename List::iterator> index_;
public:
    explicit BoundedCache(std::size_t capacity, bool touch = true) : capacity_(capacity), touch_(touch) {}
    BoundedCache(const BoundedCache&) = delete;
    BoundedCache& operator=(const BoundedCache&) = delete;
    std::size_t size() const { return items_.size(); }
    const T* get(const std::string& key) {
        auto found = index_.find(key);
        if (found == index_.end()) return nullptr;
        if (touch_) items_.splice(items_.begin(), items_, found->second);
        return &found->second->second;
    }
    void put(std::string key, T value) {
        if (!capacity_) return;
        auto found = index_.find(key);
        if (found != index_.end()) {
            found->second->second = std::move(value);
            if (touch_) items_.splice(items_.begin(), items_, found->second);
            return;
        }
        items_.emplace_front(std::move(key), std::move(value));
        try {
            index_.emplace(items_.front().first, items_.begin());
        } catch (...) {
            items_.pop_front();
            throw;
        }
        if (items_.size() > capacity_) {
            index_.erase(items_.back().first);
            items_.pop_back();
        }
    }
};
} // namespace scyllasband

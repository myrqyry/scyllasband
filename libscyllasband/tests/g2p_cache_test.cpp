#include "scyllasband_cache.h"
#include <iostream>
#include <stdexcept>
#include <string>

using scyllasband::BoundedCache;
void require(bool value) { if (!value) throw std::runtime_error("Cache contract failed"); }
int main() {
    BoundedCache<int> cache(3);
    cache.put("a", 1); cache.put("b", 2); cache.put("c", 3);
    require(cache.get("a") && *cache.get("a") == 1);
    cache.put("d", 4);
    require(!cache.get("b") && cache.get("a") && cache.size() == 3);
    cache.put("a", 5);
    require(*cache.get("a") == 5 && cache.size() == 3);
    cache.put("e", 6);
    require(!cache.get("c") && cache.get("a"));
    BoundedCache<int> fifo(2, false);
    fifo.put("x", 1); fifo.put("y", 2);
    require(fifo.get("x") != nullptr);
    fifo.put("z", 3);
    require(!fifo.get("x") && fifo.get("y") && fifo.size() == 2);
    BoundedCache<int> off(0);
    off.put("a", 1);
    require(!off.get("a") && off.size() == 0);
    std::cout << "Bounded hash cache: LRU, legacy FIFO, replacement and zero capacity passed\n";
}

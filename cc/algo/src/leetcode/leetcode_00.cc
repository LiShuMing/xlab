#include "../include/fwd.h"

class LRU {
private:
    // list: <key, value>
    std::list<std::pair<int, int>> _cache;

    // map: key -> list iterator
    std::unordered_map<int, std::list<std::pair<int, int>>::iterator> _map;

    // cap
    int _cap = 0;
public:
    LRU(int cap){
        this->_cap = cap;
    }

    int get(int k) {
        auto it = _map.find(k);
        if (it == _map.end()) {
            return -1;
        }
        // move the k to the front
        _cache.splice(_cache.begin(), _cache, it->second);
        return it->second->second;
    }

    void put(int k, int v) {
        // if cap exccees _cap
        if (_map.size() > _cap) {
            // expire the latest
            _expire();
        }

        auto it = _map.find(k);
        if (it == _map.end()) {
            // insert the new key
            _cache.push_front({k, v});
            _map[k] = _cache.begin();
        } else {
            // update the value
            it->second->second = v;
        }
    }

    void print() {
        for (auto& pair : _cache) {
            std::cout << pair.first << "->" << pair.second << ",";
        }
        std::cout << std::endl;
    }

private:
    void _expire() {
        // expir the last one
        auto it = _cache.back();
        _map.erase(it.first);
        _cache.pop_back();
    }
};

int main() {
    LRU cache(5);
    for (int i = 0; i < 5; i++) {
        cache.put(i, i);
    }
    cache.print();

    for (int i = 5; i < 10; i++) {
        cache.put(i, i);
        cache.print();
    }
}
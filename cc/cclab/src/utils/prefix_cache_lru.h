#pragma once

#include <cassert>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <stdexcept>
#include <unordered_map>
#include <utility>
#include <vector>

namespace cclab {

// Constrained LRU cache manager for tree-structured KV cache (PagedAttention / RadixTree).
//
// Invariants:
// 1. Prefix physical dependency requires leaf-to-root eviction: a parent cannot be
//    evicted while any child is still alive in the cache tree.
// 2. A node is directly evictable iff ref_count == 0 && children.empty().
// 3. The intrusive LRU list contains only currently evictable leaf nodes.
// 4. Ancestor locking (locked_children): tracks branches with active requests.
// 5. match_prefix updates last_access and moves evictable leaves to LRU tail in O(1).
template <typename Token>
class PrefixCacheManager {
public:
    struct TreeNode {
        Token token{};
        int num_blocks{0};
        int ref_count{0};
        int locked_children{0};
        uint64_t last_access{0};

        TreeNode* parent{nullptr};
        std::unordered_map<Token, std::unique_ptr<TreeNode>> children;

        TreeNode* prev_lru{nullptr};
        TreeNode* next_lru{nullptr};
        bool in_lru{false};

        TreeNode() = default;
        TreeNode(Token tok, int blocks, TreeNode* p = nullptr, uint64_t access_time = 0)
            : token(std::move(tok)),
              num_blocks(blocks),
              last_access(access_time),
              parent(p) {}

        [[nodiscard]] bool IsLocked() const {
            return ref_count > 0 || locked_children > 0;
        }

        [[nodiscard]] bool IsEvictable() const {
            return ref_count == 0 && children.empty();
        }
    };

    PrefixCacheManager() {
        head_.next_lru = &tail_;
        tail_.prev_lru = &head_;
        root_ = std::make_unique<TreeNode>();
    }

    ~PrefixCacheManager() {
        // Clear children before LRU dummy nodes destruct
        root_->children.clear();
    }

    PrefixCacheManager(const PrefixCacheManager&) = delete;
    PrefixCacheManager& operator=(const PrefixCacheManager&) = delete;
    PrefixCacheManager(PrefixCacheManager&&) = delete;
    PrefixCacheManager& operator=(PrefixCacheManager&&) = delete;

    [[nodiscard]] TreeNode* Root() const { return root_.get(); }
    [[nodiscard]] int TotalCachedBlocks() const { return total_cached_blocks_; }
    [[nodiscard]] int EvictableBlocks() const { return evictable_blocks_; }

    // Descends the prefix tree matching tokens, updating access timestamps.
    // Returns {longest_matched_node, matched_length}.
    std::pair<TreeNode*, size_t> MatchPrefix(const std::vector<Token>& tokens) {
        TreeNode* curr = root_.get();
        size_t matched_len = 0;
        for (const auto& tok : tokens) {
            auto it = curr->children.find(tok);
            if (it == curr->children.end()) {
                break;
            }
            curr = it->second.get();
            ++matched_len;
            TouchNode(curr);
        }
        return {curr, matched_len};
    }

    // Inserts a single child under parent.
    TreeNode* InsertChild(TreeNode* parent, const Token& token, int num_blocks) {
        if (parent == nullptr) {
            throw std::invalid_argument("parent cannot be null");
        }
        auto it = parent->children.find(token);
        if (it != parent->children.end()) {
            TouchNode(it->second.get());
            return it->second.get();
        }

        if (parent->in_lru) {
            RemoveFromLru(parent);
        }

        auto child = std::make_unique<TreeNode>(
            token, num_blocks, parent, ++time_counter_);
        TreeNode* raw_child = child.get();
        parent->children.emplace(token, std::move(child));
        total_cached_blocks_ += num_blocks;

        // Newly added leaf with ref_count == 0 is evictable.
        PushBackLru(raw_child);
        return raw_child;
    }

    // Inserts a sequence of tokens starting from from_node.
    TreeNode* InsertSequence(TreeNode* from_node, const std::vector<Token>& tokens,
                             int blocks_per_token = 1) {
        TreeNode* curr = from_node;
        for (const auto& tok : tokens) {
            curr = InsertChild(curr, tok, blocks_per_token);
        }
        return curr;
    }

    // Locks a node for an active inference request.
    void IncRef(TreeNode* node) {
        if (node == nullptr || node == root_.get()) {
            return;
        }

        const bool was_locked = node->IsLocked();
        ++node->ref_count;

        if (node->in_lru) {
            RemoveFromLru(node);
        }

        if (!was_locked) {
            TreeNode* p = node->parent;
            while (p != nullptr && p != root_.get()) {
                const bool p_was_locked = p->IsLocked();
                ++p->locked_children;
                if (p->in_lru) {
                    RemoveFromLru(p);
                }
                if (p_was_locked) {
                    // Ancestor already had locked descendants; stop early.
                    break;
                }
                p = p->parent;
            }
        }
    }

    // Unlocks a node when an active inference request completes.
    void DecRef(TreeNode* node) {
        if (node == nullptr || node == root_.get()) {
            return;
        }
        if (node->ref_count <= 0) {
            throw std::runtime_error("DecRef called on node with ref_count <= 0");
        }

        --node->ref_count;
        const bool now_unlocked = !node->IsLocked();

        if (node->IsEvictable() && !node->in_lru) {
            PushBackLru(node);
        }

        if (now_unlocked) {
            TreeNode* p = node->parent;
            while (p != nullptr && p != root_.get()) {
                --p->locked_children;
                if (p->IsLocked()) {
                    // Ancestor is still locked by another branch or own ref_count.
                    break;
                }
                if (p->IsEvictable() && !p->in_lru) {
                    PushBackLru(p);
                }
                p = p->parent;
            }
        }
    }

    // Evicts at least target_blocks from LRU head (oldest evictable leaves).
    // Returns the number of blocks actually freed.
    int Evict(int target_blocks) {
        int freed = 0;
        while (freed < target_blocks && head_.next_lru != &tail_) {
            TreeNode* victim = head_.next_lru;
            assert(victim != nullptr);
            assert(victim->IsEvictable());

            // 1. Remove from LRU list.
            RemoveFromLru(victim);

            // 2. Free physical block counter.
            freed += victim->num_blocks;
            total_cached_blocks_ -= victim->num_blocks;

            // 3. Detach and delete from parent.
            TreeNode* parent = victim->parent;
            if (parent != nullptr) {
                const Token victim_token = victim->token;
                parent->children.erase(victim_token); // victim memory freed here

                // 4. If parent now has no children and is unlocked, it becomes evictable!
                if (parent != root_.get() && parent->IsEvictable() && !parent->in_lru) {
                    PushBackLru(parent);
                }
            }
        }
        return freed;
    }

private:
    void RemoveFromLru(TreeNode* node) {
        if (!node->in_lru) {
            return;
        }
        TreeNode* prev = node->prev_lru;
        TreeNode* next = node->next_lru;
        prev->next_lru = next;
        next->prev_lru = prev;

        node->prev_lru = nullptr;
        node->next_lru = nullptr;
        node->in_lru = false;
        evictable_blocks_ -= node->num_blocks;
    }

    void PushBackLru(TreeNode* node) {
        if (node->in_lru || node == root_.get()) {
            return;
        }
        TreeNode* prev = tail_.prev_lru;
        prev->next_lru = node;
        node->prev_lru = prev;
        node->next_lru = &tail_;
        tail_.prev_lru = node;

        node->in_lru = true;
        evictable_blocks_ += node->num_blocks;
    }

    void TouchNode(TreeNode* node) {
        node->last_access = ++time_counter_;
        if (node->in_lru) {
            RemoveFromLru(node);
            PushBackLru(node);
        }
    }

    std::unique_ptr<TreeNode> root_;
    TreeNode head_;
    TreeNode tail_;

    uint64_t time_counter_{0};
    int total_cached_blocks_{0};
    int evictable_blocks_{0};
};

} // namespace cclab

#pragma once

#include <algorithm>
#include <atomic>
#include <bitset>
#include <cassert>
#include <chrono>
#include <cmath>
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <functional>
#include <future>
#include <iostream>
#include <limits>
#include <list>
#include <map>
#include <memory>
#include <mutex>
#include <numeric>
#include <queue>
#include <set>
#include <sstream>
#include <stack>
#include <string>
#include <thread>
#include <unordered_map>
#include <unordered_set>
#include <vector>

// single linked list
struct ListNode {
    int val;
    ListNode* next;
    ListNode() : val(0), next(nullptr) {}
    ListNode(int x) : val(x), next(nullptr) {}
    ListNode(int x, ListNode* next) : val(x), next(next) {}
};

// binary tree
struct TreeNode {
    int val;
    TreeNode* left;
    TreeNode* right;
    TreeNode() : val(0), left(nullptr), right(nullptr) {}
    TreeNode(int x) : val(x), left(nullptr), right(nullptr) {}
    TreeNode(int x, TreeNode* left, TreeNode* right) : val(x), left(left), right(right) {}
};

// n-ary tree
struct NaryTreeNode {
    int val;
    std::vector<NaryTreeNode*> children;
    NaryTreeNode() : val(0), children() {}
    NaryTreeNode(int x) : val(x), children() {}
    NaryTreeNode(int x, std::vector<NaryTreeNode*> children)
            : val(x), children(std::move(children)) {}
};

template <typename T>
std::string strJoin(const std::vector<T>& v, const std::string& delimiter) {
    std::stringstream ss;
    ss.precision(10);
    ss.setf(std::ios::fixed, std::ios::floatfield);
    for (size_t i = 0; i < v.size(); i++) {
        if (i != 0) {
            ss << delimiter;
        }
        ss << v[i];
    }
    return ss.str();
}

template <typename T>
void printVector(const std::vector<T>& v) {
    for (const auto& elem : v) {
        std::cout << elem << " ";
    }
    std::cout << std::endl;
}

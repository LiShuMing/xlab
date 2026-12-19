#pragma once

#include <algorithm>
#include <atomic>
#include <bitset>
#include <cassert>
#include <chrono>
#include <climits>
#include <cmath>
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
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
using namespace std;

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
    vector<NaryTreeNode*> children;
    NaryTreeNode() : val(0), children(vector<NaryTreeNode*>()) {}
    NaryTreeNode(int x) : val(x), children(vector<NaryTreeNode*>()) {}
    NaryTreeNode(int x, vector<NaryTreeNode*> children) : val(x), children(children) {}
};

template <typename T>
string strJoin(const vector<T>& v, const string& delimiter) {
    stringstream ss;
    ss.precision(10);
    ss.setf(ios::fixed, ios::floatfield);
    for (int i = 0; i < v.size(); i++) {
        if (i != 0) {
            ss << delimiter;
        }
        ss << v[i];
    }
    return ss.str();
}

template <typename T>
void printVector(const vector<T>& v) {
    for (const auto& elem : v) {
        std::cout << elem << " ";
    }
    std::cout << std::endl;
}

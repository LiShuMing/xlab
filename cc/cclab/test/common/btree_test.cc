#include "common/btree/btree.h"

#include <gtest/gtest.h>

#include <atomic>
#include <cstring>
#include <functional>
#include <iostream>
#include <list>
#include <map>
#include <queue>
#include <shared_mutex>
#include <string>
#include <vector>

#include "common/btree/map.h"
#include "common/btree/set.h"

using namespace std;

namespace test {

// Basic Test
class BTreeTest : public testing::Test {};

TEST_F(BTreeTest, TestSet) {
    btree::set<int32_t> s;
    for (int i = 0; i < 10; i++) {
        s.insert(i);
        s.insert(i);
    }
    GTEST_ASSERT_EQ(s.size(), 10);
    for (int i = 0; i < 10; i++) {
        GTEST_ASSERT_EQ(s.count(i), 1);
    }
}

TEST_F(BTreeTest, TestMap) {
    btree::map<int32_t, int32_t> s;
    for (int i = 0; i < 10; i++) {
        s.emplace(i, i);
        s.emplace(i, i);
    }
    GTEST_ASSERT_EQ(s.size(), 10);
    for (int i = 0; i < 10; i++) {
        GTEST_ASSERT_EQ(s[i], i);
    }
}
} // namespace test

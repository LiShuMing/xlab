#pragma once

#include <stdbool.h>
#include <stdint.h>

#define MAX_THREADS 64

typedef struct {
    const char *name;
    const char *perfbook_ref;
    const char *category;
    bool supports_limit;
    bool exact_limit;
    bool exact_read;
} counter_info_t;

counter_info_t counter_info(void);
void           counter_global_init(uint64_t limit, uint64_t batch_size);
void           counter_global_destroy(void);
void           counter_thread_register(int tid);
void           counter_thread_unregister(int tid);

bool           counter_add(uint64_t delta);
bool           counter_sub(uint64_t delta);
uint64_t       counter_read(void);

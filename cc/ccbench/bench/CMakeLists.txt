add_library(bench_lib
    common/bench_v2.cpp
)

# Auto-detect all benchmark files from bench/
file(GLOB BENCHMARKS LIST_DIRECTORIES false CONFIGURE_DEPENDS "bench_*.cpp")
message(STATUS "Auto-detected benchmarks: ${BENCHMARKS}")

foreach(src ${BENCHMARKS})
    get_filename_component(exe ${src} NAME_WE)
    add_executable(${exe} ${src})
    target_link_libraries(${exe} PRIVATE benchmark::benchmark Threads::Threads bench_lib)
    list(APPEND benchmarks_deps ${exe})
endforeach()

add_custom_target(bench DEPENDS ${benchmarks_deps})

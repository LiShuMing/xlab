include_guard(GLOBAL)
include(FetchContent)

option(VELA_FETCH_DEPENDENCIES "Download pinned test and benchmark dependencies" OFF)
option(VELA_BUILD_BENCHMARKS "Build optional benchmarks" OFF)
option(TINYKV_SANITIZE "Enable address and undefined behavior sanitizers" OFF)
set(VELA_GTEST_SOURCE_DIR "" CACHE PATH "Optional local GoogleTest source directory")
set(VELA_BENCHMARK_SOURCE_DIR "" CACHE PATH "Optional local Google Benchmark source directory")

if(MSVC AND TINYKV_SANITIZE)
    message(FATAL_ERROR "TINYKV_SANITIZE currently requires GCC or Clang")
endif()

function(vela_require_googletest)
    if(TARGET GTest::gtest_main)
        return()
    endif()
    set(gtest_force_shared_crt ON CACHE BOOL "Shared MSVC runtime" FORCE)
    set(INSTALL_GTEST OFF CACHE BOOL "Disable dependency installation" FORCE)
    if(VELA_GTEST_SOURCE_DIR AND EXISTS "${VELA_GTEST_SOURCE_DIR}/CMakeLists.txt")
        add_subdirectory("${VELA_GTEST_SOURCE_DIR}"
            "${CMAKE_BINARY_DIR}/thirdparty/googletest" EXCLUDE_FROM_ALL)
        return()
    endif()
    find_package(GTest CONFIG QUIET)
    if(NOT TARGET GTest::gtest_main)
        if(NOT VELA_FETCH_DEPENDENCIES)
            message(FATAL_ERROR
                "Install GoogleTest, pass -DVELA_GTEST_SOURCE_DIR=<path>, or set -DVELA_FETCH_DEPENDENCIES=ON")
        endif()
        FetchContent_Declare(googletest
            GIT_REPOSITORY https://github.com/google/googletest.git
            GIT_TAG b514bdc898e2951020cbdca1304b75f5950d1f59
            UPDATE_DISCONNECTED TRUE)
        FetchContent_MakeAvailable(googletest)
    endif()
endfunction()

function(vela_require_benchmark)
    if(TARGET benchmark::benchmark)
        return()
    endif()
    set(BENCHMARK_ENABLE_TESTING OFF CACHE BOOL "Disable benchmark tests" FORCE)
    set(BENCHMARK_ENABLE_INSTALL OFF CACHE BOOL "Disable benchmark installation" FORCE)
    if(VELA_BENCHMARK_SOURCE_DIR AND EXISTS "${VELA_BENCHMARK_SOURCE_DIR}/CMakeLists.txt")
        add_subdirectory("${VELA_BENCHMARK_SOURCE_DIR}"
            "${CMAKE_BINARY_DIR}/thirdparty/benchmark" EXCLUDE_FROM_ALL)
        return()
    endif()
    find_package(benchmark CONFIG QUIET)
    if(NOT TARGET benchmark::benchmark)
        if(NOT VELA_FETCH_DEPENDENCIES)
            message(FATAL_ERROR
                "Install Google Benchmark, pass -DVELA_BENCHMARK_SOURCE_DIR=<path>, or set -DVELA_FETCH_DEPENDENCIES=ON")
        endif()
        FetchContent_Declare(benchmark
            GIT_REPOSITORY https://github.com/google/benchmark.git
            GIT_TAG c58e6d0710581e3a08d65c349664128a8d9a2461
            UPDATE_DISCONNECTED TRUE)
        FetchContent_MakeAvailable(benchmark)
    endif()
endfunction()

function(vela_target_defaults target)
    target_compile_features(${target} PUBLIC cxx_std_20)
    if(MSVC)
        target_compile_options(${target} PRIVATE /W4 /permissive- /utf-8 /Zc:__cplusplus)
        target_compile_definitions(${target} PUBLIC NOMINMAX WIN32_LEAN_AND_MEAN)
    else()
        target_compile_options(${target} PRIVATE -Wall -Wextra -Wpedantic
            -Werror=return-type -Werror=uninitialized)
        if(TINYKV_SANITIZE)
            target_compile_options(${target} PUBLIC -fsanitize=address,undefined
                -fno-omit-frame-pointer -fno-sanitize-recover=all)
            target_link_options(${target} PUBLIC -fsanitize=address,undefined)
        endif()
    endif()
endfunction()

include_guard(GLOBAL)
include(FetchContent)

option(VELA_FETCH_DEPENDENCIES "Download pinned test and benchmark dependencies" OFF)
option(VELA_BUILD_BENCHMARKS "Build optional benchmarks" OFF)

function(vela_require_googletest)
    if(TARGET GTest::gtest_main)
        return()
    endif()
    find_package(GTest CONFIG QUIET)
    if(NOT TARGET GTest::gtest_main)
        if(NOT VELA_FETCH_DEPENDENCIES)
            message(FATAL_ERROR "Install GoogleTest or set VELA_FETCH_DEPENDENCIES=ON")
        endif()
        set(gtest_force_shared_crt ON CACHE BOOL "Shared MSVC runtime" FORCE)
        set(INSTALL_GTEST OFF CACHE BOOL "Disable dependency installation" FORCE)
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
    find_package(benchmark CONFIG QUIET)
    if(NOT TARGET benchmark::benchmark)
        if(NOT VELA_FETCH_DEPENDENCIES)
            message(FATAL_ERROR "Install Google Benchmark or set VELA_FETCH_DEPENDENCIES=ON")
        endif()
        set(BENCHMARK_ENABLE_TESTING OFF CACHE BOOL "Disable benchmark tests" FORCE)
        set(BENCHMARK_ENABLE_INSTALL OFF CACHE BOOL "Disable benchmark installation" FORCE)
        FetchContent_Declare(benchmark
            GIT_REPOSITORY https://github.com/google/benchmark.git
            GIT_TAG 96afad55c79e02f5dfca1374e772c2be72ba631b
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
    endif()
endfunction()

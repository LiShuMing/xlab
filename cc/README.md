# C++ Code Collection

A collection of C++ projects, experiments, and reference implementations covering algorithms, data structures, system programming, and more.

## Submodules

### Core Projects

- **[algo/](algo/README.md)** - Algorithm implementations including LeetCode solutions, LCR problems, and common algorithm patterns
- **[cclab/](cclab/README.md)** - C++ laboratory with data structures, benchmarks, and utilities
- **[srlab/](srlab/README.md)** - CMake-based C++ project scaffold with third-party dependencies

Topic-level experiments previously under `cc/` now live under `labs/`:
- **[labs/interpreter/](../labs/interpreter/README.md)** - Custom interpreter and self-hosting C interpreter experiments
- **[labs/async-io/](../labs/async-io/README.md)** - Linux `io_uring` wrapper and dual-backend async I/O server

### Third-Party Dependencies

The `thirdparty/` directory contains various third-party libraries and dependencies used across projects.

## Reference Links

### Libraries

- [cpp-httplib](https://github.com/yhirose/cpp-httplib)
- [taskflow](https://github.com/taskflow/taskflow)
- [parallel-hashmap](https://github.com/greg7mdp/parallel-hashmap)
- [libchef](https://github.com/q191201771/libchef)

### External Repositories
- git clone git@github.com:TheAlgorithms/C-Plus-Plus.git
- git clone git@github.com:sgmarz/osblog.git
- git clone git@github.com:baidu/babylon.git
- git clone git@github.com:tontinton/dbeel.git
- git clone git@github.com:simd-everywhere/simde.git

## Directory Structure

```
cc/
├── algo/              # Algorithm implementations
├── ccbench/           # Microbenchmarks
├── cclab/             # C++ lab experiments
├── extentions/        # GDB / editor extensions
├── projects/          # Historical personal C++ projects
├── srlab/             # CMake scaffold project
├── thirdparty/        # Third-party dependencies
└── tools/             # C++ helper scripts
```

## Getting Started

Each submodule has its own README with specific build and usage instructions. Navigate to the submodule directory and refer to its README.md for details.

## Requirements

- C++17/20 compiler (GCC or Clang)
- CMake 3.12+ (for most projects)
- Linux (for io_uring)
- Python 3.x (for cpython module)

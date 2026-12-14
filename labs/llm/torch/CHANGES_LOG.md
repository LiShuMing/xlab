# Changes Log

All notable changes to this project will be documented in this file.

## [Unreleased]

### Task 1: Project Setup
- Created TASKS.md for task tracking
- Created CHANGES_LOG.md for change tracking

### Task 2-3: Interface-First Architecture & Strong Typing
- Added `micrograd/interfaces/` with abstract base classes:
  - `ValueInterface`: Defines contract for autograd values
  - `ModuleInterface`: Base class for neural network components
  - `OptimizerInterface`: Base class for optimizers
- Rewrote `engine.py` with strict type hints and English comments
- Rewrote `nn.py` with strict type hints and English comments
- Rewrote `optim.py` with strict type hints and English comments
- Rewrote `utils.py` with strict type hints and English comments
- Rewrote `tests/test_micrograd.py` with type hints

### Improvements
- All functions have explicit type annotations
- All comments are in English
- Comprehensive docstrings for all public APIs
- Interface-first design with clear separation of concerns

### Task 4: Interactive Source-Code Learning Notebooks
- Added `notebooks/01_tensor_storage_and_numpy_bridge.ipynb` (Tensor/Storage memory layout, NumPy/DLPack zero-copy bridge, `c10::Dispatcher`, `__torch_dispatch__` tracer)
- Added `notebooks/02_autograd_source_micrograd_vs_pytorch.ipynb` (`micrograd` vs PyTorch Autograd DAG, `torch.autograd.Function`, `gradcheck`, `VersionCounter`, `grad_mode`)
- Added `notebooks/03_nn_module_optim_and_fx_source.ipynb` (`nn.Module.__setattr__`, `TorchDispatchMode` tracing, `Optimizer` internals, `torch.fx` / `make_fx` IR and graph pass)
- Added `scripts/run_jupyter.sh` and `.gitignore` for local JupyterLab execution

## Next Steps
- Rewrite tutorials with strong typing
- Create ARCHITECTURE.md documentation
- Run mypy for type checking

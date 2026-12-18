"""Benchmark datasets — auto-import all registered datasets.

Importing this package registers all dataset classes in the global REGISTRY.
"""

from llm_benchmark.datasets import (
    gsm8k_dataset,  # noqa: F401
    humaneval_dataset,  # noqa: F401
    math_dataset,  # noqa: F401
    mbpp_dataset,  # noqa: F401
)
from llm_benchmark.datasets.base import (  # noqa: F401
    REGISTRY,
    Dataset,
    build_dataset,
    list_datasets,
    register_dataset,
)

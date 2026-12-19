"""
Interface definitions for micrograd.

This module defines abstract base classes that specify the contracts
for all micrograd components. Implementation modules should inherit
from these interfaces.
"""

from .module import ModuleInterface
from .optimizer import OptimizerInterface
from .value import ValueInterface

__all__ = ["ValueInterface", "ModuleInterface", "OptimizerInterface"]

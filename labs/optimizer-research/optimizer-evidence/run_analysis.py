#!/usr/bin/env python3
"""Compatibility script for the installed vela_optimizer_evidence command."""

from vela_optimizer_evidence.cli import analyze_engine, main

__all__ = ["analyze_engine", "main"]

if __name__ == "__main__":
    raise SystemExit(main())

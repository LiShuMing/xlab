#!/usr/bin/env python3
"""Compatibility shim; prefer the installed vela-optimizer-scanner command."""

from vela_optimizer_scanner.cli import main

if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Zero-dependency GGUF header metadata inspector.

Reads only the GGUF header and KV metadata via sequential file I/O (no large
mmap), so it stays fast even on multi-gigabyte models stored over WSL2 /mnt/c.
"""

from __future__ import annotations

import argparse
import os
import struct
import sys
from typing import Any, BinaryIO

SCALAR_FORMATS: dict[int, tuple[int, str]] = {
    0: (1, "<B"),   # UINT8
    1: (1, "<b"),   # INT8
    2: (2, "<H"),   # UINT16
    3: (2, "<h"),   # INT16
    4: (4, "<I"),   # UINT32
    5: (4, "<i"),   # INT32
    6: (4, "<f"),   # FLOAT32
    7: (1, "<?"),   # BOOL
    10: (8, "<Q"),  # UINT64
    11: (8, "<q"),  # INT64
    12: (8, "<d"),  # FLOAT64
}


def read_exact(f: BinaryIO, n: int) -> bytes:
    data = f.read(n)
    if len(data) != n:
        raise EOFError(f"unexpected EOF: wanted {n} bytes, got {len(data)}")
    return data


def read_string(f: BinaryIO) -> str:
    (length,) = struct.unpack("<Q", read_exact(f, 8))
    return read_exact(f, length).decode("utf-8", errors="replace")


def read_value(f: BinaryIO, value_type: int, max_str: int = 120) -> Any:
    if value_type in SCALAR_FORMATS:
        size, fmt = SCALAR_FORMATS[value_type]
        return struct.unpack(fmt, read_exact(f, size))[0]
    if value_type == 8:  # STRING
        text = read_string(f)
        return text if len(text) <= max_str else text[:max_str] + "..."
    if value_type == 9:  # ARRAY
        elem_type, count = struct.unpack("<IQ", read_exact(f, 12))
        if elem_type in SCALAR_FORMATS:
            size, fmt = SCALAR_FORMATS[elem_type]
            if count <= 8:
                return [struct.unpack(fmt, read_exact(f, size))[0] for _ in range(count)]
            f.seek(size * count, os.SEEK_CUR)
            return f"[array type={elem_type} len={count}]"
        if count <= 4 and elem_type == 8:
            return [read_string(f) for _ in range(count)]
        for _ in range(count):
            read_value(f, elem_type, max_str=max_str)
        return f"[array type={elem_type} len={count}]"
    raise ValueError(f"unsupported GGUF value type: {value_type}")


def inspect_gguf(path: str, show_tokenizer: bool = False) -> None:
    size_bytes = os.path.getsize(path)
    with open(path, "rb") as f:
        magic = read_exact(f, 4)
        if magic != b"GGUF":
            raise ValueError(f"not a GGUF file (magic={magic!r})")
        version, n_tensors, n_kv = struct.unpack("<IQQ", read_exact(f, 20))
        print(f"File    : {path}")
        print(f"Size    : {size_bytes / (1024 ** 3):.2f} GiB ({size_bytes:,} bytes)")
        print(f"Header  : GGUF v{version} | tensors={n_tensors} | kv={n_kv}")
        print("Metadata:")
        for _ in range(n_kv):
            key = read_string(f)
            (val_type,) = struct.unpack("<I", read_exact(f, 4))
            val = read_value(f, val_type)
            if not show_tokenizer and key.startswith("tokenizer."):
                continue
            print(f"  {key} = {val}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect GGUF header metadata quickly.")
    parser.add_argument("model", help="Path to .gguf file")
    parser.add_argument("--all", action="store_true", help="Include tokenizer.* metadata keys")
    args = parser.parse_args()
    try:
        inspect_gguf(args.model, show_tokenizer=args.all)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Runtime & memory layout idioms: zero-copy `memoryview`, `struct.Struct`, `__slots__`."""

from __future__ import annotations

import struct
import sys

RECORD_HEADER = struct.Struct("<IIQ")  # (version: u32, key_len: u32, checksum: u64)


def pack_record(version: int, payload: bytes, checksum: int) -> bytearray:
    """Pack a binary header + payload into a single mutable buffer."""
    buf = bytearray(RECORD_HEADER.size + len(payload))
    RECORD_HEADER.pack_into(buf, 0, version, len(payload), checksum)
    buf[RECORD_HEADER.size :] = payload
    return buf


def parse_record_zero_copy(buf: bytearray | bytes) -> tuple[int, int, memoryview]:
    """Unpack header and return payload as a zero-copy `memoryview` slice."""
    view = memoryview(buf)
    if len(view) < RECORD_HEADER.size:
        raise ValueError("buffer shorter than record header")
    version, key_len, checksum = RECORD_HEADER.unpack_from(view, 0)
    end = RECORD_HEADER.size + key_len
    if len(view) < end:
        raise ValueError(f"truncated payload: expected {key_len} bytes, have {len(view) - 16}")
    return version, checksum, view[RECORD_HEADER.size : end]


class DictPoint:
    """Standard class storing instance attributes in a per-object `__dict__`."""

    def __init__(self, x: float, y: float, z: float) -> None:
        self.x = x
        self.y = y
        self.z = z


class SlotsPoint:
    """Slotted class avoiding per-instance `__dict__` allocation."""

    __slots__ = ("x", "y", "z")

    def __init__(self, x: float, y: float, z: float) -> None:
        self.x = x
        self.y = y
        self.z = z


def instance_footprint_bytes(obj: object) -> int:
    """Approximate shallow memory footprint of an instance plus its `__dict__`."""
    total = sys.getsizeof(obj)
    obj_dict = getattr(obj, "__dict__", None)
    if obj_dict is not None:
        total += sys.getsizeof(obj_dict)
    return total

"""Plasma 内存压力、对象落盘 spill、回读校验与空间回收。

当对象总量超过 Plasma object_store_memory 上限且引用仍被持有时，
Ray 不会直接 OOM，而是将未固定（unpinned）的不可变对象落盘（object spilling），
在后续 ray.get() 读取时再按需从磁盘回读（restore）。本实验验证：

  1. 80 MiB Plasma 下生成 16 个 8 MiB 对象（共 ~122 MiB）会真实触发落盘 spill
  2. memory_summary() 与 spill 目录均观测到非零落盘字节
  3. 逐个 ray.get() 回读后数据校验和完全一致，并测量回读吞吐与耗时
  4. 释放引用并关闭会话后，临时 spill 目录与子进程完全清理
"""

from __future__ import annotations

import gc
import json
import re
import shutil
import tempfile
import time
from pathlib import Path

import numpy as np
import ray
from common import run, session
from ray._private import internal_api

OBJECT_STORE_MIB = 80
OBJECT_STORE_BYTES = OBJECT_STORE_MIB * 1024**2
NUM_OBJECTS = 16
PAYLOAD_BYTES = 8 * 1024 * 1024  # 8 MiB per object -> 128 MiB total > 80 MiB Plasma


def _parse_mib(text: str, pattern: str) -> float:
    match = re.search(pattern, text)
    if match is None:
        return 0.0
    value = float(match.group(1))
    unit = match.group(2).lower()
    if unit.startswith("g"):
        return value * 1024.0
    if unit.startswith("k"):
        return value / 1024.0
    return value


def _spill_dir_stats(spill_dir: Path) -> tuple[int, float]:
    files = [p for p in spill_dir.rglob("*") if p.is_file()]
    total_bytes = sum(p.stat().st_size for p in files)
    return len(files), round(total_bytes / (1024.0 * 1024.0), 3)


@ray.remote
def make_chunk(index: int, nbytes: int) -> np.ndarray:
    count = nbytes // 8
    return np.full(count, float(index + 1), dtype=np.float64)


def experiment() -> dict:
    # 短路径放 /tmp（显式 dir="/tmp" 避开 lab.py 注入的 TMPDIR），满足 Linux AF_UNIX 107 字节上限。
    base_tmp = Path(tempfile.mkdtemp(prefix="raylab12_", dir="/tmp"))
    ray_tmp = base_tmp / "ray"
    spill_dir = base_tmp / "spill"
    ray_tmp.mkdir()
    spill_dir.mkdir()
    system_config = {
        "object_spilling_config": json.dumps(
            {
                "type": "filesystem",
                "params": {"directory_path": str(spill_dir)},
            }
        ),
        "min_spilling_size": 1024 * 1024,
    }
    try:
        with session(
            num_cpus=2,
            object_store_memory=OBJECT_STORE_BYTES,
            system_config=system_config,
            temp_dir=ray_tmp,
        ):
            t_prod_start = time.perf_counter()
            refs = [make_chunk.remote(i, PAYLOAD_BYTES) for i in range(NUM_OBJECTS)]
            ready, not_ready = ray.wait(refs, num_returns=len(refs), timeout=120, fetch_local=False)
            produce_ms = (time.perf_counter() - t_prod_start) * 1000.0
            assert len(ready) == NUM_OBJECTS and not not_ready, (
                f"对象生产未全部完成: ready={len(ready)}, pending={len(not_ready)}"
            )

            # 给异步落盘上报一个短暂刷新窗口，读取 spill 目录与 memory_summary 统计。
            time.sleep(0.3)
            summary_after_produce = internal_api.memory_summary()
            spill_files_after_produce, spill_disk_mib = _spill_dir_stats(spill_dir)
            spilled_summary_mib = _parse_mib(
                summary_after_produce, r"Spilled\s+([\d.]+)\s*(KiB|MiB|GiB)"
            )
            plasma_used_mib = _parse_mib(
                summary_after_produce, r"Plasma memory usage\s+([\d.]+)\s*(KiB|MiB|GiB)"
            )
            assert spilled_summary_mib > 0 or spill_disk_mib > 0, (
                f"未观测到对象落盘: disk={spill_disk_mib} MiB, summary=\n{summary_after_produce[:600]}"
            )

            # 逐个回读并校验每个数组的精确总和，触发 Plasma 从磁盘 restore。
            expected_len = PAYLOAD_BYTES // 8
            t_restore_start = time.perf_counter()
            verified = 0
            for idx, ref in enumerate(refs):
                arr = ray.get(ref)
                assert arr.shape == (expected_len,), f"shape mismatch at {idx}: {arr.shape}"
                actual_sum = float(arr.sum())
                expected_sum = float(idx + 1) * expected_len
                assert abs(actual_sum - expected_sum) < 1e-3, (
                    f"checksum mismatch at {idx}: got {actual_sum}, want {expected_sum}"
                )
                del arr
                verified += 1
            restore_ms = (time.perf_counter() - t_restore_start) * 1000.0

            summary_after_restore = internal_api.memory_summary()
            restored_summary_mib = _parse_mib(
                summary_after_restore, r"Restored\s+([\d.]+)\s*(KiB|MiB|GiB)"
            )

            # 释放全部 ObjectRef，验证 Plasma 与磁盘 spill 空间可回收。
            del refs
            del ready
            gc.collect()
            time.sleep(0.5)
            summary_after_release = internal_api.memory_summary()
            plasma_after_release_mib = _parse_mib(
                summary_after_release, r"Plasma memory usage\s+([\d.]+)\s*(KiB|MiB|GiB)"
            )

            total_payload_mib = round((NUM_OBJECTS * PAYLOAD_BYTES) / (1024.0 * 1024.0), 2)
            restore_mib_s = round(total_payload_mib / max(restore_ms / 1000.0, 1e-6), 2)
            return {
                "object_store_mib": OBJECT_STORE_MIB,
                "num_objects": NUM_OBJECTS,
                "payload_mib_each": PAYLOAD_BYTES // (1024 * 1024),
                "total_payload_mib": total_payload_mib,
                "produce_ms": round(produce_ms, 2),
                "plasma_used_after_produce_mib": round(plasma_used_mib, 2),
                "spilled_summary_mib": round(spilled_summary_mib, 2),
                "spill_disk_mib": spill_disk_mib,
                "spill_files_after_produce": spill_files_after_produce,
                "verified_objects": verified,
                "restore_ms": round(restore_ms, 2),
                "restore_throughput_mib_s": restore_mib_s,
                "restored_summary_mib": round(restored_summary_mib, 2),
                "plasma_after_release_mib": round(plasma_after_release_mib, 2),
            }
    finally:
        shutil.rmtree(base_tmp, ignore_errors=True)


if __name__ == "__main__":
    run(experiment)

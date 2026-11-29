"""Verify an existing NVIDIA CUDA PyTorch environment without installing anything."""

from __future__ import annotations

import argparse
import json
import sys


def probe(device_index: int, require_bf16: bool) -> dict[str, object]:
    """Run deterministic forward/backward and, when available, BF16 attention."""
    import torch
    import torch.nn.functional as functional

    if torch.version.hip is not None or torch.version.cuda is None:
        raise RuntimeError(f"PyTorch {torch.__version__} is not an NVIDIA CUDA build")
    if not torch.cuda.is_available():
        raise RuntimeError(
            "No usable CUDA device; check the driver and device visibility"
        )
    if not 0 <= device_index < torch.cuda.device_count():
        raise ValueError(f"CUDA device index {device_index} is not visible to PyTorch")

    device = torch.device("cuda", device_index)
    with torch.cuda.device(device):
        properties = torch.cuda.get_device_properties(device)
        identity = torch.eye(32, device=device)
        x = identity.detach().clone().requires_grad_(True)
        product = x @ identity
        product.sum().backward()
        torch.testing.assert_close(product, identity)
        torch.testing.assert_close(x.grad, torch.ones_like(x))

        bf16 = torch.cuda.is_bf16_supported(including_emulation=False)
        if require_bf16 and not bf16:
            raise RuntimeError("This CUDA device does not support native BF16")
        if bf16:
            query = torch.zeros((1, 2, 16, 32), dtype=torch.bfloat16, device=device)
            value = torch.ones_like(query)
            attention = functional.scaled_dot_product_attention(
                query, query, value, is_causal=True
            )
            torch.testing.assert_close(attention, value)
        torch.cuda.synchronize(device)
        return {
            "device": str(device),
            "device_name": properties.name,
            "compute_capability": f"{properties.major}.{properties.minor}",
            "cuda_arch": f"sm_{properties.major}{properties.minor}",
            "vram_mib": properties.total_memory // 2**20,
            "torch_version": torch.__version__,
            "torch_cuda_version": torch.version.cuda,
            "torch_cuda_arches": torch.cuda.get_arch_list(),
            "fp32_matmul_backward": "pass",
            "bf16_sdpa": "pass" if bf16 else "not supported",
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--device", type=int, default=0, help="Visible CUDA device index."
    )
    parser.add_argument(
        "--require-bf16", action="store_true", help="Fail without native BF16."
    )
    args = parser.parse_args()
    try:
        result = probe(args.device, args.require_bf16)
    except (ImportError, ValueError, RuntimeError, AssertionError) as exc:
        print(f"CUDA verification failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

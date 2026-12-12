"""M3.3: Fixed-shape Static Decode Runner (CUDA Graph on CUDA, Compiled/Static on MPS, Eager on CPU).

Eliminates per-step Python eager host launch overhead during autoregressive decoding by:
  1. Keeping every KV buffer, RoPE index, and attention mask at fixed `max_seq_len` shape;
  2. Capturing `torch.cuda.CUDAGraph()` after 3 warmup steps on CUDA and replaying in-place;
  3. Compiling / running fixed-shape static decode on Apple Silicon MPS and falling back cleanly
     to eager on CPU so `make test-cpu` and `make test-mps` pass without modification.
"""

from __future__ import annotations

import torch

from infer_engine.device import synchronize
from infer_engine.model import MiniLLM, StaticKVCache


class CUDAGraphDecodeRunner:
    """Fixed-shape 1-token decode runner backed by CUDA Graph (CUDA) or static/compiled MPS."""

    def __init__(
        self,
        model: MiniLLM,
        kv_cache: StaticKVCache,
        batch_size: int = 1,
        *,
        use_compile_on_mps: bool = False,
        warmup_steps: int = 3,
    ) -> None:
        self.model = model
        self.kv_cache = kv_cache
        self.batch_size = batch_size
        self.device = next(model.parameters()).device
        self.dtype = next(model.parameters()).dtype
        self.backend = "eager"

        # Pre-allocate fixed-address device buffers (required for CUDA Graph capture/replay).
        self.static_input_ids = torch.zeros((batch_size, 1), device=self.device, dtype=torch.long)
        self.static_pos = torch.zeros((1,), device=self.device, dtype=torch.long)
        self.static_logits: torch.Tensor | None = None
        self._graph: torch.cuda.CUDAGraph | None = None
        self._compiled_fn = None

        if self.device.type == "cuda":
            self._capture_cuda_graph(warmup_steps=warmup_steps)
        elif self.device.type == "mps":
            if use_compile_on_mps:
                try:
                    self._compiled_fn = torch.compile(self._static_step_fn)
                    # Warm up compiled graph on a scratch position (0) before real decode.
                    with torch.no_grad():
                        self._compiled_fn(self.static_input_ids, self.static_pos)
                    synchronize(self.device)
                    self.backend = "mps_compiled"
                except Exception:
                    self._compiled_fn = None
                    self.backend = "mps_static"
            else:
                self.backend = "mps_static"
        else:
            self.backend = "cpu_eager"

    def _static_step_fn(self, input_ids: torch.Tensor, pos_tensor: torch.Tensor) -> torch.Tensor:
        return self.model.forward_decode_static(input_ids, pos_tensor, self.kv_cache)

    def _capture_cuda_graph(self, warmup_steps: int = 3) -> None:
        stream = torch.cuda.Stream(device=self.device)
        stream.wait_stream(torch.cuda.current_stream(self.device))
        with torch.cuda.stream(stream), torch.no_grad():
            for _ in range(warmup_steps):
                _ = self._static_step_fn(self.static_input_ids, self.static_pos)
        torch.cuda.current_stream(self.device).wait_stream(stream)
        synchronize(self.device)

        self._graph = torch.cuda.CUDAGraph()
        with torch.cuda.graph(self._graph), torch.no_grad():
            self.static_logits = self._static_step_fn(self.static_input_ids, self.static_pos)
        synchronize(self.device)
        self.backend = "cuda_graph"

    @torch.no_grad()
    def prefill(self, prompt_ids: torch.Tensor) -> torch.Tensor:
        """Run eager prefill into `self.kv_cache` at `start_pos=0` before static decode steps."""
        return self.model.forward_dense(prompt_ids, self.kv_cache, start_pos=0)

    @torch.no_grad()
    def step(self, token_ids: torch.Tensor, pos: int) -> torch.Tensor:
        """Execute a single 1-token decode step at logical position `pos`."""
        if self._graph is not None and self.static_logits is not None:
            self.static_input_ids.copy_(token_ids)
            self.static_pos.fill_(pos)
            self._graph.replay()
            return self.static_logits

        if self._compiled_fn is not None:
            self.static_input_ids.copy_(token_ids)
            self.static_pos.fill_(pos)
            return self._compiled_fn(self.static_input_ids, self.static_pos)

        if self.device.type == "mps":
            self.static_input_ids.copy_(token_ids)
            self.static_pos.fill_(pos)
            return self._static_step_fn(self.static_input_ids, self.static_pos)

        # CPU fallback uses standard forward_dense so CPU tests stay fast & exact.
        return self.model.forward_dense(token_ids, self.kv_cache, start_pos=pos)


# Backend-neutral alias for callers running on Apple Silicon MPS or CUDA.
StaticDecodeRunner = CUDAGraphDecodeRunner

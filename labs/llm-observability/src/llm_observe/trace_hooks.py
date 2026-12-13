"""Verify upstream source identities and install the version-scoped import bridge."""

import hashlib
import importlib
import inspect
import json
import os
import sys
from importlib.abc import Loader, MetaPathFinder
from importlib.machinery import PathFinder
from pathlib import Path

from llm_observe.instrumentation import patch_module
from llm_observe.paths import LOCAL, write_json

TARGETS = {
    "vllm.tracing.otel": ["init_otel_tracer", "init_otel_worker_tracer"],
    "vllm.entrypoints.openai.chat_completion.serving": ["OpenAIServingChat.render_chat_request"],
    "vllm.v1.engine.async_llm": ["AsyncLLM.add_request"],
    "vllm.v1.engine.core_client": [
        "AsyncMPClient.add_request_async",
        "AsyncMPClient.get_output_async",
    ],
    "vllm.v1.engine.core": ["EngineCore.preprocess_add_request", "EngineCore.__init__"],
    "vllm.v1.core.sched.scheduler": [
        "Scheduler.add_request",
        "Scheduler.schedule",
        "Scheduler.update_from_output",
        "Scheduler._free_request",
        "Scheduler._free_request_blocks",
    ],
    "vllm.v1.engine.output_processor": ["OutputProcessor.process_outputs"],
    "vllm_metal.v1.model_runner": [
        "MetalModelRunner.execute_model",
        "MetalModelRunner.sample_tokens",
        "MetalModelRunner._start_paged_forward",
        "MetalModelRunner._target_forward",
        "MetalModelRunner._submit_paged_forward_outputs",
        "MetalModelRunner._sample_paged_batch",
        "MetalModelRunner._evaluate_pipeline_gate",
    ],
    "vllm_metal.v1.decode_pipeline": ["DecodePipeline.submit", "DecodePipeline._resolve_pending"],
    "vllm_metal.v1.sampling_batch": ["sample_from_logits"],
}
MANIFEST = LOCAL / "run" / "instrumentation-source.json"
_installed = False


def verify_sources() -> dict:
    records = {}
    for name, members in TARGETS.items():
        module = importlib.import_module(name)
        signatures = {}
        for member in members:
            value = module
            for part in member.split("."):
                value = getattr(value, part)
            signatures[member] = str(inspect.signature(value))
        path = Path(module.__file__).resolve()
        records[name] = {
            "path": str(path),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "signatures": signatures,
        }
    write_json(MANIFEST, records)
    return records


class BridgeLoader(Loader):
    def __init__(self, original, name: str) -> None:
        self.original, self.name = original, name

    def create_module(self, spec):
        return self.original.create_module(spec)

    def exec_module(self, module) -> None:
        if os.environ.get("LLM_OBSERVE_PREFLIGHT") != "1":
            records = json.loads(MANIFEST.read_text())
            path = Path(module.__spec__.origin).resolve()
            if records[self.name]["sha256"] != hashlib.sha256(path.read_bytes()).hexdigest():
                raise RuntimeError(f"Instrumentation source changed: {self.name}; run preflight")
        self.original.exec_module(module)
        patch_module(self.name, module)


class BridgeFinder(MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname not in TARGETS:
            return None
        spec = PathFinder.find_spec(fullname, path)
        if spec is None or spec.loader is None:
            raise ImportError(f"Diagnostic module unavailable: {fullname}")
        spec.loader = BridgeLoader(spec.loader, fullname)
        return spec


def install() -> None:
    global _installed
    if _installed:
        return
    sys.meta_path.insert(0, BridgeFinder())
    _installed = True
    for name in TARGETS:
        if name in sys.modules:
            patch_module(name, sys.modules[name])

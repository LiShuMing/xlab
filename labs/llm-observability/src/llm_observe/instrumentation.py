"""Opt-in vLLM 0.33 / Metal uniproc host tracing, without extra GPU synchronization."""

from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.trace import Link, Status, StatusCode

from llm_observe.telemetry import IndependentTracerProvider
from llm_observe.trace_metal import patch_metal
from llm_observe.trace_runtime import BatchTrace, Runtime, context, sampled, wrap
from llm_observe.trace_scheduler import patch_scheduler

runtime = Runtime()


def async_phase(name):
    def factory(original):
        async def call(*args, **kwargs):
            runtime.refresh_clock()
            parent = trace.get_current_span()
            ctx = trace.set_span_in_context(parent)
            with runtime.phase(name, parent=ctx if sampled(ctx) else None):
                return await original(*args, **kwargs)

        return call

    return factory


def patch_module(name: str, module) -> None:
    if name == "vllm.tracing.otel":
        module.TracerProvider = IndependentTracerProvider
    elif name.endswith("chat_completion.serving"):
        wrap(module.OpenAIServingChat, "render_chat_request", async_phase("api.chat.render"))
    elif name.endswith("engine.async_llm"):
        wrap(module.AsyncLLM, "add_request", async_phase("api.engine.ingress"))
    elif name.endswith("engine.core_client"):
        wrap(module.AsyncMPClient, "add_request_async", async_phase("api.core.enqueue"))

        def receive(original):
            async def call(self, *args, **kwargs):
                result = await original(self, *args, **kwargs)
                selected = [
                    output for output in result.outputs if observe_output(output.trace_headers)
                ]
                if not selected:
                    return result
                runtime.refresh_clock()
                links = [
                    Link(trace.get_current_span(context(out.trace_headers)).get_span_context())
                    for out in selected
                ]
                api_span = runtime.tracer.start_span(
                    "api.output.batch",
                    context=Context(),
                    links=links,
                    attributes=runtime.attributes(**{"llm.request_count": len(result.outputs)}),
                )
                api_trace_id = f"{api_span.get_span_context().trace_id:032x}"
                runtime.api_batches[api_trace_id] = BatchTrace(
                    result,
                    api_span,
                    tuple(out.request_id for out in selected),
                    0,
                    remaining={out.request_id for out in selected},
                )
                for output in selected:
                    parent = context(output.trace_headers)
                    with runtime.phase("api.output.received", parent=parent) as span:
                        if span is not None:
                            span.set_attribute("llm.request_id", output.request_id)
                            span.set_attribute(
                                "core.output_monotonic_ns", int(result.timestamp * 1e9)
                            )
                            span.set_attribute("llm.api_batch_trace_id", api_trace_id)
                            span.set_attribute(
                                "llm.batch_trace_id",
                                output.trace_headers.get("x-llm-observe-batch-trace", ""),
                            )
                            output.trace_headers = dict(output.trace_headers)
                            output.trace_headers["x-llm-observe-api-batch"] = api_trace_id
                return result

            return call

        wrap(module.AsyncMPClient, "get_output_async", receive)
    elif name.endswith("engine.core"):

        def initialize(original):
            def call(self, *args, **kwargs):
                result = original(self, *args, **kwargs)
                if type(self.model_executor).__name__ != "UniProcExecutor":
                    raise RuntimeError("Diagnostic bridge requires the reviewed UniProcExecutor")
                runtime.config = {
                    "llm.queue_depth": self.batch_queue_size,
                    "llm.kv_blocks": self.scheduler.kv_cache_config.num_blocks,
                    "llm.kv_block_size": self.vllm_config.cache_config.block_size,
                    "llm.prefix_caching": self.vllm_config.cache_config.enable_prefix_caching,
                    "llm.async_scheduling": self.vllm_config.scheduler_config.async_scheduling,
                }
                return result

            return call

        wrap(module.EngineCore, "__init__", initialize)

        def preprocess(original):
            def call(self, request, *args, **kwargs):
                record = runtime.ensure_request(request)
                with runtime.phase(
                    "core.input.preprocess",
                    parent=(trace.set_span_in_context(record.span) if record else None),
                ):
                    return original(self, request, *args, **kwargs)

            return call

        wrap(module.EngineCore, "preprocess_add_request", preprocess)
    elif name.endswith("sched.scheduler"):
        patch_scheduler(module.Scheduler, runtime)
    elif name.endswith("engine.output_processor"):

        def process(original):
            def call(self, outputs, *args, **kwargs):
                keys = {
                    out.trace_headers.get("x-llm-observe-api-batch")
                    for out in outputs
                    if observe_output(out.trace_headers)
                }
                if not keys:
                    return original(self, outputs, *args, **kwargs)
                if len(keys) != 1 or None in keys:
                    raise RuntimeError("API output batch association is incomplete")
                key = next(iter(keys))
                batch = runtime.api_batches[key]
                try:
                    with runtime.phase(
                        "api.output.process_batch", parent=trace.set_span_in_context(batch.span)
                    ):
                        result = original(self, outputs, *args, **kwargs)
                except BaseException as error:
                    batch.span.set_status(Status(StatusCode.ERROR, type(error).__name__))
                    batch.span.end()
                    runtime.api_batches.pop(key)
                    raise
                batch.remaining.difference_update(out.request_id for out in outputs)
                if not batch.remaining:
                    batch.span.end()
                    runtime.api_batches.pop(key)
                return result

            return call

        wrap(module.OutputProcessor, "process_outputs", process)
    elif name.startswith("vllm_metal."):
        patch_metal(name, module, runtime)


def observe_output(headers) -> bool:
    parent = context(headers)
    if parent is None:
        return False
    mode = trace.get_current_span(parent).get_span_context().trace_state.get("llmobs")
    return mode != "compact" or "x-llm-observe-batch-trace" in headers

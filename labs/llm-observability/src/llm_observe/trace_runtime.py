"""Request and shared batch lifetime, clock alignment and phase recording."""

import functools
import os
import resource
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from uuid import uuid4

from opentelemetry import propagate, trace
from opentelemetry.context import Context
from opentelemetry.trace import Link, Status, StatusCode

_batch = ContextVar("llm_observe_batch", default=None)
_operation = ContextVar("llm_observe_operation", default=None)
_updating = ContextVar("llm_observe_updating", default=False)


def sampled(context) -> bool:
    value = trace.get_current_span(context).get_span_context()
    return value.is_valid and value.trace_flags.sampled and value.trace_state.get("llmobs") != "off"


def context(headers):
    if not headers or "traceparent" not in headers:
        return None
    result = propagate.extract(headers or {})
    return result if sampled(result) else None


@dataclass
class RequestTrace:
    span: object
    first_scheduled: bool = False
    first_output: bool = False
    compact: bool = False
    completed: list = field(default_factory=list)


@dataclass
class BatchTrace:
    output: object
    span: object
    request_ids: tuple[str, ...]
    index: int
    remaining: set[str] | None = None
    compact: bool = False
    phases: list = field(default_factory=list)
    ended_ns: int | None = None
    emitted: bool = False


class Runtime:
    def __init__(self, tracer=None) -> None:
        self.tracer = tracer or trace.get_tracer("llm_observe.bridge")
        self.requests: dict[str, RequestTrace] = {}
        self.batches: dict[int, BatchTrace] = {}
        self.api_batches: dict[str, BatchTrace] = {}
        self.sequence = 0
        self.config = {}
        self.instance_id = uuid4().hex
        self.offset_ns = time.time_ns() - time.monotonic_ns()

    def attributes(self, **extra) -> dict:
        return {
            "llm.run_id": os.environ.get("LLM_OBSERVE_RUN_ID", "foreground"),
            "llm.process_instance_id": self.instance_id,
            "process.pid": os.getpid(),
            "clock.epoch_minus_monotonic_ns": self.offset_ns,
            "llm.instrumentation": "vllm033-metal-uniproc",
            **self.config,
            **extra,
        }

    def refresh_clock(self) -> None:
        # macOS monotonic excludes system sleep; rebase only between active records.
        if not self.requests and not self.batches and not self.api_batches:
            self.offset_ns = time.time_ns() - time.monotonic_ns()

    def ensure_request(self, request) -> RequestTrace | None:
        key = request.request_id
        if key in self.requests:
            return self.requests[key]
        self.refresh_clock()
        parent = context(request.trace_headers)
        if parent is None:
            return None
        if len(self.requests) >= 2048:
            raise RuntimeError("Diagnostic request registry capacity exceeded")
        span = self.tracer.start_span(
            "core.request",
            context=parent,
            attributes=self.attributes(
                **{"llm.request_id": key, "llm.prompt_tokens": len(request.prompt_token_ids or [])}
            ),
        )
        record = RequestTrace(
            span,
            compact=(
                trace.get_current_span(parent).get_span_context().trace_state.get("llmobs")
                == "compact"
            ),
        )
        span.set_attribute("llm.trace_mode", "compact" if record.compact else "full")
        self.requests[key] = record
        self.event(span, "core.input.received")
        return record

    def event(self, span, name: str, stamp_ns: int | None = None, **attributes) -> None:
        stamp = time.monotonic_ns() if stamp_ns is None else stamp_ns
        span.add_event(
            name, {"monotonic_ns": stamp, **attributes}, timestamp=self.offset_ns + stamp
        )

    @contextmanager
    def phase(self, name: str, batch=None, parent=None, **attributes):
        record = batch if batch is not None else _batch.get()
        if record is not None:
            parent = trace.set_span_in_context(record.span)
            attributes.update({"llm.batch_id": record.index})
        if parent is None:
            yield None
            return
        started = time.monotonic_ns()
        offset = self.offset_ns if record is not None else time.time_ns() - started
        if record is not None and record.compact:
            cpu_started = time.thread_time_ns()
            usage = (
                resource.getrusage(resource.RUSAGE_SELF)
                if name == "mlx.async_eval.call.host"
                else None
            )
            try:
                yield record.span
            except BaseException as error:
                record.span.set_status(Status(StatusCode.ERROR, type(error).__name__))
                raise
            finally:
                ended = time.monotonic_ns()
                values = {
                    **attributes,
                    "host.start_monotonic_ns": started,
                    "host.end_monotonic_ns": ended,
                    "host.duration_ns": ended - started,
                    "host.thread_cpu_ns": time.thread_time_ns() - cpu_started,
                }
                if usage is not None:
                    after = resource.getrusage(resource.RUSAGE_SELF)
                    values.update(
                        {
                            "process.minor_faults_delta": after.ru_minflt - usage.ru_minflt,
                            "process.major_faults_delta": after.ru_majflt - usage.ru_majflt,
                            "process.voluntary_switches_delta": after.ru_nvcsw - usage.ru_nvcsw,
                            "process.involuntary_switches_delta": after.ru_nivcsw - usage.ru_nivcsw,
                        }
                    )
                record.phases.append((name, started, values))
            return
        span = self.tracer.start_span(
            name,
            context=parent,
            start_time=offset + started,
            attributes=self.attributes(**{"clock.epoch_minus_monotonic_ns": offset, **attributes}),
        )
        span.set_attribute("host.start_monotonic_ns", started)
        try:
            with trace.use_span(span, end_on_exit=False, record_exception=False):
                yield span
        except BaseException as error:
            span.set_status(Status(StatusCode.ERROR, type(error).__name__))
            raise
        finally:
            ended = time.monotonic_ns()
            span.set_attribute("host.end_monotonic_ns", ended)
            span.end(end_time=offset + ended)

    def scheduled(self, scheduler, output, started: int, ended: int) -> BatchTrace | None:
        request_ids = tuple(
            key
            for key in output.num_scheduled_tokens
            if key in self.requests
            and (not self.requests[key].compact or not self.requests[key].first_output)
        )
        if not request_ids:
            return None
        if len(self.batches) >= 128:
            raise RuntimeError("Diagnostic batch registry capacity exceeded")
        self.sequence += 1
        links = [Link(self.requests[key].span.get_span_context()) for key in request_ids]
        span = self.tracer.start_span(
            "batch.execution",
            context=Context(),
            links=links,
            start_time=self.offset_ns + started,
            attributes=self.attributes(
                **{
                    "llm.batch_id": self.sequence,
                    "llm.request_ids": request_ids,
                    "llm.scheduled_tokens": output.total_num_scheduled_tokens,
                    "llm.request_count": len(output.num_scheduled_tokens),
                    "llm.sampled_request_count": len(request_ids),
                }
            ),
        )
        record = BatchTrace(output, span, request_ids, self.sequence)
        record.compact = all(self.requests[key].compact for key in request_ids)
        span.set_attribute("llm.trace_mode", "compact" if record.compact else "full")
        self.batches[id(output)] = record
        if record.compact:
            record.phases.append(
                (
                    "scheduler.schedule",
                    started,
                    {
                        "host.start_monotonic_ns": started,
                        "host.end_monotonic_ns": ended,
                        "host.duration_ns": ended - started,
                    },
                )
            )
        else:
            self.schedule_span(record, started, ended)
        for key in request_ids:
            request = self.requests[key]
            batch_context = span.get_span_context()
            self.event(
                request.span,
                "batch.scheduled",
                **{
                    "llm.batch_trace_id": f"{batch_context.trace_id:032x}",
                    "llm.batch_id": self.sequence,
                },
            )
            if not request.first_scheduled:
                request.first_scheduled = True
                source = scheduler.requests[key]
                events = [event for event in source.events if event.type.name == "SCHEDULED"]
                if not events:
                    raise RuntimeError("Full instrumentation requires scheduler log_stats events")
                self.event(
                    request.span, "request.first_scheduled", stamp_ns=int(events[0].timestamp * 1e9)
                )
                span.set_attribute("llm.after_schedule_computed_tokens", source.num_computed_tokens)
        return record

    def schedule_span(self, record, started, ended):
        scheduling = self.tracer.start_span(
            "scheduler.schedule",
            context=trace.set_span_in_context(record.span),
            start_time=self.offset_ns + started,
            attributes=self.attributes(
                **{
                    "host.start_monotonic_ns": started,
                    "host.end_monotonic_ns": ended,
                    "llm.batch_id": record.index,
                }
            ),
        )
        scheduling.end(end_time=self.offset_ns + ended)

    def emit_batch(self, record: BatchTrace) -> None:
        if record.emitted:
            return
        for name, started, values in record.phases:
            self.event(record.span, name, stamp_ns=started, **values)
        record.span.end(end_time=self.offset_ns + record.ended_ns)
        record.emitted = True

    def finish_batch(self, record: BatchTrace | None, outputs) -> None:
        if record is not None and record.compact:
            for key in record.request_ids:
                if key in self.requests:
                    self.requests[key].completed.append(record)
        finished = []
        for group in outputs.values():
            for output in group.outputs:
                request = self.requests.get(output.request_id)
                if request is None:
                    continue
                if output.new_token_ids and not request.first_output:
                    request.first_output = True
                    self.event(
                        request.span, "core.first_output.ready", stamp_ns=int(group.timestamp * 1e9)
                    )
                    if output.prefill_stats is not None:
                        request.span.set_attribute(
                            "llm.prompt_cached_tokens", output.prefill_stats.num_cached_tokens
                        )
                        request.span.set_attribute(
                            "llm.prompt_local_computed_tokens",
                            output.prefill_stats.num_computed_tokens,
                        )
                if record is not None:
                    # Copy diagnostic headers; keep the request's carrier unchanged.
                    output.trace_headers = dict(output.trace_headers or {})
                    span_context = record.span.get_span_context()
                    output.trace_headers["x-llm-observe-batch-trace"] = (
                        f"{span_context.trace_id:032x}"
                    )
                    output.trace_headers["x-llm-observe-batch-span"] = (
                        f"{span_context.span_id:016x}"
                    )
                if output.finish_reason is not None:
                    self.event(request.span, "core.last_output.ready")
                    request.span.set_attribute("llm.finish_reason", str(output.finish_reason))
                    finished.append(request)
                    self.requests.pop(output.request_id)
        if record is not None:
            self.event(record.span, "core.output.ready")
            record.ended_ns = time.monotonic_ns()
            if not record.compact:
                self.emit_batch(record)
            self.batches.pop(id(record.output))
        for request in finished:
            for batch in request.completed:
                self.emit_batch(batch)
            request.span.end(end_time=self.offset_ns + time.monotonic_ns())


def wrap(owner, name: str, factory) -> None:
    original = getattr(owner, name)
    if getattr(original, "_llm_observe_wrapped", False):
        return
    replacement = factory(original)
    replacement._llm_observe_wrapped = True
    setattr(owner, name, functools.wraps(original)(replacement))

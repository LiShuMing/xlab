"""Attach lifecycle events to the actual vLLM scheduler output."""

import time

from llm_observe.trace_runtime import Runtime, _batch, _updating, wrap


def patch_scheduler(owner, runtime: Runtime) -> None:
    def add(original):
        def call(self, request, *args, **kwargs):
            record = runtime.ensure_request(request)
            result = original(self, request, *args, **kwargs)
            if record:
                events = [event for event in request.events if event.type.name == "QUEUED"]
                if not events:
                    raise RuntimeError("Full instrumentation requires QUEUED events")
                runtime.event(
                    record.span, "request.queued", stamp_ns=int(events[0].timestamp * 1e9)
                )
            return result

        return call

    wrap(owner, "add_request", add)

    def schedule(original):
        def call(self, *args, **kwargs):
            started = time.monotonic_ns()
            output = original(self, *args, **kwargs)
            ended = time.monotonic_ns()
            runtime.scheduled(self, output, started, ended)
            return output

        return call

    wrap(owner, "schedule", schedule)

    def update(original):
        def call(self, output, *args, **kwargs):
            record = runtime.batches.get(id(output))
            token = _batch.set(record)
            updating = _updating.set(True)
            try:
                with runtime.phase("scheduler.update_output", batch=record):
                    result = original(self, output, *args, **kwargs)
                if record is not None or runtime.requests:
                    runtime.finish_batch(record, result)
                return result
            finally:
                _updating.reset(updating)
                _batch.reset(token)

        return call

    wrap(owner, "update_from_output", update)
    for method, event in (
        ("_free_request", "request.finished"),
        ("_free_request_blocks", "kv.references_released"),
    ):

        def release(original, event=event):
            def call(self, request, *args, **kwargs):
                record = runtime.requests.get(request.request_id)
                result = original(self, request, *args, **kwargs)
                if record:
                    runtime.event(record.span, event)
                    if not _updating.get() and event == "request.finished":
                        record.span.set_attribute("llm.terminal_without_batch", True)
                        for batch in record.completed:
                            runtime.emit_batch(batch)
                        record.span.end()
                        runtime.requests.pop(request.request_id, None)
                return result

            return call

        wrap(owner, method, release)

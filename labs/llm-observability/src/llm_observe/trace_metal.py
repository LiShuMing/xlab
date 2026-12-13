"""Metal host phases and pending batch attribution without device synchronization."""

from llm_observe.trace_runtime import Runtime, _batch, _operation, wrap


def runner_phase(runtime: Runtime, name: str, selector=None):
    def factory(original):
        def call(self, *args, **kwargs):
            output = selector(self, args) if selector is not None else None
            record = runtime.batches.get(id(output)) if output is not None else _batch.get()
            if record is None and _batch.get() is None:
                return original(self, *args, **kwargs)
            token = _batch.set(record)
            operation = _operation.set(name)
            try:
                with runtime.phase(name, batch=record) as span:
                    if span is not None and name == "runner.prepare_submit.host":
                        span.set_attribute("llm.prefill_rows", len(args[1]))
                        span.set_attribute("llm.decode_rows", len(args[2]))
                    return original(self, *args, **kwargs)
            finally:
                _operation.reset(operation)
                _batch.reset(token)

        return call

    return factory


def patch_metal(name: str, module, runtime: Runtime) -> None:
    if name.endswith("model_runner"):
        owner = module.MetalModelRunner

        def async_eval(original):
            def call(*args, **kwargs):
                record = _batch.get()
                if (
                    record is None
                    or not record.compact
                    or _operation.get() != "mlx.async_submit.host"
                ):
                    return original(*args, **kwargs)
                memory = {
                    "mlx.memory_limit_bytes": module.mx.get_memory_limit(),
                    "mlx.active_before_bytes": module.mx.get_active_memory(),
                }
                with runtime.phase("mlx.async_eval.call.host", batch=record, **memory):
                    result = original(*args, **kwargs)
                record.phases[-1][2]["mlx.peak_after_bytes"] = module.mx.get_peak_memory()
                return result

            return call

        wrap(module.mx, "async_eval", async_eval)

        def gate(original):
            def call(self, *args, **kwargs):
                decision = original(self, *args, **kwargs)
                record = _batch.get()
                if record is not None:
                    record.span.set_attribute("llm.pipeline.eligible", decision.eligible)
                    record.span.set_attribute("llm.pipeline.reason", decision.reason)
                return decision

            return call

        wrap(owner, "_evaluate_pipeline_gate", gate)
        wrap(
            owner,
            "execute_model",
            runner_phase(runtime, "runner.execute.host", lambda _, args: args[0]),
        )

        def state_output(self, _):
            return getattr(self._execute_model_state, "scheduler_output", None)

        wrap(owner, "sample_tokens", runner_phase(runtime, "runner.sample.host", state_output))
        for method, span in {
            "_start_paged_forward": "runner.prepare_submit.host",
            "_target_forward": "mlx.forward.graph.host",
            "_submit_paged_forward_outputs": "mlx.async_submit.host",
            "_sample_paged_batch": "mlx.sample_materialize.host",
        }.items():
            wrap(owner, method, runner_phase(runtime, span))
    elif name.endswith("decode_pipeline"):
        wrap(
            module.DecodePipeline,
            "submit",
            runner_phase(
                runtime, "mlx.deferred.register.host", lambda _, args: args[0].scheduler_output
            ),
        )
        wrap(
            module.DecodePipeline,
            "_resolve_pending",
            runner_phase(
                runtime,
                "mlx.deferred.resolve.host",
                lambda self, _: getattr(self._pending, "scheduler_output", None),
            ),
        )
    elif name.endswith("sampling_batch"):

        def sample(original):
            def call(*args, **kwargs):
                with runtime.phase("mlx.sampling_eval.host"):
                    return original(*args, **kwargs)

            return call

        wrap(module, "sample_from_logits", sample)

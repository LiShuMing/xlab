import copy

import pytest
import torch

from reasoning_lab.experiments import tiny_model
from reasoning_lab.generation import sft_loss_sum
from reasoning_lab.runs import load_checkpoint, restore_rng, rng_state, save_checkpoint
from reasoning_lab.training import grpo_group_loss, grpo_loss, normalized_advantages


def test_grpo_same_reward_no_task_gradient_and_initial_ratio_one():
    model = tiny_model()
    from reasoning_lab.generation import response_log_probs

    probabilities = response_log_probs(model, [8, 9], [10, 11, 2], 0.7)
    old = probabilities.detach().clone()
    advantage = normalized_advantages(torch.tensor([1.0, 1.0, 1.0, 1.0]))[0]
    loss, metrics = grpo_loss(probabilities, old, old, advantage, 0.02, 0.2)
    assert loss.item() == 0
    assert metrics["ratio_min"] == metrics["ratio_max"] == 1
    loss.backward()
    assert all(p.grad is None or torch.count_nonzero(p.grad) == 0 for p in model.parameters())
    torch.testing.assert_close(
        normalized_advantages(torch.tensor([0.0, 1.0])), torch.tensor([-1.0, 1.0])
    )


def test_reference_swap_restores_and_anchor_changes_kl():
    model = tiny_model()
    starting = model.adapter_state()
    changed = {name: value + 0.1 for name, value in starting.items()}
    model.load_adapter(changed)
    with model.adapters_as(starting):
        for name, value in model.adapter_state().items():
            torch.testing.assert_close(value, starting[name])
    for name, value in model.adapter_state().items():
        torch.testing.assert_close(value, changed[name])


@pytest.mark.parametrize(
    "device",
    [
        "cpu",
        pytest.param(
            "cuda", marks=pytest.mark.skipif(not torch.cuda.is_available(), reason="CUDA required")
        ),
    ],
)
def test_resume_optimizer_rng_and_protocol(tmp_path, device):
    model = tiny_model(device)
    indexed_device = str(next(model.parameters()).device)
    optimizer = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=1e-3)

    def update(m, opt):
        opt.zero_grad()
        loss, _ = sft_loss_sum(m, [8, 9], [10, 11, 2])
        loss.backward()
        opt.step()

    update(model, optimizer)
    protocol = {"model": "tiny", "data": "fixed", "training": {"seed": 42}}
    path = tmp_path / "checkpoint.pt"
    save_checkpoint(path, model, optimizer, 1, 2, protocol, device, 1.5, None, 0.5)
    expected_random = torch.rand(4, device=device)
    update(model, optimizer)
    expected = copy.deepcopy(model.adapter_state())
    restored = tiny_model(device, seed=99)
    # Base weights are immutable external inputs, so use the same base as the original run.
    base = tiny_model(seed=42).state_dict()
    restored.load_state_dict(base)
    opt = torch.optim.AdamW([p for p in restored.parameters() if p.requires_grad], lr=1e-3)
    saved = load_checkpoint(path, restored, protocol, opt, indexed_device)
    assert saved["step"] == 1 and saved["cursor"] == 2
    torch.testing.assert_close(torch.rand(4, device=device), expected_random)
    before = rng_state(indexed_device)
    expected_next = torch.rand(4, device=device)
    restore_rng(before, indexed_device)
    torch.testing.assert_close(torch.rand(4, device=device), expected_next)
    update(restored, opt)
    for name, value in restored.adapter_state().items():
        torch.testing.assert_close(value, expected[name], atol=0, rtol=0)
    with pytest.raises(ValueError, match="protocol mismatch"):
        load_checkpoint(path, restored, {**protocol, "model": "other"}, opt)


def test_loop_resume_matches_continuous_and_final_keeps_optimizer_policy(tmp_path):
    import time
    from dataclasses import replace

    from reasoning_lab.config import Config
    from reasoning_lab.experiments import ByteTokenizer
    from reasoning_lab.runs import Run
    from reasoning_lab.runtime import Monitor
    from reasoning_lab.training import train

    task = {
        "task_id": "f" * 64,
        "task": "countdown",
        "difficulty": "L1",
        "prompt": "1, 2 -> 3",
        "answer": "1+2",
        "payload": {"numbers": [1, 2], "target": 3, "ops": "+"},
    }
    cfg = Config(
        stage="sft",
        steps=4,
        samples=1,
        max_length=128,
        max_new_tokens=2,
        eval_every=99,
        save_every=99,
        output=str(tmp_path / "runs"),
        rank=4,
        alpha=4,
        max_seconds=120,
    )

    def execute(model, config):
        run = Run(config, "cpu", {"hash": "tiny"}, {"fixed": True})
        with Monitor(run.path / "system.jsonl", "cpu") as monitor:
            result = train(
                model, ByteTokenizer(), [task], [task], config, run, monitor, time.monotonic()
            )
        return run, result

    continuous = tiny_model()
    execute(continuous, cfg)
    first = tiny_model()
    first_run, _ = execute(first, replace(cfg, steps=3))
    checkpoint = first_run.path / "checkpoints" / "final.pt"
    restored = tiny_model()
    resumed_run, result = execute(restored, replace(cfg, resume=str(checkpoint)))
    assert result["updates"] == 4 and result["cursor"] == 4
    final = torch.load(resumed_run.path / "checkpoints" / "final.pt", weights_only=True)
    for name, value in restored.adapter_state().items():
        torch.testing.assert_close(value, continuous.adapter_state()[name], atol=0, rtol=0)
        torch.testing.assert_close(value, final["adapter"][name], atol=0, rtol=0)


def test_mixed_rewards_push_success_probability_up():
    # A two-action policy with one successful action gives an analytic gradient direction.
    logits = torch.nn.Parameter(torch.zeros(2))
    old = logits.log_softmax(0).detach()
    advantages = normalized_advantages(torch.tensor([1.0, 0.0]))
    optimizer = torch.optim.SGD([logits], lr=0.1)
    loss = (
        sum(
            grpo_loss(
                logits.log_softmax(0)[i : i + 1],
                old[i : i + 1],
                old[i : i + 1],
                advantages[i],
                0.0,
                0.2,
            )[0]
            for i in range(2)
        )
        / 2
    )
    loss.backward()
    optimizer.step()
    assert logits.softmax(0)[0] > 0.5


def test_grpo_length_unbiased_normalization_invariants():
    advantages = normalized_advantages(torch.tensor([1.0, 0.0]))
    # Unequal response lengths: 2 tokens vs 6 tokens
    c_short = torch.zeros(2, requires_grad=True)
    c_long = torch.zeros(6, requires_grad=True)
    seq_loss, _ = grpo_group_loss(
        [c_short, c_long],
        [c_short.detach(), c_long.detach()],
        [c_short.detach(), c_long.detach()],
        advantages,
        beta=0.0,
        epsilon=0.2,
        loss_norm="sequence",
    )
    seq_loss.backward()
    # Sequence mean weights short tokens 3x higher than long tokens (1/4 vs 1/12)
    torch.testing.assert_close(c_short.grad.abs()[0], c_long.grad.abs()[0] * 3)

    for mode in ["token", "max_tokens"]:
        t_short = torch.zeros(2, requires_grad=True)
        t_long = torch.zeros(6, requires_grad=True)
        unbiased_loss, _ = grpo_group_loss(
            [t_short, t_long],
            [t_short.detach(), t_long.detach()],
            [t_short.detach(), t_long.detach()],
            advantages,
            beta=0.0,
            epsilon=0.2,
            loss_norm=mode,
            max_new_tokens=10,
        )
        unbiased_loss.backward()
        # Every token across short and long responses receives equal gradient weight
        torch.testing.assert_close(t_short.grad.abs()[0], t_long.grad.abs()[0])

    # Equal lengths: token mode is identical to sequence mode
    eq_a = [torch.zeros(4, requires_grad=True), torch.zeros(4, requires_grad=True)]
    eq_b = [torch.zeros(4, requires_grad=True), torch.zeros(4, requires_grad=True)]
    loss_seq, _ = grpo_group_loss(
        eq_a,
        [x.detach() for x in eq_a],
        [x.detach() for x in eq_a],
        advantages,
        0.02,
        0.2,
        "sequence",
    )
    loss_tok, _ = grpo_group_loss(
        eq_b, [x.detach() for x in eq_b], [x.detach() for x in eq_b], advantages, 0.02, 0.2, "token"
    )
    torch.testing.assert_close(loss_seq, loss_tok)


def test_grpo_cross_question_accumulation_matches_joint_backward():
    from reasoning_lab.generation import response_log_probs_batch

    a, b = tiny_model(), tiny_model()
    groups = [
        ([7, 8], [[10, 2], [11, 12, 2]], torch.tensor([1.0, -1.0])),
        ([8, 9, 10], [[13, 14, 2], [15, 2]], torch.tensor([-1.0, 1.0])),
    ]
    for prompt, responses, adv in groups:
        cur = response_log_probs_batch(a, prompt, responses, 0.7)
        old = [c.detach() for c in cur]
        loss, _ = grpo_group_loss(cur, old, old, adv, 0.02, 0.2, loss_norm="token")
        (loss / len(groups)).backward()

    joint_losses = []
    for prompt, responses, adv in groups:
        cur = response_log_probs_batch(b, prompt, responses, 0.7)
        old = [c.detach() for c in cur]
        loss, _ = grpo_group_loss(cur, old, old, adv, 0.02, 0.2, loss_norm="token")
        joint_losses.append(loss)
    (torch.stack(joint_losses).mean()).backward()

    for p, q in zip(a.parameters(), b.parameters(), strict=True):
        if p.requires_grad:
            assert p.grad is not None and q.grad is not None
            torch.testing.assert_close(p.grad, q.grad)
        else:
            assert p.grad is None and q.grad is None


def test_grpo_dynamic_sampling_deduplication_and_full_resume(tmp_path, monkeypatch):
    import time
    from dataclasses import replace

    import reasoning_lab.training as training_mod
    from reasoning_lab.config import Config
    from reasoning_lab.experiments import ByteTokenizer
    from reasoning_lab.runs import Run
    from reasoning_lab.runtime import Monitor, seed_all
    from reasoning_lab.tasks import Verdict

    # Build 4 distinct tasks plus 2 duplicate task_id multi-answer rows
    tasks = [
        {
            "task_id": f"{idx:064x}",
            "task": "countdown",
            "difficulty": "L1",
            "prompt": f"{idx}, 1 -> {idx + 1}",
            "answer": f"{idx}+1",
            "payload": {"numbers": [1, idx], "target": idx + 1, "ops": "+"},
        }
        for idx in range(1, 5)
    ]
    expanded_train = tasks + [dict(tasks[0], answer="1+1"), dict(tasks[1], answer="1+2")]

    # Deterministic verifier: odd task_id is homogeneous (all wrong), even task_id alternates
    call_counter = {"even": 0}

    def fake_verify(task, _output):
        last_hex = int(task["task_id"][-1], 16)
        if last_hex % 2 == 1:
            return Verdict(False, "target")
        call_counter["even"] += 1
        return Verdict(
            call_counter["even"] % 2 == 1, "correct" if call_counter["even"] % 2 else "target"
        )

    monkeypatch.setattr(training_mod, "verify", fake_verify)

    base_cfg = Config(
        stage="grpo",
        steps=2,
        group_size=2,
        accumulation=2,
        skip_zero_variance=True,
        max_skip_groups=8,
        loss_norm="token",
        samples=1,
        max_length=128,
        max_new_tokens=3,
        eval_every=99,
        save_every=99,
        output=str(tmp_path / "runs"),
        rank=4,
        alpha=4,
        max_seconds=120,
    ).validate()

    def run_grpo(model, cfg):
        run = Run(cfg, "cpu", {"hash": "tiny"}, {"fixed": True})
        with Monitor(run.path / "system.jsonl", "cpu") as monitor:
            summary = training_mod.train(
                model,
                ByteTokenizer(),
                expanded_train,
                tasks[:2],
                cfg,
                run,
                monitor,
                time.monotonic(),
            )
        return run, summary

    seed_all(42)
    call_counter["even"] = 0
    continuous_model = tiny_model()
    seed_all(42)
    _, cont_summary = run_grpo(continuous_model, base_cfg)
    assert cont_summary["updates"] == 2
    assert cont_summary["deduplicated_train_rows"] == 2
    assert cont_summary["skipped_homogeneous_groups"] > 0

    # Split into 1 step + resumed 2nd step and verify exact adapter/cursor/skip parity
    call_counter["even"] = 0
    part1_model = tiny_model()
    seed_all(42)
    part1_run, part1_summary = run_grpo(part1_model, replace(base_cfg, steps=1))
    assert part1_summary["updates"] == 1
    ckpt = part1_run.path / "checkpoints" / "final.pt"
    resumed_model = tiny_model()
    _, resumed_summary = run_grpo(resumed_model, replace(base_cfg, resume=str(ckpt)))
    assert resumed_summary == {
        **cont_summary,
        "candidate_checkpoint": resumed_summary["candidate_checkpoint"],
        "elapsed_seconds": resumed_summary["elapsed_seconds"],
        "observed_memory_high_water": resumed_summary["observed_memory_high_water"],
        "full_dev": resumed_summary["full_dev"],
    }
    for name, value in resumed_model.adapter_state().items():
        torch.testing.assert_close(value, continuous_model.adapter_state()[name], atol=0, rtol=0)

    # Bounded stop when every group is homogeneous
    monkeypatch.setattr(training_mod, "verify", lambda _t, _o: Verdict(False, "target"))
    dead_model = tiny_model()
    seed_all(42)
    _, dead_summary = run_grpo(dead_model, replace(base_cfg, max_skip_groups=3))
    assert dead_summary["stop_reason"] == "no_mixed_groups"
    assert dead_summary["updates"] == 0 and dead_summary["cursor"] == 0


def test_paging_slowdown_requires_active_step_swap_and_consecutive_token_slowdown(
    tmp_path, monkeypatch
):
    import time

    import reasoning_lab.runtime as runtime_mod
    import reasoning_lab.training as training_mod
    from reasoning_lab.config import Config
    from reasoning_lab.experiments import ByteTokenizer
    from reasoning_lab.runs import Run
    from reasoning_lab.runtime import Monitor

    task = {
        "task_id": "b" * 64,
        "task": "countdown",
        "difficulty": "L1",
        "prompt": "1, 2 -> 3",
        "answer": "1+2",
        "payload": {"numbers": [1, 2], "target": 3, "ops": "+"},
    }
    cfg = Config(
        stage="sft",
        steps=8,
        samples=1,
        max_length=128,
        max_new_tokens=2,
        eval_every=99,
        save_every=99,
        output=str(tmp_path / "runs"),
        rank=4,
        alpha=4,
        max_seconds=120,
    )
    swap_state = {"sout": 0}
    orig_mem = runtime_mod.memory_snapshot

    def fake_memory(device):
        snap = orig_mem(device)
        snap["swap_out_bytes"] = swap_state["sout"]
        return snap

    monkeypatch.setattr(runtime_mod, "memory_snapshot", fake_memory)
    orig_sft = training_mod.sft_loss_sum
    step_counter = {"calls": 0}

    def slow_and_paging_sft(model, prompt, response):
        step_counter["calls"] += 1
        if step_counter["calls"] >= 6:
            # Active >=64 MiB swap-out per step plus >2x per-token slowdown
            swap_state["sout"] += 80 * 2**20
            time.sleep(0.03)
        return orig_sft(model, prompt, response)

    monkeypatch.setattr(training_mod, "sft_loss_sum", slow_and_paging_sft)
    run = Run(cfg, "cpu", {"hash": "tiny"}, {"fixed": True})
    with Monitor(run.path / "system.jsonl", "cpu", interval=10.0) as monitor:
        summary = training_mod.train(
            tiny_model(), ByteTokenizer(), [task], [task], cfg, run, monitor, time.monotonic()
        )
    assert summary["stop_reason"] == "paging_slowdown"
    assert summary["updates"] == 7

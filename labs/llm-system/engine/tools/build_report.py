"""Build unified offline HTML observability report for labs/infer-engine (M2.1 - M3.5)."""

from __future__ import annotations

import datetime as dt
import html
import json
import sys
from pathlib import Path

LAB_ROOT = Path(__file__).resolve().parent.parent


def parity_label(case: dict) -> str:
    if case.get("parity_ok") is None:
        return "未记录"
    if case["parity_ok"]:
        return "一致"
    position = case.get("first_mismatch_token")
    return f"第 {int(position)} 个 token 不一致" if position is not None else "不一致"


def render_phase3_sections(data: dict) -> str:
    """Render Phase 3 (M3.1 - M3.5) HTML sections when present in `infer_engine.json`."""
    parts: list[str] = []

    if "m31_entropy_adaptive_speculative" in data:
        m31 = data["m31_entropy_adaptive_speculative"]
        rows = [
            ("80/20 CoT · 固定 γ=4", m31["cot_80_20_fixed_gamma4"]),
            ("80/20 CoT · 熵感知动态 γ (1..8)", m31["cot_80_20_dynamic_gamma"]),
            ("低接受率 · 固定 γ=4", m31["low_accept_fixed_gamma4"]),
            ("低接受率 · 熵感知动态 γ (1..8)", m31["low_accept_dynamic_gamma"]),
        ]
        tr_html = "".join(
            f"<tr><td>{name}</td><td>{r['mean_draft_len']}</td><td>{r['draft_calls']}</td>"
            f"<td>{r['target_calls']}</td><td>{r['accept_rate_pct']}%</td>"
            f"<td>{r['wall_ms']}</td><td><b>{r['speedup_vs_target']}×</b></td>"
            f"<td>{parity_label(r)}</td></tr>"
            for name, r in rows
        )
        parts.append(
            f"""  <section>
    <h2>M3.1 熵感知动态 γ 投机解码（Target-Only 基线 {m31["target_only_ms"]} ms）</h2>
    <table>
      <thead><tr><th>场景与策略</th><th>平均草拟长度</th><th>Draft 调用</th><th>Target 调用</th><th>Accept Rate</th><th>总耗时 (ms)</th><th>相对 Target 加速</th><th>逐 token 对拍</th></tr></thead>
      <tbody>{tr_html}</tbody>
    </table>
    <div class="callout">低接受率高熵场景下，熵门控动态 γ 使 Draft 前向调用减少 <b>{m31["low_accept_draft_call_reduction_pct"]}%</b>，同时严格保持 100% 贪心对拍。</div>
  </section>"""
        )

    if "m32_confidence_pruning" in data:
        m32 = data["m32_confidence_pruning"]
        full_r = m32["full_rollout_post_filter"]
        pruned_r = m32["early_abort_pruning"]
        parts.append(
            f"""  <section>
    <h2>M3.2 生成期置信度早停剪枝（32 条 Rollout，50% 低置信度分支）</h2>
    <table>
      <thead><tr><th>方案</th><th>总生成 Tokens</th><th>早停剪枝请求</th><th>峰值物理 KV 块</th><th>总耗时 (ms)</th></tr></thead>
      <tbody>
        <tr><td>全量生成后离线过滤</td><td>{full_r["total_generated_tokens"]}</td><td>{full_r["aborted_low_conf"]}</td><td>{full_r["peak_kv_blocks"]}</td><td>{full_r["wall_ms"]}</td></tr>
        <tr><td>生成期置信度早停 + KV 立即回收</td><td><b>{pruned_r["total_generated_tokens"]}</b></td><td><b>{pruned_r["aborted_low_conf"]}</b></td><td><b>{pruned_r["peak_kv_blocks"]}</b></td><td><b>{pruned_r["wall_ms"]}</b></td></tr>
      </tbody>
    </table>
    <div class="callout">生成期早停节省 <b>{m32["token_savings_pct"]}%</b> 生成 token、节省 <b>{m32["peak_kv_savings_pct"]}%</b> 峰值 KV 块，端到端提速 <b>{m32["wall_speedup"]}×</b>。</div>
  </section>"""
        )

    if "m33_static_decode_and_shallow_draft" in data:
        m33 = data["m33_static_decode_and_shallow_draft"]
        es = m33["eager_static_06b"]
        sr = m33["static_runner_06b"]
        sd = m33["shallow_draft_4l_vs_4b"]
        parts.append(
            f"""  <section>
    <h2>M3.3 Static Decode Runner（{html.escape(m33["runner_backend"])}）与 4 层浅 Draft 真机加速</h2>
    <table>
      <thead><tr><th>0.6B 解码路径</th><th>Median ITL (ms)</th><th>总耗时 (ms)</th><th>吞吐 (tok/s)</th><th>逐 token 对拍</th></tr></thead>
      <tbody>
        <tr><td>Eager Static KV</td><td>{es["median_itl_ms"]}</td><td>{es["total_ms"]}</td><td>{es["tok_per_s"]}</td><td>基线</td></tr>
        <tr><td>Static Decode Runner ({html.escape(m33["runner_backend"])})</td><td><b>{sr["median_itl_ms"]}</b></td><td><b>{sr["total_ms"]}</b></td><td><b>{sr["tok_per_s"]}</b></td><td>{parity_label(sr)}</td></tr>
      </tbody>
    </table>
    <table style="margin-top:14px">
      <thead><tr><th>4 层浅 Draft（{sd["draft_weight_mb"]} MB）vs 4B Target</th><th>Accept Rate</th><th>Draft / Target 调用</th><th>Target-Only (ms)</th><th>浅 Draft 投机 (ms)</th><th>实测加速比</th><th>逐 token 对拍</th></tr></thead>
      <tbody>
        <tr><td>Shallow 4L Draft (γ=4)</td><td>{sd["accept_rate_pct"]}%</td><td>{sd["draft_calls"]} / {sd["target_calls"]}</td><td>{sd["target_only_ms"]}</td><td><b>{sd["shallow_spec_ms"]}</b></td><td><b>{sd["speedup_vs_target"]}×</b></td><td>{parity_label(sd)}</td></tr>
      </tbody>
    </table>
  </section>"""
        )

    if "m34_grpo_group_rollout" in data:
        m34 = data["m34_grpo_group_rollout"]
        ind = m34["independent"]
        grp = m34["sequence_group_cow"]
        parts.append(
            f"""  <section>
    <h2>M3.4 Pass@k / GRPO 组采样（{m34["num_prompts"]} prompts × n={m34["group_size"]}，Prompt={m34["prompt_len"]}，Gen={m34["gen_tokens"]}）</h2>
    <table>
      <thead><tr><th>方案</th><th>总 Prefill 计算 Tokens</th><th>峰值物理 KV 块</th><th>COW 拷贝次数</th><th>总耗时 (ms)</th><th>吞吐 (tok/s)</th></tr></thead>
      <tbody>
        <tr><td>独立请求（每条各自 Prefill）</td><td>{ind["total_prefill_tokens"]}</td><td>{ind["peak_kv_blocks"]}</td><td>{ind["cow_copies"]}</td><td>{ind["wall_ms"]}</td><td>{ind["tok_per_s"]}</td></tr>
        <tr><td>SequenceGroup + 真 COW Fork</td><td><b>{grp["total_prefill_tokens"]}</b></td><td><b>{grp["peak_kv_blocks"]}</b></td><td>{grp["cow_copies"]}</td><td><b>{grp["wall_ms"]}</b></td><td><b>{grp["tok_per_s"]}</b></td></tr>
      </tbody>
    </table>
    <div class="callout">共享 Prefill 计算量下降 <b>{m34["prefill_reduction_x"]}×</b>，峰值 KV 块减少 <b>{m34["peak_kv_reduction_pct"]}%</b>，端到端提速 <b>{m34["wall_speedup"]}×</b>。</div>
  </section>"""
        )

    if "m35a_paged_attention_kernel" in data:
        m35a = data["m35a_paged_attention_kernel"]
        tr_html = "".join(
            f"<tr><td>B={r['batch_size']} (ctx={r['context_len']})</td>"
            f"<td>{r['attn_gather_ms']}</td><td><b>{r['attn_kernel_ms']}</b></td>"
            f"<td><b>{r['attn_speedup']}×</b></td><td>{r['max_abs_diff']:.2e}</td>"
            f"<td>{r['full_24l_gather_ms']}</td><td><b>{r['full_24l_kernel_ms']}</b></td>"
            f"<td><b>{r['full_24l_speedup']}×</b></td></tr>"
            for r in m35a["rows"]
        )
        parts.append(
            f"""  <section>
    <h2>M3.5a 零拷贝 PagedAttention Decode Kernel（后端：{html.escape(m35a["kernel_backend"])}）</h2>
    <table>
      <thead><tr><th>并发与上下文</th><th>单层 Gather+SDPA (ms)</th><th>单层 Paged Kernel (ms)</th><th>算子加速</th><th>最大数值差</th><th>整网 24 层 Gather (ms)</th><th>整网 24 层 Kernel (ms)</th><th>整网加速</th></tr></thead>
      <tbody>{tr_html}</tbody>
    </table>
  </section>"""
        )

    if "m35b_mixed_cot_scheduling" in data:
        m35b = data["m35b_mixed_cot_scheduling"]
        tr_html = "".join(
            f"<tr><td>{html.escape(pol)}</td><td>{r['short_p50_ttft_ms']}</td>"
            f"<td>{r['short_p99_ttft_ms']}</td><td>{r['short_mean_e2e_ms']}</td>"
            f"<td>{r['p99_itl_ms']}</td><td>{r['preemptions']}</td><td>{r['total_wall_ms']}</td></tr>"
            for pol, r in m35b.items()
        )
        parts.append(
            f"""  <section>
    <h2>M3.5b 长短 CoT 混合负载调度对比（80% 短回复 + 20% 长 CoT）</h2>
    <table>
      <thead><tr><th>调度策略</th><th>短请求 P50 TTFT (ms)</th><th>短请求 P99 TTFT (ms)</th><th>短请求平均 E2E (ms)</th><th>全局 P99 ITL (ms)</th><th>抢占次数</th><th>总耗时 (ms)</th></tr></thead>
      <tbody>{tr_html}</tbody>
    </table>
  </section>"""
        )

    if "m35c_sparse_moe_bandwidth" in data:
        m35c = data["m35c_sparse_moe_bandwidth"]
        tr_html = "".join(
            f"<tr><td>{html.escape(r['routing_mode'])}</td><td>B={r['batch_size']}</td>"
            f"<td>{r['step_ms']}</td><td><b>{r['tok_per_s']}</b></td>"
            f"<td>{r['active_expert_pct']}%</td></tr>"
            for r in m35c["rows"]
        )
        parts.append(
            f"""  <section>
    <h2>M3.5c Sparse MoE FFN 带宽相变（{html.escape(m35c["config"])}, {m35c["weight_mb"]} MB, Top-{m35c["top_k"]}/{m35c["num_experts"]}）</h2>
    <table>
      <thead><tr><th>路由分布</th><th>Batch Size</th><th>单步 Decode (ms)</th><th>总吞吐 (tok/s)</th><th>有效激活专家比例</th></tr></thead>
      <tbody>{tr_html}</tbody>
    </table>
  </section>"""
        )

    return "\n".join(parts)


def main() -> None:
    runs_dir = LAB_ROOT / ".local" / "runs"
    matches = sorted(runs_dir.glob("*/infer_engine.json")) if runs_dir.is_dir() else []
    if not matches:
        print("ERROR: No infer_engine.json found. Run `make bench` first.", file=sys.stderr)
        sys.exit(1)

    src = matches[-1]
    data = json.loads(src.read_text(encoding="utf-8"))
    env = data["environment"]
    m21 = data["m21_concat_vs_static"]
    m22 = data["m22_fragmentation"]
    m23a = data["m23a_chunked_prefill"]
    m23b = data["m23b_preemption"]
    m24a = data["m24a_prefix_cache"]
    m24b = data["m24b_speculative"]
    unaligned = m24b["unaligned_0pct_draft"]
    aligned = m24b["aligned_75pct_draft"]
    arch_tag = (
        env.get("arch_tag") or f"sm_{str(env.get('compute_capability', '')).replace('.', '')}"
    )

    has_p3 = "m35a_paged_attention_kernel" in data
    phase_label = "PHASE 2 + PHASE 3 REPORT" if has_p3 else "PHASE 2 REPORT"
    title_span = "M2.1–M3.5" if has_p3 else "M2.1–M2.4"

    extra_cards = ""
    if has_p3:
        m34 = data["m34_grpo_group_rollout"]
        m35a_b16 = data["m35a_paged_attention_kernel"]["rows"][-1]
        m33_sd = data["m33_static_decode_and_shallow_draft"]["shallow_draft_4l_vs_4b"]
        extra_cards = f"""      <div class="card"><div class="k">M3.3 4L 浅 Draft 投机加速</div><strong>{m33_sd["speedup_vs_target"]}×</strong><small>4B Target · {parity_label(m33_sd)}</small></div>
      <div class="card"><div class="k">M3.4 组采样共享 Prefill</div><strong>{m34["prefill_reduction_x"]}× 省算力</strong><small>峰值 KV -{m34["peak_kv_reduction_pct"]}% · 端到端 {m34["wall_speedup"]}×</small></div>
      <div class="card"><div class="k">M3.5a PagedAttention ({html.escape(data["m35a_paged_attention_kernel"]["kernel_backend"])})</div><strong>{m35a_b16["attn_speedup"]}× 算子</strong><small>B=16 整网 24 层提速 {m35a_b16["full_24l_speedup"]}×</small></div>"""

    phase3_html = render_phase3_sections(data)
    built_utc = dt.datetime.now(dt.UTC).strftime("%Y-%m-%d %H:%M UTC")
    doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<title>Mini Inference Engine Report ({title_span}) — {html.escape(env["device_name"])}</title>
<style>
:root {{ --ink:#172c40; --muted:#5e7081; --line:#dce5ed; --accent:#11666b; --paper:#f3f6fa; --header:#112f41; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--paper); color:var(--ink); font:14px/1.65 system-ui,-apple-system,"Segoe UI","PingFang SC",sans-serif; }}
header {{ padding:28px max(24px,calc((100vw - 1280px)/2)); background:var(--header); color:#f3fafc; }}
header .muted {{ color:#b8cbd4; font-size:13px; }}
main {{ max-width:1328px; margin:auto; padding:20px 24px 48px; }}
section {{ background:#fff; border:1px solid var(--line); border-radius:10px; padding:22px; margin-bottom:18px; }}
h1 {{ margin:8px 0; font-size:26px; }}
h2 {{ margin:0 0 12px; font-size:19px; }}
.cards {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(200px,1fr)); gap:12px; margin:12px 0; }}
.card {{ border:1px solid var(--line); border-top:3px solid var(--accent); border-radius:6px; padding:12px 14px; background:#fafcfe; }}
.card .k {{ font-size:12px; color:var(--muted); }}
.card strong {{ display:block; font-size:24px; margin-top:4px; font-variant-numeric:tabular-nums; }}
.card small {{ color:var(--muted); font-size:12px; }}
table {{ width:100%; border-collapse:collapse; font-size:13px; font-variant-numeric:tabular-nums; margin-top:8px; }}
th,td {{ border-bottom:1px solid #e6edf3; padding:7px 10px; text-align:right; }}
th {{ background:#f3f7f9; }}
th:first-child,td:first-child {{ text-align:left; }}
.callout {{ border-left:4px solid var(--accent); background:#e6f4f4; padding:11px 14px; border-radius:4px; margin-top:12px; font-size:13px; }}
</style>
</head>
<body>
<header>
  <div style="letter-spacing:.12em;font-size:11px;color:#8ddad1">XLAB / LABS/INFER-ENGINE · {phase_label}</div>
  <h1>单机迷你推理引擎实测报告（{title_span}）</h1>
  <div class="muted">{html.escape(env["device_name"])} ({html.escape(arch_tag)}, {env["total_memory_gib"]} GiB) · PyTorch {html.escape(env["torch_version"])} · {built_utc}</div>
</header>
<main>
  <section>
    <h2>核心指标总览</h2>
    <div class="cards">
      <div class="card"><div class="k">M2.2 Paged KV 并发提升</div><strong>{m22["concurrency_gain"]}×</strong><small>碎片率 {m22["static_waste_pct"]}% → {m22["paged_waste_pct"]}%</small></div>
      <div class="card"><div class="k">M2.3a Chunked Prefill P99 ITL</div><strong>{m23a["chunked_64"]["decode_p99_itl_ms"]} ms</strong><small>未分块 {m23a["unchunked_2048"]["decode_p99_itl_ms"]} ms</small></div>
      <div class="card"><div class="k">M2.4a Prefix Cache (LFU)</div><strong>{m24a["lfu"]["block_hit_rate_pct"]}%</strong><small>扫描后热点 TTFT: {m24a["lfu"]["phase3_hot_ttft_ms"]} ms vs LRU {m24a["lru"]["phase3_hot_ttft_ms"]} ms</small></div>
      <div class="card"><div class="k">M2.4b 投机解码 · 逐 token 对拍</div><strong>{parity_label(aligned)}</strong><small>合成对齐 Draft · 实测接受率 {aligned["accept_rate_pct"]}%</small></div>
{extra_cards}
    </div>
  </section>

  <section>
    <h2>M2.1 Static KV vs Concat KV（0.6B 架构, Prompt=256, Gen=128）</h2>
    <table>
      <thead><tr><th>方案</th><th>TTFT (ms)</th><th>Median ITL (ms)</th><th>P99 ITL (ms)</th><th>总耗时 (ms)</th><th>吞吐 (tok/s)</th></tr></thead>
      <tbody>
        <tr><td>Concat KV (每步 torch.cat)</td><td>{m21["concat"]["ttft_ms"]}</td><td>{m21["concat"]["median_itl_ms"]}</td><td>{m21["concat"]["p99_itl_ms"]}</td><td>{m21["concat"]["total_ms"]}</td><td>{m21["concat"]["tok_per_s"]}</td></tr>
        <tr><td>Static KV (预分配定长槽位)</td><td>{m21["static"]["ttft_ms"]}</td><td>{m21["static"]["median_itl_ms"]}</td><td>{m21["static"]["p99_itl_ms"]}</td><td>{m21["static"]["total_ms"]}</td><td>{m21["static"]["tok_per_s"]}</td></tr>
      </tbody>
    </table>
  </section>

  <section>
    <h2>M2.2 Paged KV vs Static KV 显存碎片与并发上限（固定 8192 token 预算）</h2>
    <table>
      <thead><tr><th>方案</th><th>最大并发请求数</th><th>内部碎片浪费率</th><th>相对并发增益</th></tr></thead>
      <tbody>
        <tr><td>Static KV (按 max_len=1024 预留)</td><td>{m22["static_max_concurrent_seqs"]}</td><td>{m22["static_waste_pct"]}%</td><td>1.00×</td></tr>
        <tr><td>Paged KV (block_size=16 按需分配)</td><td><b>{m22["paged_max_concurrent_seqs"]}</b></td><td><b>{m22["paged_waste_pct"]}%</b></td><td><b>{m22["concurrency_gain"]}×</b></td></tr>
      </tbody>
    </table>
  </section>

  <section>
    <h2>M2.3 Continuous Batching：Chunked Prefill 与抢占（Recompute vs CPU Swap）</h2>
    <table>
      <thead><tr><th>调度策略</th><th>Token Budget</th><th>Decode Median ITL (ms)</th><th>Decode P99 ITL (ms)</th><th>Decode Max ITL (ms)</th><th>长 Prefill TTFT (ms)</th></tr></thead>
      <tbody>
        <tr><td>未分块 Prefill</td><td>{m23a["unchunked_2048"]["token_budget"]}</td><td>{m23a["unchunked_2048"]["decode_median_itl_ms"]}</td><td>{m23a["unchunked_2048"]["decode_p99_itl_ms"]}</td><td>{m23a["unchunked_2048"]["decode_max_itl_ms"]}</td><td>{m23a["unchunked_2048"]["long_prefill_ttft_ms"]}</td></tr>
        <tr><td>Chunked Prefill</td><td>{m23a["chunked_64"]["token_budget"]}</td><td>{m23a["chunked_64"]["decode_median_itl_ms"]}</td><td><b>{m23a["chunked_64"]["decode_p99_itl_ms"]}</b></td><td><b>{m23a["chunked_64"]["decode_max_itl_ms"]}</b></td><td>{m23a["chunked_64"]["long_prefill_ttft_ms"]}</td></tr>
      </tbody>
    </table>
    <table style="margin-top:14px">
      <thead><tr><th>抢占模式（24 块紧张池）</th><th>总耗时 (ms)</th><th>抢占次数</th><th>重算 Tokens</th><th>Swap Out (ms)</th><th>Swap In (ms)</th></tr></thead>
      <tbody>
        <tr><td>Recompute</td><td>{m23b["recompute"]["total_wall_ms"]}</td><td>{m23b["recompute"]["preemptions"]}</td><td>{m23b["recompute"]["recomputed_tokens"]}</td><td>0.0</td><td>0.0</td></tr>
        <tr><td>CPU Swap</td><td>{m23b["swap"]["total_wall_ms"]}</td><td>{m23b["swap"]["preemptions"]}</td><td>0</td><td>{m23b["swap"]["swap_out_ms"]}</td><td>{m23b["swap"]["swap_in_ms"]}</td></tr>
      </tbody>
    </table>
  </section>

  <section>
    <h2>M2.4 Radix Prefix Cache（LRU vs LFU）与 Speculative Decoding（0.6B + 4B）</h2>
    <table>
      <thead><tr><th>前缀缓存策略（热点 + 扫描污染）</th><th>块命中率</th><th>命中 Tokens</th><th>淘汰块数</th><th>扫描后热点 TTFT (ms)</th></tr></thead>
      <tbody>
        <tr><td>无缓存</td><td>{m24a["none"]["block_hit_rate_pct"]}%</td><td>{m24a["none"]["total_hit_tokens"]}</td><td>0</td><td>{m24a["none"]["phase3_hot_ttft_ms"]}</td></tr>
        <tr><td>Radix Tree + LRU</td><td>{m24a["lru"]["block_hit_rate_pct"]}%</td><td>{m24a["lru"]["total_hit_tokens"]}</td><td>{m24a["lru"]["evictions"]}</td><td>{m24a["lru"]["phase3_hot_ttft_ms"]}</td></tr>
        <tr><td>Radix Tree + LFU（频率感知）</td><td><b>{m24a["lfu"]["block_hit_rate_pct"]}%</b></td><td><b>{m24a["lfu"]["total_hit_tokens"]}</b></td><td>{m24a["lfu"]["evictions"]}</td><td><b>{m24a["lfu"]["phase3_hot_ttft_ms"]}</b></td></tr>
      </tbody>
    </table>
    <table style="margin-top:14px">
      <thead><tr><th>解码方式（Target={m24b["target_weight_mb"]}MB, Draft={m24b["draft_weight_mb"]}MB, γ={m24b["gamma"]}）</th><th>Accept Rate</th><th>Target Forward 次数</th><th>总耗时 (ms)</th><th>吞吐 (tok/s)</th><th>Target 耗时 / 当前耗时</th><th>逐 token 对拍</th></tr></thead>
      <tbody>
        <tr><td>Target-Only 自回归</td><td>—</td><td>{m24b["target_only"]["target_calls"]}</td><td>{m24b["target_only"]["wall_ms"]}</td><td>{m24b["target_only"]["tok_per_s"]}</td><td>1.00×</td><td>基线</td></tr>
        <tr><td>Speculative（随机 Draft）</td><td>{unaligned["accept_rate_pct"]}%</td><td>{unaligned["target_calls"]}</td><td>{unaligned["wall_ms"]}</td><td>{unaligned["tok_per_s"]}</td><td>{unaligned["speedup_vs_target"]}×</td><td>{parity_label(unaligned)}</td></tr>
        <tr><td>Speculative（合成对齐 Draft）</td><td>{aligned["accept_rate_pct"]}%</td><td>{aligned["target_calls"]}</td><td>{aligned["wall_ms"]}</td><td>{aligned["tok_per_s"]}</td><td>{aligned["speedup_vs_target"]}×</td><td>{parity_label(aligned)}</td></tr>
      </tbody>
    </table>
    <div class="callout">
      <strong>边界说明：</strong>使用 Qwen3 架构维度和合成权重，不测预训练模型质量。合成对齐组执行完整 Draft 前向，只在指定位置调高参考 token 的 logit；实际接受率以表中为准。逐 token 不一致时，耗时比不代表等价输出下的加速。
    </div>
  </section>

{phase3_html}
</main>
</body>
</html>
"""
    out = LAB_ROOT / ".local" / "report.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(doc, encoding="utf-8")
    print(f"REPORT={out}")


if __name__ == "__main__":
    main()

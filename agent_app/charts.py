"""Render charts and diagrams from the actual captured trace JSON files.

Every chart reads ``traces/<scenario>_spans.json`` (real sentry-sdk span
payloads captured locally) and is labelled as a local SDK trace capture —
nothing here pretends to be a screenshot of the Sentry UI.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch, Patch

from .config import PRICING_NOTE
from .metrics import compare_metrics
from .telemetry import canonical_attrs, parse_bool, span_failed

# Keep "$0.15" literal instead of matplotlib mathtext.
plt.rcParams["text.parse_math"] = False

# Visual palette (light theme for readability in DEV posts / README previews)
LIGHT_BG = "#FFFFFF"
LIGHT_PANEL = "#F5F7FB"
LIGHT_TEXT = "#121826"
LIGHT_MUTED = "#5B6474"
LIGHT_GRID = "#D8DEE9"

COLOR_BUGGY = "#EB5757"
COLOR_FIXED = "#27AE60"
COLOR_AGENT = "#8B7BF7"
COLOR_CHAT = "#2D9CDB"
COLOR_TOOL_OK = "#2BB673"
COLOR_TOOL_ERR = "#EB5757"
COLOR_CACHE = "#F2C94C"


def _ms_label(ms: float) -> str:
    if ms >= 1000:
        return f"{ms / 1000:.2f} s"
    if ms >= 10:
        return f"{ms:.0f} ms"
    return f"{ms:.1f} ms"


def _load_capture(traces_dir: Path, scenario: str) -> Dict[str, Any]:
    return json.loads((traces_dir / f"{scenario}_spans.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# 01 — trace waterfall comparison
# ---------------------------------------------------------------------------

def _waterfall_rows(capture: Dict[str, Any]) -> List[dict]:
    spans = capture["spans"]
    root = next((s for s in spans if s.get("is_segment")), None)
    others = [s for s in spans if not s.get("is_segment")]
    others.sort(key=lambda s: (s["start_offset_ms"], s["span_id"] or ""))
    rows = []
    if root is not None:
        rows.append(root)
    rows.extend(others)
    return rows


def _draw_waterfall_panel(ax, capture: Dict[str, Any], panel_title: str) -> None:
    metrics = capture["metrics"]
    rows = _waterfall_rows(capture)
    total_ms = max((r["start_offset_ms"] + r["duration_ms"] for r in rows), default=1.0)
    total_s = max(total_ms / 1000.0, 0.001)

    ax.set_facecolor(LIGHT_PANEL)
    for i, span in enumerate(rows):
        attrs = canonical_attrs(span["attributes"])
        op = attrs.get("gen_ai.operation.name")
        status = span.get("status")
        start_s = span["start_offset_ms"] / 1000.0
        dur_s = max(span["duration_ms"] / 1000.0, total_s * 0.0025)

        if op == "invoke_agent":
            color = COLOR_AGENT
            label = f"invoke_agent TraceLedger  ({_ms_label(span['duration_ms'])})"
            text_color = "white"
        elif op == "chat":
            color = COLOR_CHAT
            label = f"chat {attrs.get('gen_ai.request.model', '')}  ({_ms_label(span['duration_ms'])})"
            text_color = "white"
        elif op == "execute_tool":
            is_cache = parse_bool(attrs.get("traceledger.cache.hit")) is True
            if span_failed(status,attrs.get("http.response.status_code")):
                color = COLOR_TOOL_ERR
            elif is_cache:
                color = COLOR_CACHE
            else:
                color = COLOR_TOOL_OK
            attempts = int(attrs.get("traceledger.http.attempts") or 0)
            notes = []
            if is_cache:
                notes.append("cache hit")
            if attempts > 1:
                notes.append(f"{attempts} attempts")
            code = attrs.get("http.response.status_code")
            if span_failed(status,code) and code:
                notes.append(f"HTTP {code}")
            note = ("  ·  " + " · ".join(notes)) if notes else ""
            label = f"execute_tool web_fetch  ({_ms_label(span['duration_ms'])}){note}"
            text_color = "#121826" if is_cache else "white"
        else:
            color = LIGHT_MUTED
            label = span.get("name", "span")
            text_color = "white"

        ax.barh(
            y=i,
            width=dur_s,
            left=start_s,
            height=0.62,
            color=color,
            edgecolor="#B58B00" if color == COLOR_CACHE else "none",
            linewidth=0.6,
            zorder=3,
        )

        # place the label: inside if the bar is wide, else right, else left (no clipping)
        est_text_s = len(label) * 0.0052 * total_s
        if dur_s / total_s >= 0.30:
            ax.text(
                start_s + dur_s / 2.0, i, label,
                ha="center", va="center", fontsize=8.2, color=text_color,
                fontweight="bold", zorder=5,
            )
        elif start_s + dur_s + est_text_s < total_s * 0.99:
            ax.text(
                start_s + dur_s + total_s * 0.005, i, label,
                ha="left", va="center", fontsize=8.0, color=LIGHT_TEXT, zorder=5,
            )
        else:
            ax.text(
                max(start_s - total_s * 0.005, total_s * 0.005), i, label,
                ha="right", va="center", fontsize=8.0, color=LIGHT_TEXT, zorder=5,
            )

    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels([f"{i + 1:>2}" for i in range(len(rows))], fontsize=8, color=LIGHT_MUTED)
    ax.invert_yaxis()
    ax.set_xlim(0, total_s * 1.01)
    ax.set_ylim(len(rows) - 0.4, -0.7)
    ax.grid(axis="x", color=LIGHT_GRID, linewidth=0.8, zorder=0)
    ax.set_axisbelow(True)
    ax.tick_params(axis="x", labelsize=8.5, colors=LIGHT_MUTED)
    ax.tick_params(axis="y", length=0)
    for spine in ("top", "right", "left"):
        ax.spines[spine].set_visible(False)
    ax.spines["bottom"].set_color(LIGHT_GRID)
    ax.set_xlabel("seconds since agent start (SDK span timestamps)", fontsize=8.5, color=LIGHT_MUTED)

    ax.set_title(panel_title, loc="left", fontsize=11.5, color=LIGHT_TEXT, fontweight="bold", pad=18)
    subtitle = (
        f"total {_ms_label(metrics['latency_ms'])}  ·  {metrics['chat_calls']} model calls  ·  "
        f"{metrics['tool_calls']} tool calls  ·  {metrics['failed_tool_calls']} failed  ·  "
        f"{metrics['http_attempts']} HTTP attempts  ·  {metrics['duplicate_fetches']} duplicate fetches  ·  "
        f"{metrics['cache_hits']} cache hits  ·  {_fmt_cell(metrics['input_tokens'], 'tokens')} input tokens  ·  "
        f"{_fmt_cell(metrics['estimated_cost_total_usd'], 'USD')} est."
    )
    ax.text(0.0, 1.014, subtitle, transform=ax.transAxes, fontsize=8.8, color=LIGHT_MUTED, va="bottom")


def make_waterfall_chart(buggy: Dict[str, Any], fixed: Dict[str, Any], out_path: Path) -> Path:
    fig = plt.figure(figsize=(16, 12.0), dpi=200, facecolor=LIGHT_BG)
    gs = fig.add_gridspec(2, 1, height_ratios=[1.5, 1.0], hspace=0.28,
                          left=0.055, right=0.99, top=0.905, bottom=0.075)

    ax1 = fig.add_subplot(gs[0])
    _draw_waterfall_panel(
        ax1,
        buggy,
        "BEFORE — buggy profile: no cache, blind retries incl. HTTP 404, full pages re-sent every turn",
    )
    ax2 = fig.add_subplot(gs[1])
    _draw_waterfall_panel(
        ax2,
        fixed,
        "AFTER — fixed profile: URL normalisation + TTL cache, retry 429/5xx only, fail fast 404, focus passages, budgets",
    )

    fig.suptitle(
        "TraceLedger — tool-call waterfall, before vs after (local sentry-sdk trace capture)",
        fontsize=17, fontweight="bold", color=LIGHT_TEXT, x=0.055, ha="left", y=0.975,
    )
    fig.text(
        0.055, 0.945,
        "Real gen_ai.* spans emitted by sentry-sdk 3.x and captured with a custom Transport — "
        "simulated mode (deterministic latency model, no network/LLM calls). NOT a Sentry UI screenshot.",
        fontsize=9.6, color=LIGHT_MUTED, ha="left",
    )

    legend_handles = [
        Patch(facecolor=COLOR_AGENT, label="invoke_agent span (root)"),
        Patch(facecolor=COLOR_CHAT, label="chat span (gen_ai.chat)"),
        Patch(facecolor=COLOR_TOOL_OK, label="execute_tool ok"),
        Patch(facecolor=COLOR_TOOL_ERR, label="execute_tool error"),
        Patch(facecolor=COLOR_CACHE, edgecolor="#B58B00", label="execute_tool served from cache"),
    ]
    fig.legend(
        handles=legend_handles, loc="lower left", bbox_to_anchor=(0.055, 0.012),
        ncol=5, frameon=False, fontsize=9, labelcolor=LIGHT_TEXT,
    )
    fig.text(
        0.99, 0.018,
        "Source: traces/buggy_spans.json · traces/fixed_spans.json",
        fontsize=8.5, color=LIGHT_MUTED, ha="right",
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=200, facecolor=LIGHT_BG)
    plt.close(fig)
    return out_path


# ---------------------------------------------------------------------------
# 02 — before/after metric bars
# ---------------------------------------------------------------------------

def _bar_pair(ax, title: str, subtitle: str, before: float | None, after: float | None,
              fmt, delta_text: str, lower_is_better: bool = True) -> None:
    ax.set_facecolor(LIGHT_PANEL)
    colors = [COLOR_BUGGY, COLOR_FIXED]
    values=[before,after]
    known=[(i,v) for i,v in enumerate(values) if v is not None]
    top=max([v for _,v in known]+[1e-12])
    ax.set_ylim(0,top*1.42)
    for i,value in enumerate(values):
        if value is None:
            ax.text(i,top*.15,"unknown",ha="center",va="bottom",fontsize=12,color=LIGHT_MUTED)
        else:
            ax.bar(i,value,width=.56,color=colors[i],zorder=3)
            ax.text(i,value+top*.04,fmt(value),ha="center",va="bottom",fontsize=13,fontweight="bold",color=LIGHT_TEXT)
    if before is None or after is None:
        badge_color=LIGHT_MUTED
    else:
        good=(after<before) if lower_is_better else (after>before)
        badge_color="#1E8E4E" if good else ("#C0392B" if before!=after else LIGHT_MUTED)
    ax.text(
        0.5, 0.90, delta_text, transform=ax.transAxes, ha="center", va="center",
        fontsize=12.5, fontweight="bold", color=badge_color,
        bbox=dict(boxstyle="round,pad=0.32", facecolor="white", edgecolor=badge_color, linewidth=1.1),
    )
    ax.set_xticks([0, 1])
    ax.set_xticklabels(["Buggy\n(before)", "Fixed\n(after)"], fontsize=10, color=LIGHT_TEXT)
    ax.set_yticks([])
    ax.tick_params(axis="x", length=0)
    for spine in ("top", "right", "left"):
        ax.spines[spine].set_visible(False)
    ax.spines["bottom"].set_color(LIGHT_GRID)
    ax.set_title(title, loc="left", fontsize=12, fontweight="bold", color=LIGHT_TEXT, pad=22)
    ax.text(0.0, 1.015, subtitle, transform=ax.transAxes, fontsize=8.6, color=LIGHT_MUTED, va="bottom")
    ax.grid(axis="y", color=LIGHT_GRID, linewidth=0.8, zorder=0)
    ax.set_axisbelow(True)


def _delta_label(row: dict) -> str:
    d = row["delta_pct"]
    if d is None:
        if row.get("before") is None or row.get("after") is None:
            return "unknown"
        delta=row.get("delta_abs", row["after"]-row["before"])
        return f"{delta:+g} (absolute)"
    arrow = "↓" if d < 0 else ("↑" if d > 0 else "→")
    return f"{arrow} {abs(d):.0f}%"


def make_before_after_chart(buggy: Dict[str, Any], fixed: Dict[str, Any], out_path: Path) -> Path:
    comp = compare_metrics(buggy["metrics"], fixed["metrics"])
    by_key = comp["by_key"]

    fig, axes = plt.subplots(2, 3, figsize=(16, 10.2), dpi=200, facecolor=LIGHT_BG)
    fig.subplots_adjust(left=0.045, right=0.985, top=0.84, bottom=0.10, hspace=0.46, wspace=0.20)

    latency_s = (by_key["latency_ms"]["before"] / 1000.0, by_key["latency_ms"]["after"] / 1000.0)
    _bar_pair(
        axes[0][0], "End-to-end latency",
        "invoke_agent root span duration",
        latency_s[0], latency_s[1],
        fmt=lambda v: f"{v:.2f} s",
        delta_text=_delta_label(by_key["latency_ms"]),
    )

    _bar_pair(
        axes[0][1], "Input tokens (sum over turns)",
        "gen_ai.usage.input_tokens on chat spans",
        by_key["input_tokens"]["before"], by_key["input_tokens"]["after"],
        fmt=lambda v: f"{v:,.0f}",
        delta_text=_delta_label(by_key["input_tokens"]),
    )

    _bar_pair(
        axes[0][2], "Estimated cost per run (USD)",
        "list-price estimate for measured tokens",
        by_key["estimated_cost_total_usd"]["before"],
        by_key["estimated_cost_total_usd"]["after"],
        fmt=lambda v: f"${v:.5f}",
        delta_text=_delta_label(by_key["estimated_cost_total_usd"]),
    )

    _bar_pair(
        axes[1][0], "Tool calls",
        "execute_tool spans",
        float(by_key["tool_calls"]["before"]), float(by_key["tool_calls"]["after"]),
        fmt=lambda v: f"{v:.0f}",
        delta_text=_delta_label(by_key["tool_calls"]),
    )

    _bar_pair(
        axes[1][1], "Failed tool calls",
        "execute_tool spans with explicit failure status",
        float(by_key["failed_tool_calls"]["before"]), float(by_key["failed_tool_calls"]["after"]),
        fmt=lambda v: f"{v:.0f}",
        delta_text=_delta_label(by_key["failed_tool_calls"]),
    )

    _bar_pair(
        axes[1][2], "Duplicate fetches",
        "repeat network fetches of the same canonical URL",
        float(by_key["duplicate_fetches"]["before"]), float(by_key["duplicate_fetches"]["after"]),
        fmt=lambda v: f"{v:.0f}",
        delta_text=_delta_label(by_key["duplicate_fetches"]),
    )

    fig.suptitle(
        "TraceLedger — BEFORE vs AFTER, measured from captured Sentry Agent Tracing spans",
        fontsize=17, fontweight="bold", color=LIGHT_TEXT, x=0.045, ha="left", y=0.965,
    )
    fig.text(
        0.045, 0.925,
        "Captured agent runs: every available number comes from the real sentry-sdk spans in "
        "traces/buggy_spans.json and traces/fixed_spans.json. Not a Sentry UI screenshot.",
        fontsize=9.8, color=LIGHT_MUTED, ha="left",
    )
    fig.text(
        0.045, 0.028,
        "Cost note: " + PRICING_NOTE,
        fontsize=8.2, color=LIGHT_MUTED, ha="left",
    )
    fig.text(
        0.985, 0.028,
        "HTTP attempts: {} → {}   ·   retries: {} → {}   ·   cache hits: {} → {}".format(
            by_key["http_attempts"]["before"], by_key["http_attempts"]["after"],
            by_key["retry_attempts"]["before"], by_key["retry_attempts"]["after"],
            by_key["cache_hits"]["before"], by_key["cache_hits"]["after"],
        ),
        fontsize=8.6, color=LIGHT_TEXT, ha="right", fontweight="bold",
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=200, facecolor=LIGHT_BG)
    plt.close(fig)
    return out_path


# ---------------------------------------------------------------------------
# 03 — architecture diagram
# ---------------------------------------------------------------------------

def _box(ax, x, y, w, h, title, body="", face="#EEF3FF", edge="#3B5BDB",
         title_color="#1B2559", body_color="#33415C", title_size=11.5, body_size=8.6,
         body_ls=1.32, body_gap=0.7):
    patch = FancyBboxPatch(
        (x, y), w, h,
        boxstyle="round,pad=0.006,rounding_size=0.9",
        linewidth=1.4, facecolor=face, edgecolor=edge, zorder=2,
    )
    ax.add_patch(patch)
    if not body:
        ax.text(x + w / 2, y + h / 2, title, ha="center", va="center",
                fontsize=title_size, fontweight="bold", color=title_color, zorder=3)
        return patch

    title_lines = title.count("\n") + 1
    ax.text(x + w / 2, y + h - 1.6, title, ha="center", va="top",
            fontsize=title_size, fontweight="bold", color=title_color, zorder=3, linespacing=1.2)
    body_top = y + h - 1.6 - 1.28 * title_lines - body_gap
    ax.text(x + w / 2, body_top, body, ha="center", va="top",
            fontsize=body_size, color=body_color, zorder=3, linespacing=body_ls)
    return patch


def _arrow(ax, x1, y1, x2, y2, color="#3B5BDB", lw=1.8, rad=0.0):
    arr = FancyArrowPatch(
        (x1, y1), (x2, y2),
        arrowstyle="-|>", mutation_scale=15, linewidth=lw, color=color,
        connectionstyle=f"arc3,rad={rad}", zorder=4,
    )
    ax.add_patch(arr)


def make_architecture_diagram(buggy: Dict[str, Any], fixed: Dict[str, Any], out_path: Path) -> Path:
    b = buggy["metrics"]
    f = fixed["metrics"]

    fig, ax = plt.subplots(figsize=(18, 14), dpi=200, facecolor=LIGHT_BG)
    fig.subplots_adjust(left=0.008, right=0.992, top=0.992, bottom=0.008)
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis("off")

    ax.text(2.0, 98.6, "TraceLedger — architecture & Sentry Agent Tracing instrumentation",
            fontsize=18, fontweight="bold", color=LIGHT_TEXT, ha="left", va="top")
    ax.text(2.0, 94.6,
            "One agent loop, two profiles. Real sentry-sdk 3.x gen_ai.* spans flow to a Transport that captures JSON "
            "locally and — when SENTRY_DSN is set — also sends them to Sentry through the SDK's HttpTransport.",
            fontsize=10.0, color=LIGHT_MUTED, ha="left", va="top")

    # --- Row 1: the agent pipeline -----------------------------------------
    _box(ax, 2, 79, 17, 13, "Draft memo",
         "6 numbered claims\n+ one cited source URL each\n(messy URL spellings\nin the footnotes)",
         face="#FFF4E6", edge="#E8590C", title_color="#7A3E00", body_size=8.4)
    _box(ax, 22, 79, 25, 13, "TraceLedger agent loop",
         "planner → chat → execute_tool\nclaim ledger (fixed)\nor raw transcript (buggy)\nturn / token budget (fixed)",
         face="#EEF3FF", edge="#3B5BDB", body_size=8.4)
    _box(ax, 50, 79, 20, 13, "Model call (gen_ai.chat)",
         "simulated: scripted turns +\nlatency model (zero cost)\nlive: OpenAI-compatible API",
         face="#E7F5FF", edge="#1C7ED6", title_color="#0B4F8A", body_size=8.4)
    _box(ax, 73, 79, 25, 13, "web_fetch tool\n(gen_ai.execute_tool)",
         "URL normalise + TTL cache (fixed)\nretry 429/5xx only · fail fast 404\nfocus passages (fixed)",
         face="#E6FCF5", edge="#0CA678", title_color="#065F46", body_size=8.4)

    _arrow(ax, 19, 85.5, 22, 85.5, color="#E8590C")
    _arrow(ax, 47, 85.5, 50, 85.5)
    _arrow(ax, 70, 85.5, 73, 85.5)

    # --- Row 2: data sources & answer --------------------------------------
    _box(ax, 73, 58, 25, 14.5, "Fixture web corpus",
         "research.fixture.dev → 200 long report\ndocs.fixture.dev → 200 PARTIAL preview\n"
         "legacy.fixture.dev → permanent 404\napi.fixture.dev → 429→200 · 503→200",
         face="#F4F1FF", edge="#7048E8", title_color="#3B1C8A", body_size=8.2)
    _box(ax, 2, 58, 56, 14.5, "Cited answer + verdicts (from the final model turn)",
         "fixed: C1 supported · C2 supported · C3 unsupported (partial source) · C4 unavailable (404)\n"
         "C5 supported · C6 contradicted  →  6/6 correct verdicts · 4 distinct cited sources\n"
         "buggy: 3/6 correct · 2 distinct cited sources (C3 over-confident from the truncated page, C5/C6 not checked)",
         face="#EBFBEE", edge="#2F9E44", title_color="#1B4332", body_size=8.4)

    _arrow(ax, 85.5, 79, 85.5, 72.5, color="#0CA678")
    _arrow(ax, 73, 65.2, 58, 65.2, color="#7048E8")
    _arrow(ax, 34, 79, 34, 72.5, color="#3B5BDB")
    ax.text(65.5, 66.1, "tool results → model context", fontsize=7.8, color=LIGHT_MUTED, ha="center", va="bottom")

    # --- Row 3: tracing layer ----------------------------------------------
    ax.text(2.0, 53.2, "Sentry Agent Tracing layer (sentry-sdk 3.x, manual instrumentation)",
            fontsize=13, fontweight="bold", color=LIGHT_TEXT, ha="left", va="top")

    _box(ax, 2, 24, 22, 25.5, "invoke_agent TraceLedger",
         "gen_ai.invoke_agent\n(segment root)\n+ gen_ai.conversation.id\n   (scope attribute)\n"
         "+ gen_ai.input / output.messages\n+ tool definitions\n+ verdicts, citations\n+ traceledger.scenario",
         face="#F3F0FF", edge="#6741D9", title_color="#2E1A70", title_size=11, body_size=8.0, body_ls=1.36)

    _box(ax, 27, 38, 22, 11.5, "chat gpt-4o-mini",
         "gen_ai.chat · gen_ai.provider.name\ninput / output / total tokens\ntraceledger.cost.*_usd",
         face="#E7F5FF", edge="#1C7ED6", title_color="#0B4F8A", title_size=10.5, body_size=8.0, body_gap=0.5)
    _box(ax, 27, 24, 22, 11.5, "execute_tool web_fetch",
         "gen_ai.execute_tool · status=error\nhttp.* · error.type · gen_ai.tool.*\ncache.hit · http.attempts",
         face="#E6FCF5", edge="#0CA678", title_color="#065F46", title_size=10.5, body_size=8.0, body_gap=0.5)

    _box(ax, 52, 24, 21, 25.5, "Transport (custom)",
         "SENTRY_DSN set — TeeTransport:\n  SDK HttpTransport → Sentry ingest\n  + local JSON capture\n\n"
         "SENTRY_DSN unset — LocalCapture\n   Transport → local JSON only\n\n"
         "every envelope is real SDK output",
         face="#FFF9DB", edge="#F08C00", title_color="#7A5200", title_size=10.8, body_size=7.9, body_ls=1.34)

    _box(ax, 76, 38, 22, 11.5, "Sentry (SENTRY_DSN set)",
         "Dashboards → AI Agents\n(Overview · Models · Tools)\nAI Spans view · Conversations",
         face="#FFE3E3", edge="#E03131", title_color="#7C1414", title_size=10.5, body_size=8.0, body_gap=0.5)
    _box(ax, 76, 24, 22, 11.5, "Local trace JSON",
         "traces/buggy_spans.json\ntraces/fixed_spans.json\n(+ results/metrics.json)",
         face="#F1F3F5", edge="#495057", title_color="#212529", title_size=10.5, body_size=8.0, body_gap=0.5)
    _box(ax, 76, 11.5, 22, 9.5, "Metrics & charts",
         "screenshots/*.png rendered\nfrom the JSON (matplotlib)",
         face="#F1F3F5", edge="#495057", title_color="#212529", title_size=10.5, body_size=8.0, body_gap=0.5)

    _arrow(ax, 24, 43.5, 27, 43.5, color="#6741D9")
    _arrow(ax, 24, 30.0, 27, 30.0, color="#6741D9")
    _arrow(ax, 49, 43.5, 52, 43.5, color="#6741D9")
    _arrow(ax, 49, 30.0, 52, 30.0, color="#6741D9")
    _arrow(ax, 73, 43.5, 76, 43.5, color="#E03131")
    _arrow(ax, 73, 30.0, 76, 30.0, color="#495057")
    _arrow(ax, 87, 24, 87, 21.0, color="#495057")

    # --- Row 4: BEFORE vs AFTER --------------------------------------------
    ax.text(2.0, 8.9, "BEFORE vs AFTER — what changed in the agent (not in the tracing)",
            fontsize=13, fontweight="bold", color=LIGHT_TEXT, ha="left", va="top")

    _box(ax, 2, 0.3, 47, 7.3, "BEFORE — buggy profile",
         f"no URL normalisation · no cache · blind retries incl. HTTP 404 · generic ToolExecutionError\n"
         f"full raw pages re-sent every turn · no turn/token budget\n"
         f"⇒ {b['latency_ms']/1000:.1f} s · {b['tool_calls']} tool calls · {b['failed_tool_calls']} failed · "
         f"{b['duplicate_fetches']} duplicate fetches · {_fmt_cell(b['input_tokens'], 'tokens')} input tokens · "
         f"{_fmt_cell(b['estimated_cost_total_usd'], 'USD')} · {b['claims_correct']}/6 verdicts",
         face="#FFF0F0", edge="#E03131", title_color="#7C1414", title_size=11, body_size=8.1, body_gap=0.4)
    _box(ax, 51, 0.3, 47, 7.3, "AFTER — fixed profile",
         f"normalise URL + TTL cache · retry 429/5xx with backoff / Retry-After · fail fast 404\n"
         f"structured error kinds · focus passages instead of whole pages · max 4 turns / 8k tokens\n"
         f"⇒ {f['latency_ms']/1000:.1f} s · {f['tool_calls']} tool calls · {f['failed_tool_calls']} failed · "
         f"{f['duplicate_fetches']} duplicate fetches · {f['cache_hits']} cache hit · {_fmt_cell(f['input_tokens'], 'tokens')} input tokens · "
         f"{_fmt_cell(f['estimated_cost_total_usd'], 'USD')} · {f['claims_correct']}/6 verdicts",
         face="#EEFBEF", edge="#2F9E44", title_color="#1B4332", title_size=11, body_size=8.1, body_gap=0.4)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=200, facecolor=LIGHT_BG)
    plt.close(fig)
    return out_path


# ---------------------------------------------------------------------------
# 04 — metrics table image
# ---------------------------------------------------------------------------

def _fmt_cell(value: Any, unit: str) -> str:
    if value is None:
        return "unknown"
    if unit == "USD":
        return f"${float(value):.6f}"
    if unit == "ms":
        return f"{float(value):,.0f} ms"
    if isinstance(value, float):
        return f"{value:,.2f}"
    return f"{int(value):,}"


def make_metrics_table(buggy: Dict[str, Any], fixed: Dict[str, Any], out_path: Path) -> Path:
    comp = compare_metrics(buggy["metrics"], fixed["metrics"])
    rows = comp["rows"]

    fig, ax = plt.subplots(figsize=(13.5, 10.5), dpi=200, facecolor=LIGHT_BG)
    fig.subplots_adjust(left=0.03, right=0.97, top=0.90, bottom=0.05)
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    fig.text(0.03, 0.965, "TraceLedger — measured before/after metrics",
             fontsize=17, fontweight="bold", color=LIGHT_TEXT, ha="left", va="top")
    fig.text(0.03, 0.928,
             "From real sentry-sdk 3.x spans captured locally in traces/buggy_spans.json and traces/fixed_spans.json "
             "(simulated mode). Not a Sentry UI screenshot.",
             fontsize=9.2, color=LIGHT_MUTED, ha="left", va="top")

    col_x = [0.03, 0.50, 0.70, 0.88]
    header = ["Metric", "Buggy (before)", "Fixed (after)", "Change"]
    y = 0.875
    ax.add_patch(FancyBboxPatch((0.02, y - 0.005), 0.96, 0.045,
                                boxstyle="round,pad=0.002,rounding_size=0.008",
                                facecolor="#1B2559", edgecolor="none"))
    for x, h in zip(col_x, header):
        ax.text(x, y + 0.018, h, fontsize=11, fontweight="bold", color="white",
                ha="left" if x == col_x[0] else "right", va="center")

    row_h = 0.055
    y -= 0.02
    for i, row in enumerate(rows):
        y -= row_h
        bg = "#F5F7FB" if i % 2 == 0 else "#FFFFFF"
        ax.add_patch(plt.Rectangle((0.02, y), 0.96, row_h - 0.004, facecolor=bg, edgecolor="none"))
        ax.text(col_x[0] + 0.005, y + row_h / 2, row["label"], fontsize=10.5,
                color=LIGHT_TEXT, va="center", ha="left")
        ax.text(col_x[1], y + row_h / 2, _fmt_cell(row["before"], row["unit"]), fontsize=10.5,
                color=COLOR_BUGGY, va="center", ha="right", fontweight="bold")
        ax.text(col_x[2], y + row_h / 2, _fmt_cell(row["after"], row["unit"]), fontsize=10.5,
                color="#1E8E4E", va="center", ha="right", fontweight="bold")
        d = row["delta_pct"]
        if d is None:
            txt, color = _delta_label(row), LIGHT_MUTED
        else:
            good = (d < 0) if row["lower_is_better"] else (d > 0)
            txt = ("↓ " if d < 0 else ("↑ " if d > 0 else "→ ")) + f"{abs(d):.1f}%"
            color = "#1E8E4E" if good else ("#C0392B" if d != 0 else LIGHT_MUTED)
        ax.text(col_x[3], y + row_h / 2, txt, fontsize=10.5, color=color,
                va="center", ha="right", fontweight="bold")

    fig.text(0.03, 0.032, PRICING_NOTE, fontsize=8.0, color=LIGHT_MUTED, ha="left")
    fig.text(0.03, 0.012,
             "Latency = invoke_agent root span duration. Tokens = gen_ai.usage.* on chat spans. "
             "Estimated cost = traceledger.cost.*_usd attrs.",
             fontsize=8.0, color=LIGHT_MUTED, ha="left")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=200, facecolor=LIGHT_BG)
    plt.close(fig)
    return out_path


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------

def generate_all_charts(traces_dir: Path, screenshots_dir: Path) -> List[Path]:
    traces_dir = Path(traces_dir)
    screenshots_dir = Path(screenshots_dir)
    buggy = _load_capture(traces_dir, "buggy")
    fixed = _load_capture(traces_dir, "fixed")

    out: List[Path] = []
    out.append(make_waterfall_chart(buggy, fixed, screenshots_dir / "01_trace_waterfall_comparison.png"))
    out.append(make_before_after_chart(buggy, fixed, screenshots_dir / "02_token_latency_before_after.png"))
    out.append(make_architecture_diagram(buggy, fixed, screenshots_dir / "03_architecture_diagram.png"))
    out.append(make_metrics_table(buggy, fixed, screenshots_dir / "04_metrics_table.png"))
    return out

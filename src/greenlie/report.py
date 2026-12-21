"""Multi-format renderers: Text, Agent Loop, GitHub PR Proof Card, JSON, and <80 KiB HTML."""

from __future__ import annotations

import html
import json
import math
from typing import Any

from greenlie import __version__
from greenlie.models import CheckReport, HistoryReport, MutantStatus, SlopSeverity


def _ansi(text: str, code: str, enabled: bool) -> str:
    if not enabled:
        return text
    return f"\033[{code}m{text}\033[0m"


def render_text(report: CheckReport, *, color: bool = False) -> str:
    lines: list[str] = []
    score = report.truth_score
    lies = report.green_lies

    if report.fallback_note:
        lines.append(_ansi(f"[info] {report.fallback_note}", "36", color))

    if lies or report.high_slop_count > 0:
        verdict = f"TRUTH SCORE: {score:.1f}% — {len(lies)} GREEN LIE(S) EXPOSED"
        verdict_line = _ansi(verdict, "1;31", color)
    else:
        verdict = f"TRUTH SCORE: {score:.1f}% — 0 GREEN LIES (VERIFIED)"
        verdict_line = _ansi(verdict, "1;32", color)

    lines.append("=" * 72)
    lines.append(f"greenlie v{__version__}  |  {verdict_line}")
    lines.append(
        f"Target: {report.diff_target}  |  Killed: {report.killed_count}/{report.evaluable_count}"
        f"  |  Incompilable: {report.incompilable_count}"
        f"  |  Slop: {len(report.slop_findings)}"
        f"  |  Time: {report.duration_sec:.2f}s"
    )
    if report.test_cmd:
        base_str = (
            f" (baseline {report.baseline_duration_sec:.2f}s)"
            if report.baseline_duration_sec is not None
            else ""
        )
        lines.append(f"Runner: {report.test_cmd}{base_str}")
    lines.append("=" * 72)

    if report.slop_findings:
        lines.append("")
        lines.append(_ansi(f"STATIC TEST-SLOP ({len(report.slop_findings)}):", "1;33", color))
        for f in report.slop_findings:
            sev = f.severity.value.upper()
            sev_colored = _ansi(sev, "31" if f.severity == SlopSeverity.HIGH else "33", color)
            lines.append(f"  [{f.rule_id} {sev_colored}] {f.path}:{f.line} ({f.symbol})")
            lines.append(f"    {f.message}")
            lines.append(f"    Fix: {f.suggestion}")

    if lies:
        lines.append("")
        lines.append(
            _ansi(
                f"SURVIVING GREEN LIES ({len(lies)}) — code broken, tests STILL passed:",
                "1;31",
                color,
            )
        )
        for idx, res in enumerate(lies, start=1):
            m = res.mutant
            lines.append(f"  #{idx} {m.path}:{m.line} [{m.operator}] — {m.description}")
            lines.append(_ansi(f"    - {m.original_line}", "31", color))
            lines.append(_ansi(f"    + {m.mutated_line}", "32", color))
    elif report.evaluable_count > 0:
        lines.append("")
        lines.append(
            _ansi(
                f"All {report.killed_count} injected mutations were caught by your test suite.",
                "32",
                color,
            )
        )
    elif not report.slop_findings:
        lines.append("")
        lines.append("No executable production mutations found in this diff.")

    return "\n".join(lines) + "\n"


def render_agent(report: CheckReport) -> str:
    """Compact token-efficient closed-loop repair contract for AI coding agents."""
    lies = report.green_lies
    lines: list[str] = [
        f"GREENLIE_AUDIT: TRUTH_SCORE={report.truth_score:.1f}% "
        f"GREEN_LIES={len(lies)} KILLED={report.killed_count}/{report.evaluable_count} "
        f"SLOP_HIGH={report.high_slop_count} TARGET={report.diff_target}"
    ]
    if not lies and report.high_slop_count == 0:
        lines.append("STATUS: PASS — All diff mutations killed and zero high-severity test slop.")
        return "\n".join(lines) + "\n"

    lines.append(
        "STATUS: FAIL — Fix every item below, then re-run `greenlie check --format agent`."
    )
    if report.slop_findings:
        lines.append("\n## STATIC_TEST_SLOP")
        for f in report.slop_findings:
            lines.append(
                f"- [{f.rule_id}/{f.severity.value}] `{f.path}:{f.line}` (`{f.symbol}`): "
                f"{f.message} Action: {f.suggestion}"
            )
    if lies:
        lines.append("\n## SURVIVING_GREEN_LIES (tests passed even after breaking production code)")
        for idx, res in enumerate(lies, start=1):
            m = res.mutant
            lines.append(
                f"{idx}. `{m.path}:{m.line}` ({m.operator}): "
                f"changed `{m.original_line}` -> `{m.mutated_line}` and ALL tests STILL passed. "
                f"Action: add a real behavioral/boundary assertion that FAILS on `{m.mutated_line}` "
                f"and PASSES on `{m.original_line}`."
            )
    return "\n".join(lines) + "\n"


def render_pr_comment(report: CheckReport) -> str:
    """GitHub-Flavored Markdown PR Proof Card for viral organic team adoption."""
    score = report.truth_score
    lies = report.green_lies
    badge_emoji = "✅" if (not lies and report.high_slop_count == 0) else "🚨"
    status_label = "Verified — 0 Green Lies" if not lies else f"{len(lies)} Green Lie(s) Exposed"

    lines = [
        f"### {badge_emoji} greenlie Test Truth Audit — **{score:.1f}%** ({status_label})",
        "",
        "| Metric | Value |",
        "| :--- | :--- |",
        f"| **Truth Score** | **{score:.1f}%** ({report.killed_count} killed / {report.evaluable_count} evaluable) |",
        f"| **Green Lies (Survived)** | `{report.survived_count}` |",
        f"| **Static Test-Slop** | `{len(report.slop_findings)}` (`{report.high_slop_count}` high) |",
        f"| **Diff Target** | `{report.diff_target}` ({report.duration_sec:.2f}s) |",
        "",
    ]

    if lies or report.slop_findings:
        lines.append("<details>")
        lines.append(
            f"<summary>Inspect {len(lies)} surviving Green Lie(s) & {len(report.slop_findings)} slop finding(s)</summary>"
        )
        lines.append("")
        if lies:
            lines.append("#### Surviving Mutations (code broken, tests stayed green)")
            for res in lies:
                m = res.mutant
                lines.append(f"- **`{m.path}:{m.line}`** (`{m.operator}` — {m.description})")
                lines.append("```diff")
                lines.append(f"- {m.original_line}")
                lines.append(f"+ {m.mutated_line}")
                lines.append("```")
        if report.slop_findings:
            lines.append("#### Static Test-Slop")
            for f in report.slop_findings:
                lines.append(
                    f"- **`{f.rule_id}`** (`{f.severity.value}`) `{f.path}:{f.line}` `{f.symbol}`: {f.message}"
                )
        lines.append("")
        lines.append("</details>")
        lines.append("")

    lines.append(
        f"<sub>Audited in isolated shadow sandboxes by "
        f"[greenlie v{__version__}](https://github.com/ApacheWang/greenlie) — "
        f"*Catch green lies in AI-written tests.*</sub>"
    )
    return "\n".join(lines) + "\n"


def render_json(report: CheckReport | HistoryReport) -> str:
    return json.dumps(report.to_dict(), indent=2, ensure_ascii=False) + "\n"


def render_html(report: CheckReport) -> str:
    """Self-contained <80 KiB offline interactive HTML Green Lie Autopsy Report."""
    score = report.truth_score
    lies = report.green_lies
    killed = [
        r for r in report.results if r.status in (MutantStatus.KILLED, MutantStatus.KILLED_TIMEOUT)
    ]
    accent = (
        "#10b981"
        if (score >= 99.9 and report.high_slop_count == 0)
        else ("#f59e0b" if score >= 75.0 else "#ef4444")
    )
    radius = 52
    circ = 2 * math.pi * radius
    dash_offset = circ * (1.0 - max(0.0, min(100.0, score)) / 100.0)
    agent_prompt = render_agent(report)

    def esc(s: Any) -> str:
        return html.escape(str(s), quote=True)

    cards_html: list[str] = []
    for res in lies:
        m = res.mutant
        cards_html.append(
            f'<article class="card lie" data-cat="lie">'
            f'<div class="card-head"><span class="pill pill-red">GREEN LIE</span>'
            f'<code class="loc">{esc(m.path)}:{m.line}</code>'
            f'<span class="tag">{esc(m.operator)}</span>'
            f'<span class="dur">{res.duration_sec:.2f}s</span></div>'
            f'<p class="desc">{esc(m.description)} — all tests STILL passed.</p>'
            f'<pre class="diff"><span class="d-del">- {esc(m.original_line)}</span>\n'
            f'<span class="d-add">+ {esc(m.mutated_line)}</span></pre></article>'
        )

    for f in report.slop_findings:
        sev_cls = "pill-red" if f.severity == SlopSeverity.HIGH else "pill-amber"
        cards_html.append(
            f'<article class="card slop" data-cat="slop">'
            f'<div class="card-head"><span class="pill {sev_cls}">{esc(f.rule_id)}</span>'
            f'<code class="loc">{esc(f.path)}:{f.line}</code>'
            f'<span class="tag">{esc(f.symbol)}</span></div>'
            f'<p class="desc">{esc(f.message)}</p>'
            f'<p class="hint">Fix: {esc(f.suggestion)}</p></article>'
        )

    for res in killed:
        m = res.mutant
        badge = "TIMEOUT-KILLED" if res.status == MutantStatus.KILLED_TIMEOUT else "KILLED"
        cards_html.append(
            f'<article class="card killed" data-cat="killed">'
            f'<div class="card-head"><span class="pill pill-green">{badge}</span>'
            f'<code class="loc">{esc(m.path)}:{m.line}</code>'
            f'<span class="tag">{esc(m.operator)}</span>'
            f'<span class="dur">{res.duration_sec:.2f}s</span></div>'
            f'<p class="desc">{esc(m.description)} — caught by tests.</p>'
            f'<pre class="diff"><span class="d-del">- {esc(m.original_line)}</span>\n'
            f'<span class="d-add">+ {esc(m.mutated_line)}</span></pre></article>'
        )

    if not cards_html:
        cards_html.append(
            '<div class="empty">No mutations or test-slop findings in this diff.</div>'
        )

    fallback_banner = (
        f'<div class="banner">{esc(report.fallback_note)}</div>' if report.fallback_note else ""
    )
    prompt_json = json.dumps(agent_prompt).replace("</", "<\\/")

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>greenlie Autopsy — {score:.1f}% Truth Score</title>
<style>
:root{{--bg:#090d16;--panel:#111827;--border:#1f2937;--text:#f3f4f6;--muted:#9ca3af;--red:#ef4444;--green:#10b981;--amber:#f59e0b;--accent:{accent}}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--text);font:14px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}}
.wrap{{max-width:980px;margin:0 auto;padding:28px 20px 60px}}
.hero{{display:grid;grid-template-columns:150px 1fr;gap:24px;align-items:center;background:var(--panel);border:1px solid var(--border);border-radius:16px;padding:22px 24px}}
@media(max-width:640px){{.hero{{grid-template-columns:1fr;text-align:center}}}}
.gauge{{position:relative;width:136px;height:136px;margin:0 auto}}
.gauge svg{{transform:rotate(-90deg);width:136px;height:136px}}
.gauge .val{{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;font-weight:800;font-size:26px;color:var(--accent)}}
.gauge .sub{{font-size:11px;font-weight:600;letter-spacing:.08em;color:var(--muted);text-transform:uppercase}}
h1{{margin:0 0 6px;font-size:22px;letter-spacing:-.02em}}
.meta{{color:var(--muted);font-size:13px;margin:0 0 14px}}
.kpis{{display:flex;flex-wrap:wrap;gap:10px;margin-bottom:14px}}
.kpi{{background:#0b1220;border:1px solid var(--border);border-radius:10px;padding:8px 12px;min-width:110px}}
.kpi b{{display:block;font-size:18px}}.kpi span{{font-size:11px;color:var(--muted);text-transform:uppercase;letter-spacing:.06em}}
.actions{{display:flex;flex-wrap:wrap;gap:10px;align-items:center}}
.btn{{background:var(--accent);color:#061018;border:0;border-radius:8px;padding:8px 14px;font-weight:700;cursor:pointer;font-size:13px}}
.btn:hover{{filter:brightness(1.08)}}
.toast{{font-size:12px;color:var(--green);opacity:0;transition:opacity .2s}}
.toast.show{{opacity:1}}
.banner{{margin:14px 0 0;padding:10px 14px;border-radius:10px;background:#0e1b2e;border:1px solid #1e3a5f;color:#93c5fd;font-size:13px}}
.tabs{{display:flex;gap:8px;margin:22px 0 14px;flex-wrap:wrap}}
.tab{{background:var(--panel);color:var(--muted);border:1px solid var(--border);border-radius:999px;padding:6px 14px;cursor:pointer;font-size:13px;font-weight:600}}
.tab.active{{background:#1e293b;color:var(--text);border-color:#334155}}
.card{{background:var(--panel);border:1px solid var(--border);border-radius:12px;padding:14px 16px;margin-bottom:12px}}
.card.lie{{border-left:4px solid var(--red)}}.card.slop{{border-left:4px solid var(--amber)}}.card.killed{{border-left:4px solid var(--green)}}
.card-head{{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:6px}}
.pill{{font-size:11px;font-weight:800;padding:2px 8px;border-radius:999px;letter-spacing:.04em}}
.pill-red{{background:rgba(239,68,68,.18);color:#fca5a5}}.pill-amber{{background:rgba(245,158,11,.18);color:#fcd34d}}.pill-green{{background:rgba(16,185,129,.18);color:#6ee7b7}}
.loc{{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:13px;color:#e5e7eb}}
.tag{{font-size:12px;color:var(--muted);background:#0b1220;padding:2px 8px;border-radius:6px}}
.dur{{margin-left:auto;font-size:12px;color:var(--muted)}}
.desc{{margin:4px 0 8px;color:#d1d5db;font-size:13px}}.hint{{margin:0;color:#93c5fd;font-size:12px}}
.diff{{margin:0;background:#060a12;border:1px solid var(--border);border-radius:8px;padding:10px 12px;overflow-x:auto;font:12.5px/1.5 ui-monospace,SFMono-Regular,Menlo,monospace}}
.d-del{{color:#fca5a5}}.d-add{{color:#6ee7b7}}
.empty{{text-align:center;color:var(--muted);padding:32px;background:var(--panel);border-radius:12px;border:1px solid var(--border)}}
footer{{margin-top:28px;text-align:center;color:var(--muted);font-size:12px}}
.hidden{{display:none}}
</style>
</head>
<body>
<div class="wrap">
  <section class="hero">
    <div class="gauge">
      <svg viewBox="0 0 136 136">
        <circle cx="68" cy="68" r="{radius}" fill="none" stroke="#1f2937" stroke-width="11"/>
        <circle cx="68" cy="68" r="{radius}" fill="none" stroke="{accent}" stroke-width="11" stroke-linecap="round" stroke-dasharray="{circ:.2f}" stroke-dashoffset="{dash_offset:.2f}"/>
      </svg>
      <div class="val">{score:.1f}%<span class="sub">Truth Score</span></div>
    </div>
    <div>
      <h1>greenlie Test Truth Autopsy</h1>
      <p class="meta">Target: <code>{esc(report.diff_target)}</code> &middot; Runner: <code>{esc(report.test_cmd or "static-only")}</code> &middot; {report.duration_sec:.2f}s</p>
      <div class="kpis">
        <div class="kpi"><b style="color:var(--red)">{report.survived_count}</b><span>Green Lies</span></div>
        <div class="kpi"><b style="color:var(--green)">{report.killed_count}</b><span>Killed</span></div>
        <div class="kpi"><b style="color:var(--amber)">{len(report.slop_findings)}</b><span>Test Slop</span></div>
        <div class="kpi"><b>{report.incompilable_count}</b><span>Skipped Build</span></div>
      </div>
      <div class="actions">
        <button class="btn" id="copyBtn">Copy Fix Prompt for AI Agent</button>
        <span class="toast" id="toast">Copied to clipboard!</span>
      </div>
    </div>
  </section>
  {fallback_banner}
  <nav class="tabs" id="tabs">
    <button class="tab active" data-filter="all">All ({len(lies) + len(report.slop_findings) + len(killed)})</button>
    <button class="tab" data-filter="lie">Green Lies ({len(lies)})</button>
    <button class="tab" data-filter="slop">Test Slop ({len(report.slop_findings)})</button>
    <button class="tab" data-filter="killed">Killed ({len(killed)})</button>
  </nav>
  <main id="cards">{"".join(cards_html)}</main>
  <footer>Generated offline by greenlie v{__version__} — Zero-pollution shadow-sandbox mutation verifier.</footer>
</div>
<script>
const PROMPT={prompt_json};
document.getElementById("copyBtn").addEventListener("click",async()=>{{
  try{{await navigator.clipboard.writeText(PROMPT);const t=document.getElementById("toast");t.classList.add("show");setTimeout(()=>t.classList.remove("show"),1800);}}catch(e){{}}
}});
document.querySelectorAll(".tab").forEach(btn=>btn.addEventListener("click",()=>{{
  document.querySelectorAll(".tab").forEach(b=>b.classList.remove("active"));
  btn.classList.add("active");
  const f=btn.dataset.filter;
  document.querySelectorAll(".card").forEach(c=>c.classList.toggle("hidden",f!=="all"&&c.dataset.cat!==f));
}}));
</script>
</body>
</html>
"""


def render_history_text(report: HistoryReport) -> str:
    lines = [
        "=" * 78,
        f"greenlie v{__version__} History Benchmark  |  Overall Truth Score: {report.overall_truth_score:.1f}%",
        f"Repo: {report.repo_root}  |  Ref: {report.ref}  |  Killed: {report.total_killed}  |  Green Lies: {report.total_survived}  |  Time: {report.duration_sec:.1f}s",
        "=" * 78,
        f"{'SHA':10s} {'DATE':12s} {'TRUTH':8s} {'LIES':6s} {'KILL':6s} {'SLOP':6s} {'STATUS':16s} SUBJECT",
        "-" * 78,
    ]
    for r in report.rows:
        slop = f"{r.slop_high}H/{r.slop_medium}M"
        lines.append(
            f"{r.commit_sha:10s} {r.author_date:12s} {r.truth_score:6.1f}%  {r.survived:<6d} {r.killed:<6d} {slop:6s} {r.status:16s} {r.subject[:48]}"
        )
    return "\n".join(lines) + "\n"


def render_history_html(report: HistoryReport) -> str:
    """Self-contained <80 KiB multi-commit HTML benchmark leaderboard."""

    def esc(s: Any) -> str:
        return html.escape(str(s), quote=True)

    rows_html: list[str] = []
    for r in report.rows:
        color = (
            "#10b981"
            if r.survived == 0 and r.status == "AUDITED"
            else ("#f59e0b" if r.truth_score >= 70 else "#ef4444")
        )
        rows_html.append(
            f"<tr><td><code>{esc(r.commit_sha)}</code></td>"
            f"<td>{esc(r.author_date)}</td>"
            f'<td style="font-weight:700;color:{color}">{r.truth_score:.1f}%</td>'
            f'<td style="color:#fca5a5">{r.survived}</td>'
            f'<td style="color:#6ee7b7">{r.killed}</td>'
            f"<td>{r.slop_high}H / {r.slop_medium}M</td>"
            f"<td><span class='st'>{esc(r.status)}</span></td>"
            f"<td>{esc(r.subject)}</td></tr>"
        )

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>greenlie History Benchmark — {report.overall_truth_score:.1f}%</title>
<style>
body{{margin:0;background:#090d16;color:#f3f4f6;font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}}
.wrap{{max-width:1060px;margin:0 auto;padding:28px 20px 60px}}
.head{{background:#111827;border:1px solid #1f2937;border-radius:16px;padding:22px 24px;margin-bottom:18px}}
h1{{margin:0 0 6px;font-size:22px}}.sub{{color:#9ca3af;margin:0;font-size:13px}}
.score{{font-size:32px;font-weight:800;color:#10b981;margin:10px 0 4px}}
table{{width:100%;border-collapse:collapse;background:#111827;border:1px solid #1f2937;border-radius:12px;overflow:hidden}}
th,td{{padding:10px 12px;border-bottom:1px solid #1f2937;text-align:left;font-size:13px}}
th{{background:#0b1220;color:#9ca3af;font-size:11px;text-transform:uppercase;letter-spacing:.06em}}
.st{{font-size:11px;padding:2px 7px;border-radius:999px;background:#1e293b;color:#cbd5e1}}
</style></head><body><div class="wrap">
<div class="head"><h1>greenlie Commit History Truth Benchmark</h1>
<div class="score">{report.overall_truth_score:.1f}% Overall Truth Score</div>
<p class="sub">Ref: <code>{esc(report.ref)}</code> &middot; Killed: {report.total_killed} &middot; Green Lies: {report.total_survived} &middot; {report.duration_sec:.1f}s</p></div>
<table><thead><tr><th>SHA</th><th>Date</th><th>Truth</th><th>Lies</th><th>Killed</th><th>Slop</th><th>Status</th><th>Commit</th></tr></thead>
<tbody>{"".join(rows_html)}</tbody></table>
</div></body></html>
"""

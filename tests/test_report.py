from __future__ import annotations

import json

from greenlie.models import (
    CheckReport,
    CommitAuditRow,
    FileDiff,
    HistoryReport,
    Language,
    Mutant,
    MutantResult,
    MutantStatus,
    SlopFinding,
    SlopSeverity,
)
from greenlie.report import (
    render_agent,
    render_history_html,
    render_history_text,
    render_html,
    render_json,
    render_pr_comment,
    render_text,
)


def _sample_report() -> CheckReport:
    m1 = Mutant(
        id="pricing:12:boundary_flip:1",
        path="src/pricing.py",
        language=Language.PYTHON,
        line=12,
        col=11,
        operator="boundary_flip",
        priority=10,
        original_line="if amount <= limit: # <script>alert(1)</script>",
        mutated_line="if amount < limit: # <script>alert(1)</script>",
        mutated_source="",
        description="Mutated `<=` to `<`",
    )
    m2 = Mutant(
        id="pricing:15:arith_flip:2",
        path="src/pricing.py",
        language=Language.PYTHON,
        line=15,
        col=18,
        operator="arith_flip",
        priority=8,
        original_line="return amount - 10",
        mutated_line="return amount + 10",
        mutated_source="",
        description="Mutated `-` to `+`",
    )
    return CheckReport(
        repo_root="/tmp/demo",
        diff_target="HEAD:a1b2c3d",
        test_cmd="pytest -x -q",
        baseline_duration_sec=0.42,
        files_changed=[
            FileDiff("src/pricing.py", Language.PYTHON, False, frozenset({12, 15}), 0, 2)
        ],
        slop_findings=[
            SlopFinding(
                rule_id="GL-SLOP-002",
                severity=SlopSeverity.HIGH,
                path="tests/test_pricing.py",
                line=9,
                symbol="test_smoke",
                message="Test only checks `is not None`.",
                suggestion="Assert exact discount value.",
            )
        ],
        results=[
            MutantResult(m1, MutantStatus.SURVIVED, 0.35, "pytest -x -q", "2 passed"),
            MutantResult(m2, MutantStatus.KILLED, 0.31, "pytest -x -q", "AssertionError"),
        ],
        total_candidates=2,
        capped_at=30,
        duration_sec=1.2,
        fallback_note="Working tree clean — auto-auditing latest commit a1b2c3d",
    )


def test_text_agent_pr_comment_and_json_renderers() -> None:
    rep = _sample_report()

    txt = render_text(rep, color=False)
    assert "50.0%" in txt
    assert "GREEN LIE" in txt.upper()
    assert "src/pricing.py:12" in txt
    assert "GL-SLOP-002" in txt

    agent = render_agent(rep)
    assert "TRUTH_SCORE=50.0%" in agent
    assert "src/pricing.py:12" in agent
    assert "GL-SLOP-002" in agent
    assert "if amount < limit:" in agent

    pr = render_pr_comment(rep)
    assert "greenlie" in pr.lower()
    assert "50.0%" in pr
    assert "<details>" in pr
    assert "https://github.com/ApacheWang/greenlie" in pr

    data = json.loads(render_json(rep))
    assert data["summary"]["truth_score"] == 50.0
    assert data["summary"]["green_lies"] == 1


def test_html_report_is_offline_under_80kib_and_escapes_xss() -> None:
    rep = _sample_report()
    html_out = render_html(rep)
    size_bytes = len(html_out.encode("utf-8"))
    assert size_bytes < 80 * 1024
    assert "<script>alert(1)</script>" not in html_out
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_out
    assert 'src="http' not in html_out.lower()
    assert 'href="https://cdn' not in html_out.lower()
    assert "50.0%" in html_out
    assert "Copy Fix Prompt" in html_out


def test_history_text_and_html_reports() -> None:
    hist = HistoryReport(
        repo_root="/tmp/demo",
        ref="HEAD",
        rows=[
            CommitAuditRow("a1b2c3d4", "feat: checkout", "2026-12-20", 60.0, 3, 2, 1, 0, "AUDITED"),
            CommitAuditRow("e5f6a7b8", "fix: tax", "2026-12-21", 100.0, 5, 0, 0, 0, "AUDITED"),
        ],
        duration_sec=3.5,
    )
    txt = render_history_text(hist)
    assert "80.0%" in txt
    assert "a1b2c3d4" in txt

    html_out = render_history_html(hist)
    assert len(html_out.encode("utf-8")) < 80 * 1024
    assert "80.0%" in html_out
    assert "a1b2c3d4" in html_out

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


def _sample_mutant(mid: str) -> Mutant:
    return Mutant(
        id=mid,
        path="src/calc.py",
        language=Language.PYTHON,
        line=12,
        col=11,
        operator="boundary_flip",
        priority=10,
        original_line="if amount <= limit:",
        mutated_line="if amount < limit:",
        mutated_source="if amount < limit:\n",
        description="Boundary operator <= mutated to <",
    )


def test_truth_score_excludes_incompilable_and_counts_timeout_as_killed() -> None:
    results = [
        MutantResult(_sample_mutant("M1"), MutantStatus.KILLED, 0.4, "pytest", "AssertionError"),
        MutantResult(_sample_mutant("M2"), MutantStatus.KILLED_TIMEOUT, 5.0, "pytest", "timeout"),
        MutantResult(_sample_mutant("M3"), MutantStatus.SURVIVED, 0.3, "pytest", "1 passed"),
        MutantResult(_sample_mutant("M4"), MutantStatus.INCOMPILABLE, 0.1, "pytest", "SyntaxError"),
        MutantResult(_sample_mutant("M5"), MutantStatus.INCOMPILABLE, 0.1, "pytest", "TS2322"),
    ]
    report = CheckReport(
        repo_root="/tmp/repo",
        diff_target="working-tree",
        test_cmd="pytest -x -q",
        baseline_duration_sec=0.35,
        files_changed=[
            FileDiff("src/calc.py", Language.PYTHON, False, frozenset({12}), 0, 1),
        ],
        slop_findings=[
            SlopFinding(
                rule_id="GL-SLOP-001",
                severity=SlopSeverity.HIGH,
                path="tests/test_calc.py",
                line=5,
                symbol="test_smoke",
                message="Test function has no assertions.",
                suggestion="Add behavioral assertions checking outputs or exceptions.",
            ),
            SlopFinding(
                rule_id="GL-SLOP-005",
                severity=SlopSeverity.MEDIUM,
                path="src/calc.py",
                line=1,
                symbol="diff",
                message="Untested diff.",
                suggestion="Add tests.",
            ),
            SlopFinding(
                rule_id="GL-SLOP-005",
                severity=SlopSeverity.INFO,
                path="src/calc.py",
                line=2,
                symbol="scope-creep",
                message="Minor churn.",
                suggestion="Review.",
            ),
        ],
        results=results,
        total_candidates=5,
        capped_at=30,
        duration_sec=5.9,
    )

    assert report.killed_count == 2
    assert report.survived_count == 1
    assert report.incompilable_count == 2
    assert report.evaluable_count == 3
    assert report.truth_score == 66.7
    assert report.high_slop_count == 1
    assert len(report.green_lies) == 1
    assert report.green_lies[0].mutant.id == "M3"

    payload = json.loads(json.dumps(report.to_dict()))
    assert payload["summary"]["truth_score"] == 66.7
    assert payload["summary"]["green_lies"] == 1
    assert payload["summary"]["incompilable"] == 2
    assert payload["summary"]["slop_high"] == 1
    assert len(payload["slop_findings"]) == 3


def test_truth_score_is_100_when_zero_evaluable_mutants() -> None:
    report = CheckReport(
        repo_root="/tmp/repo",
        diff_target="HEAD",
        test_cmd=None,
        baseline_duration_sec=None,
        files_changed=[],
        slop_findings=[],
        results=[
            MutantResult(
                _sample_mutant("M1"), MutantStatus.INCOMPILABLE, 0.1, "go test", "build failed"
            ),
        ],
        total_candidates=1,
        capped_at=30,
        duration_sec=0.2,
    )
    assert report.evaluable_count == 0
    assert report.truth_score == 100.0


def test_history_report_aggregates_truth_score_and_serializes() -> None:
    history = HistoryReport(
        repo_root="/tmp/repo",
        ref="HEAD",
        rows=[
            CommitAuditRow("aaa1111", "feat: discount", "2026-12-20", 50.0, 2, 2, 1, 0, "AUDITED"),
            CommitAuditRow("bbb2222", "fix: clamp", "2026-12-21", 100.0, 4, 0, 0, 0, "AUDITED"),
            CommitAuditRow(
                "ccc3333", "chore: broken", "2026-12-21", 100.0, 0, 0, 0, 0, "BASELINE_FAILED"
            ),
        ],
        duration_sec=4.2,
    )
    assert history.total_killed == 6
    assert history.total_survived == 2
    assert history.overall_truth_score == 75.0
    data = json.loads(json.dumps(history.to_dict()))
    assert data["summary"]["overall_truth_score"] == 75.0
    assert len(data["commits"]) == 3

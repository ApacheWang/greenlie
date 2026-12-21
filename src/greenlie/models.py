"""Core immutable data models for greenlie."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Language(str, Enum):
    PYTHON = "python"
    JAVASCRIPT = "javascript"
    TYPESCRIPT = "typescript"
    GO = "go"
    RUST = "rust"
    OTHER = "other"


class SlopSeverity(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    INFO = "info"


class MutantStatus(str, Enum):
    KILLED = "killed"
    KILLED_TIMEOUT = "killed_timeout"
    SURVIVED = "survived"
    INCOMPILABLE = "incompilable"


@dataclass(frozen=True)
class FileDiff:
    path: str
    language: Language
    is_test: bool
    added_lines: frozenset[int]
    deleted_count: int = 0
    added_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "language": self.language.value,
            "is_test": self.is_test,
            "added_lines": sorted(self.added_lines),
            "deleted_count": self.deleted_count,
            "added_count": self.added_count,
        }


@dataclass(frozen=True)
class SlopFinding:
    rule_id: str
    severity: SlopSeverity
    path: str
    line: int
    symbol: str
    message: str
    suggestion: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "severity": self.severity.value,
            "path": self.path,
            "line": self.line,
            "symbol": self.symbol,
            "message": self.message,
            "suggestion": self.suggestion,
        }


@dataclass(frozen=True)
class Mutant:
    id: str
    path: str
    language: Language
    line: int
    col: int
    operator: str
    priority: int
    original_line: str
    mutated_line: str
    mutated_source: str
    description: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "path": self.path,
            "language": self.language.value,
            "line": self.line,
            "col": self.col,
            "operator": self.operator,
            "priority": self.priority,
            "original_line": self.original_line,
            "mutated_line": self.mutated_line,
            "description": self.description,
        }


@dataclass(frozen=True)
class MutantResult:
    mutant: Mutant
    status: MutantStatus
    duration_sec: float
    test_cmd: str
    output_excerpt: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "mutant": self.mutant.to_dict(),
            "status": self.status.value,
            "duration_sec": round(self.duration_sec, 3),
            "test_cmd": self.test_cmd,
            "output_excerpt": self.output_excerpt,
        }


@dataclass(frozen=True)
class CheckReport:
    repo_root: str
    diff_target: str
    test_cmd: str | None
    baseline_duration_sec: float | None
    files_changed: list[FileDiff] = field(default_factory=list)
    slop_findings: list[SlopFinding] = field(default_factory=list)
    results: list[MutantResult] = field(default_factory=list)
    total_candidates: int = 0
    capped_at: int = 30
    duration_sec: float = 0.0
    fallback_note: str | None = None

    @property
    def killed_count(self) -> int:
        return sum(
            1
            for r in self.results
            if r.status in (MutantStatus.KILLED, MutantStatus.KILLED_TIMEOUT)
        )

    @property
    def survived_count(self) -> int:
        return sum(1 for r in self.results if r.status == MutantStatus.SURVIVED)

    @property
    def incompilable_count(self) -> int:
        return sum(1 for r in self.results if r.status == MutantStatus.INCOMPILABLE)

    @property
    def evaluable_count(self) -> int:
        return self.killed_count + self.survived_count

    @property
    def truth_score(self) -> float:
        if self.evaluable_count == 0:
            return 100.0
        return round(100.0 * self.killed_count / self.evaluable_count, 1)

    @property
    def green_lies(self) -> list[MutantResult]:
        return [r for r in self.results if r.status == MutantStatus.SURVIVED]

    @property
    def high_slop_count(self) -> int:
        return sum(1 for f in self.slop_findings if f.severity == SlopSeverity.HIGH)

    def to_dict(self) -> dict[str, Any]:
        return {
            "repo_root": self.repo_root,
            "diff_target": self.diff_target,
            "fallback_note": self.fallback_note,
            "test_cmd": self.test_cmd,
            "baseline_duration_sec": (
                None
                if self.baseline_duration_sec is None
                else round(self.baseline_duration_sec, 3)
            ),
            "duration_sec": round(self.duration_sec, 3),
            "summary": {
                "truth_score": self.truth_score,
                "green_lies": self.survived_count,
                "killed": self.killed_count,
                "incompilable": self.incompilable_count,
                "evaluable": self.evaluable_count,
                "total_candidates": self.total_candidates,
                "capped_at": self.capped_at,
                "slop_high": self.high_slop_count,
                "slop_total": len(self.slop_findings),
            },
            "files_changed": [f.to_dict() for f in self.files_changed],
            "slop_findings": [f.to_dict() for f in self.slop_findings],
            "results": [r.to_dict() for r in self.results],
        }


@dataclass(frozen=True)
class CommitAuditRow:
    commit_sha: str
    subject: str
    author_date: str
    truth_score: float
    killed: int
    survived: int
    slop_high: int
    slop_medium: int
    status: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "commit_sha": self.commit_sha,
            "subject": self.subject,
            "author_date": self.author_date,
            "truth_score": self.truth_score,
            "killed": self.killed,
            "survived": self.survived,
            "slop_high": self.slop_high,
            "slop_medium": self.slop_medium,
            "status": self.status,
        }


@dataclass(frozen=True)
class HistoryReport:
    repo_root: str
    ref: str
    rows: list[CommitAuditRow] = field(default_factory=list)
    duration_sec: float = 0.0

    @property
    def total_killed(self) -> int:
        return sum(r.killed for r in self.rows if r.status == "AUDITED")

    @property
    def total_survived(self) -> int:
        return sum(r.survived for r in self.rows if r.status == "AUDITED")

    @property
    def overall_truth_score(self) -> float:
        denom = self.total_killed + self.total_survived
        if denom == 0:
            return 100.0
        return round(100.0 * self.total_killed / denom, 1)

    def to_dict(self) -> dict[str, Any]:
        return {
            "repo_root": self.repo_root,
            "ref": self.ref,
            "duration_sec": round(self.duration_sec, 3),
            "summary": {
                "commits_total": len(self.rows),
                "commits_audited": sum(1 for r in self.rows if r.status == "AUDITED"),
                "total_killed": self.total_killed,
                "total_green_lies": self.total_survived,
                "overall_truth_score": self.overall_truth_score,
            },
            "commits": [r.to_dict() for r in self.rows],
        }

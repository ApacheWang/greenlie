"""Core orchestration engine for `greenlie check` and `greenlie audit-history`."""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

from greenlie.diff import collect_diff
from greenlie.models import (
    CheckReport,
    CommitAuditRow,
    HistoryReport,
    Language,
    SlopSeverity,
)
from greenlie.mutators import generate_mutants
from greenlie.runner import detect_test_command, evaluate_mutants, run_baseline
from greenlie.sandbox import create_shadow_sandbox
from greenlie.slop import audit_test_slop


class BaselineFailureError(RuntimeError):
    """Raised when the clean baseline test suite fails before any mutations."""

    def __init__(self, test_cmd: str, output: str) -> None:
        self.test_cmd = test_cmd
        self.output = output
        super().__init__(f"Baseline test suite failed for `{test_cmd}`:\n{output}")


def _resolve_commit_sha(
    repo_root: Path, diff_target: str, explicit_commit: str | None
) -> str | None:
    if explicit_commit:
        return explicit_commit
    if diff_target.startswith("HEAD:"):
        return diff_target.split(":", 1)[1]
    return None


def run_check(
    repo_root: Path,
    *,
    staged: bool = False,
    base: str | None = None,
    commit: str | None = None,
    files: list[str] | None = None,
    cmd: str | None = None,
    static_only: bool = False,
    max_mutants: int = 30,
    jobs: int = 4,
    timeout: float | None = None,
) -> CheckReport:
    """Run static Test-Slop audit + diff-scoped shadow-sandbox mutation verification."""
    t0 = time.perf_counter()
    repo_root = repo_root.resolve()
    diff_target, diffs, fallback_note = collect_diff(
        repo_root, staged=staged, base=base, commit=commit, files=files
    )

    commit_sha = _resolve_commit_sha(repo_root, diff_target, commit)

    # When auditing a historical commit (not current working tree), read files from archive sandbox
    if commit_sha is not None and not staged and not files:
        with create_shadow_sandbox(repo_root, commit_sha=commit_sha) as inspect_sb:
            slop_findings = audit_test_slop(inspect_sb.root, diffs)
            mutants, total_candidates = generate_mutants(
                inspect_sb.root, diffs, max_mutants=max_mutants
            )
            test_cmd = cmd or detect_test_command(inspect_sb.root, diffs)
    else:
        slop_findings = audit_test_slop(repo_root, diffs)
        mutants, total_candidates = generate_mutants(repo_root, diffs, max_mutants=max_mutants)
        test_cmd = cmd or detect_test_command(repo_root, diffs)

    if static_only or not mutants:
        return CheckReport(
            repo_root=str(repo_root),
            diff_target=diff_target,
            test_cmd=test_cmd,
            baseline_duration_sec=None,
            files_changed=diffs,
            slop_findings=slop_findings,
            results=[],
            total_candidates=total_candidates,
            capped_at=max_mutants,
            duration_sec=time.perf_counter() - t0,
            fallback_note=fallback_note,
        )

    if not test_cmd:
        raise RuntimeError(
            'Could not auto-detect a test command. Pass `--cmd "<test command>"` explicitly.'
        )

    # Run clean baseline inside an isolated shadow sandbox
    with create_shadow_sandbox(repo_root, commit_sha=commit_sha) as base_sb:
        ok, base_dur, base_out = run_baseline(base_sb.root, test_cmd, base_sb.env_overrides)
        if not ok:
            raise BaselineFailureError(test_cmd, base_out)

    per_mutant_timeout = (
        timeout if timeout is not None else max(5.0, min(120.0, 4.0 * base_dur + 2.0))
    )

    results = evaluate_mutants(
        repo_root,
        mutants,
        test_cmd,
        jobs=jobs,
        timeout=per_mutant_timeout,
        commit_sha=commit_sha,
    )

    return CheckReport(
        repo_root=str(repo_root),
        diff_target=diff_target,
        test_cmd=test_cmd,
        baseline_duration_sec=base_dur,
        files_changed=diffs,
        slop_findings=slop_findings,
        results=results,
        total_candidates=total_candidates,
        capped_at=max_mutants,
        duration_sec=time.perf_counter() - t0,
        fallback_note=fallback_note,
    )


def run_audit_history(
    repo_root: Path,
    *,
    last: int = 10,
    ref: str = "HEAD",
    max_mutants: int = 15,
    cmd: str | None = None,
    jobs: int = 4,
) -> HistoryReport:
    """Audit the last N source-modifying commits read-only via git archive."""
    t0 = time.perf_counter()
    repo_root = repo_root.resolve()

    log_res = subprocess.run(
        ["git", "log", ref, f"-n{max(last * 4, 40)}", "--no-merges", "--format=%H\t%cs\t%s"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if log_res.returncode != 0:
        raise RuntimeError(f"git log failed: {log_res.stderr.strip()}")

    rows: list[CommitAuditRow] = []
    for line in log_res.stdout.splitlines():
        if len(rows) >= last:
            break
        parts = line.split("\t", 2)
        if len(parts) < 3:
            continue
        sha, author_date, subject = parts
        _, diffs, _ = collect_diff(repo_root, commit=sha)
        has_prod = any(
            (not d.is_test) and d.language != Language.OTHER and d.added_lines for d in diffs
        )
        if not has_prod:
            continue

        try:
            rep = run_check(
                repo_root,
                commit=sha,
                cmd=cmd,
                max_mutants=max_mutants,
                jobs=jobs,
            )
            slop_high = sum(1 for f in rep.slop_findings if f.severity == SlopSeverity.HIGH)
            slop_med = sum(1 for f in rep.slop_findings if f.severity == SlopSeverity.MEDIUM)
            status = "AUDITED" if rep.evaluable_count > 0 else "NO_MUTANTS"
            rows.append(
                CommitAuditRow(
                    commit_sha=sha[:8],
                    subject=subject[:80],
                    author_date=author_date,
                    truth_score=rep.truth_score,
                    killed=rep.killed_count,
                    survived=rep.survived_count,
                    slop_high=slop_high,
                    slop_medium=slop_med,
                    status=status,
                )
            )
        except BaselineFailureError:
            rows.append(
                CommitAuditRow(
                    commit_sha=sha[:8],
                    subject=subject[:80],
                    author_date=author_date,
                    truth_score=100.0,
                    killed=0,
                    survived=0,
                    slop_high=0,
                    slop_medium=0,
                    status="BASELINE_FAILED",
                )
            )

    return HistoryReport(
        repo_root=str(repo_root),
        ref=ref,
        rows=rows,
        duration_sec=time.perf_counter() - t0,
    )

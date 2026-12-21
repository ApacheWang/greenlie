from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from greenlie.engine import BaselineFailureError, run_audit_history, run_check


def _git(repo: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return res.stdout


def _make_git_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "app"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "dev@example.com")
    _git(repo, "config", "user.name", "Dev")
    _git(repo, "config", "core.autocrlf", "false")
    (repo / "pyproject.toml").write_text("[project]\nname='demo'\n", encoding="utf-8")
    return repo


def test_engine_catches_green_lies_then_passes_at_100_after_fix(tmp_path: Path) -> None:
    repo = _make_git_repo(tmp_path)
    (repo / "pricing.py").write_text(
        """def shipping_fee(weight: int) -> int:
    if weight <= 10:
        return 0
    return weight * 2
""",
        encoding="utf-8",
    )
    # Weak AI test: misses exact boundary weight=10!
    (repo / "test_pricing.py").write_text(
        """from pricing import shipping_fee

def test_shipping():
    assert shipping_fee(5) == 0
    assert shipping_fee(20) == 40
""",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "feat: add shipping_fee with weak test")

    cmd = f'"{sys.executable}" -m pytest -x -q'
    report1 = run_check(repo, cmd=cmd, jobs=2, max_mutants=20)
    assert report1.fallback_note is not None
    assert report1.survived_count >= 1
    assert report1.truth_score < 100.0
    assert any("<=" in r.mutant.original_line for r in report1.green_lies)

    # Now fix the test to assert the exact boundary weight=10!
    (repo / "test_pricing.py").write_text(
        """from pricing import shipping_fee

def test_shipping():
    assert shipping_fee(5) == 0
    assert shipping_fee(10) == 0
    assert shipping_fee(11) == 22
    assert shipping_fee(20) == 40
""",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "test: cover exact weight=10 boundary")

    # Audit the feature commit + test fix via --commit or --files
    report2 = run_check(repo, files=["pricing.py"], cmd=cmd, jobs=2, max_mutants=20)
    assert report2.survived_count == 0
    assert report2.truth_score == 100.0


def test_engine_raises_on_baseline_failure(tmp_path: Path) -> None:
    repo = _make_git_repo(tmp_path)
    (repo / "a.py").write_text("def f(x):\n    return x + 1\n", encoding="utf-8")
    (repo / "test_a.py").write_text("def test_fail():\n    assert 1 == 2\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "broken")

    with pytest.raises(BaselineFailureError):
        run_check(repo, cmd=f'"{sys.executable}" -m pytest -x -q')


def test_audit_history_scans_commits_without_mutating_dirty_worktree(tmp_path: Path) -> None:
    repo = _make_git_repo(tmp_path)
    (repo / "calc.py").write_text(
        "def f(x):\n    if x <= 5:\n        return 0\n    return x\n", encoding="utf-8"
    )
    (repo / "test_calc.py").write_text(
        "from calc import f\n\ndef test_f():\n    assert f(2) == 0\n    assert f(10) == 10\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "feat: commit 1 weak")

    (repo / "test_calc.py").write_text(
        "from calc import f\n\ndef test_f():\n    assert f(2) == 0\n    assert f(5) == 0\n    assert f(6) == 7\n",
        encoding="utf-8",
    )
    (repo / "calc.py").write_text(
        "def f(x):\n    if x <= 5:\n        return 0\n    return x + 1\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "feat: commit 2 stronger")

    # Add an uncommitted dirty edit that MUST survive audit_history untouched!
    (repo / "dirty_note.txt").write_text("KEEP_ME", encoding="utf-8")

    hist = run_audit_history(
        repo, last=2, cmd=f'"{sys.executable}" -m pytest -x -q', max_mutants=10, jobs=2
    )
    assert len(hist.rows) == 2
    assert all(r.status == "AUDITED" for r in hist.rows)
    assert (repo / "dirty_note.txt").read_text(encoding="utf-8") == "KEEP_ME"

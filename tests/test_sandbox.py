from __future__ import annotations

import subprocess
from pathlib import Path

from greenlie.sandbox import create_shadow_sandbox, safe_remove_tree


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


def test_shadow_sandbox_isolates_mutations_and_protects_linked_deps(tmp_path: Path) -> None:
    repo = tmp_path / "src_repo"
    repo.mkdir()
    (repo / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    nm = repo / "node_modules" / "pkg"
    nm.mkdir(parents=True)
    sentinel = nm / "sentinel.txt"
    sentinel.write_text("DO_NOT_DELETE", encoding="utf-8")

    with create_shadow_sandbox(repo) as sb:
        assert sb.root != repo
        assert (sb.root / "calc.py").exists()
        # Mutate inside shadow workspace
        (sb.root / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
        # Real repo remains untouched
        assert "a + b" in (repo / "calc.py").read_text(encoding="utf-8")
        # Linked node_modules should be accessible either via link or NODE_PATH
        assert (
            sb.root / "node_modules" / "pkg" / "sentinel.txt"
        ).exists() or "NODE_PATH" in sb.env_overrides
        sb_root_path = sb.root

    # Sandbox deleted, AND real node_modules sentinel MUST still be intact!
    assert not sb_root_path.exists()
    assert sentinel.exists()
    assert sentinel.read_text(encoding="utf-8") == "DO_NOT_DELETE"


def test_shadow_sandbox_commit_archive_does_not_touch_dirty_worktree(tmp_path: Path) -> None:
    repo = tmp_path / "git_repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "dev@example.com")
    _git(repo, "config", "user.name", "Dev")
    _git(repo, "config", "core.autocrlf", "false")
    (repo / "app.py").write_text("VAL = 1\n", encoding="utf-8")
    _git(repo, "add", "app.py")
    _git(repo, "commit", "-m", "v1")
    sha1 = _git(repo, "rev-parse", "HEAD").strip()

    (repo / "app.py").write_text("VAL = 2\n", encoding="utf-8")
    _git(repo, "add", "app.py")
    _git(repo, "commit", "-m", "v2")

    # Dirty uncommitted edit on HEAD
    (repo / "app.py").write_text("VAL = 999\n", encoding="utf-8")

    with create_shadow_sandbox(repo, commit_sha=sha1) as sb:
        assert (sb.root / "app.py").read_text(encoding="utf-8").strip() == "VAL = 1"

    # Dirty working tree in original repo MUST remain untouched!
    assert (repo / "app.py").read_text(encoding="utf-8").strip() == "VAL = 999"


def test_safe_remove_tree_handles_nonexistent_path(tmp_path: Path) -> None:
    safe_remove_tree(tmp_path / "does_not_exist")

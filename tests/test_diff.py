from __future__ import annotations

import subprocess
from pathlib import Path

from greenlie.diff import (
    collect_diff,
    detect_language,
    find_rust_test_lines,
    is_ignored_path,
    is_test_file,
    parse_unified_diff,
)
from greenlie.models import Language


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


def _init_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "dev@example.com")
    _git(repo, "config", "user.name", "Dev")
    _git(repo, "config", "core.autocrlf", "false")
    return repo


def test_language_and_test_file_classification() -> None:
    assert detect_language("src/app.py") == Language.PYTHON
    assert detect_language("web/util.tsx") == Language.TYPESCRIPT
    assert detect_language("web/index.mjs") == Language.JAVASCRIPT
    assert detect_language("pkg/server.go") == Language.GO
    assert detect_language("crates/core/src/lib.rs") == Language.RUST
    assert detect_language("README.md") == Language.OTHER

    assert is_test_file("tests/test_calc.py")
    assert is_test_file("pkg/calc_test.go")
    assert is_test_file("src/__tests__/math.spec.ts")
    assert is_test_file("src/utils.test.tsx")
    assert not is_test_file("src/contest.py")
    assert not is_test_file("src/testing_utils.py")

    assert is_ignored_path("package-lock.json")
    assert is_ignored_path("dist/bundle.min.js")
    assert is_ignored_path("api/service.pb.go")
    assert not is_ignored_path("src/service.go")


def test_parse_unified_diff_hunks_and_deletions() -> None:
    raw = """diff --git a/src/calc.py b/src/calc.py
index 1111111..2222222 100644
--- a/src/calc.py
+++ b/src/calc.py
@@ -4,0 +5,2 @@ def add(a, b):
+    if a < 0:
+        return 0
@@ -12 +14 @@ def sub(a, b):
-    return a + b
+    return a - b
@@ -20,2 +21,0 @@ def dead():
-    x = 1
-    return x
diff --git a/package-lock.json b/package-lock.json
--- a/package-lock.json
+++ b/package-lock.json
@@ -1 +1 @@
-{"a": 1}
+{"a": 2}
"""
    diffs = parse_unified_diff(raw)
    assert len(diffs) == 1
    fd = diffs[0]
    assert fd.path == "src/calc.py"
    assert fd.language == Language.PYTHON
    assert fd.added_lines == frozenset({5, 6, 14})
    assert fd.added_count == 3
    assert fd.deleted_count == 3


def test_find_rust_test_lines_detects_cfg_test_module() -> None:
    src = """pub fn clamp(x: i32, hi: i32) -> i32 {
    if x > hi { hi } else { x }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn works() {
        // stray brace in comment } should not close mod tests
        let escaped = "escaped quote \\\" and brace }";
        let trailing_slash = 10 /
            2;
        assert_eq!(clamp(5, 3), 3);
    }
}

pub fn after() -> i32 { 1 }
"""
    test_lines = find_rust_test_lines(src)
    assert 2 not in test_lines
    assert 19 not in test_lines
    assert 5 in test_lines
    assert 15 in test_lines
    assert 17 in test_lines


def test_collect_diff_dirty_staged_commit_and_clean_head_fallback(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    (repo / "calc.py").write_text("def inc(x):\n    return x + 1\n", encoding="utf-8")
    _git(repo, "add", "calc.py")
    _git(repo, "commit", "-m", "feat: add inc")

    # 1) Clean working tree -> auto-fallback to HEAD commit!
    target, diffs, note = collect_diff(repo)
    assert target.startswith("HEAD:")
    assert note is not None and "clean" in note.lower()
    assert len(diffs) == 1
    assert diffs[0].path == "calc.py"
    assert diffs[0].added_lines == frozenset({1, 2})

    # 2) Dirty working tree + untracked file
    (repo / "calc.py").write_text(
        "def inc(x):\n    if x < 0:\n        return 0\n    return x + 1\n", encoding="utf-8"
    )
    (repo / "new_mod.py").write_text("def double(n):\n    return n * 2\n", encoding="utf-8")
    target2, diffs2, note2 = collect_diff(repo)
    assert target2 == "working-tree"
    assert note2 is None
    by_path = {d.path: d for d in diffs2}
    assert "calc.py" in by_path and {2, 3}.issubset(by_path["calc.py"].added_lines)
    assert "new_mod.py" in by_path and by_path["new_mod.py"].added_lines == frozenset({1, 2})

    # 3) --staged only sees staged file
    _git(repo, "add", "calc.py")
    target3, diffs3, _ = collect_diff(repo, staged=True)
    assert target3 == "staged"
    assert [d.path for d in diffs3] == ["calc.py"]


def test_collect_diff_explicit_files_works_outside_git(tmp_path: Path) -> None:
    plain = tmp_path / "no_git"
    plain.mkdir()
    (plain / "app.py").write_text("x = 1\ny = x + 2\n", encoding="utf-8")
    target, diffs, note = collect_diff(plain, files=["app.py"])
    assert target == "files"
    assert note is None
    assert len(diffs) == 1
    assert diffs[0].added_lines == frozenset({1, 2})

"""Git diff parsing, file classification, and clean-tree HEAD auto-fallback."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from greenlie.models import FileDiff, Language

_EXT_MAP: dict[str, Language] = {
    ".py": Language.PYTHON,
    ".js": Language.JAVASCRIPT,
    ".mjs": Language.JAVASCRIPT,
    ".cjs": Language.JAVASCRIPT,
    ".jsx": Language.JAVASCRIPT,
    ".ts": Language.TYPESCRIPT,
    ".tsx": Language.TYPESCRIPT,
    ".mts": Language.TYPESCRIPT,
    ".cts": Language.TYPESCRIPT,
    ".go": Language.GO,
    ".rs": Language.RUST,
}

_IGNORED_FILENAMES = frozenset(
    {
        "package-lock.json",
        "pnpm-lock.yaml",
        "yarn.lock",
        "cargo.lock",
        "poetry.lock",
        "uv.lock",
        "go.sum",
    }
)

_IGNORED_DIRS = frozenset(
    {
        "node_modules",
        "dist",
        "build",
        "target",
        ".venv",
        "venv",
        "__pycache__",
        ".git",
        "vendor",
    }
)

_HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
_CFG_TEST_RE = re.compile(r"^\s*#\s*\[\s*cfg\s*\(\s*test\s*\)\s*\]")


def detect_language(path: str) -> Language:
    suffix = Path(path).suffix.lower()
    return _EXT_MAP.get(suffix, Language.OTHER)


def is_ignored_path(path: str) -> bool:
    norm = path.replace("\\", "/")
    parts = [p.lower() for p in norm.split("/") if p]
    if not parts:
        return True
    name = parts[-1]
    if name in _IGNORED_FILENAMES:
        return True
    if any(part in _IGNORED_DIRS for part in parts[:-1]):
        return True
    if name.endswith((".min.js", ".min.css", ".pb.go", "_pb2.py", ".generated.ts")):
        return True
    return False


def is_test_file(path: str) -> bool:
    norm = path.replace("\\", "/")
    parts = [p.lower() for p in norm.split("/") if p]
    if not parts:
        return False
    name = parts[-1]
    dir_parts = set(parts[:-1])
    if dir_parts & {"tests", "test", "__tests__", "spec", "specs"}:
        return True
    if name.startswith("test_") and name.endswith(".py"):
        return True
    if name.endswith(
        (
            "_test.py",
            "_test.go",
            ".test.ts",
            ".test.tsx",
            ".test.js",
            ".test.jsx",
            ".spec.ts",
            ".spec.tsx",
            ".spec.js",
            ".spec.jsx",
            "_test.rs",
        )
    ):
        return True
    return False


def find_rust_test_lines(source: str) -> frozenset[int]:
    """Return 1-based line numbers inside Rust #[cfg(test)] items/modules."""
    lines = source.splitlines()
    test_lines: set[int] = set()
    in_cfg_test = False
    brace_depth = 0
    saw_brace = False
    for idx, line in enumerate(lines, start=1):
        if not in_cfg_test:
            if _CFG_TEST_RE.match(line):
                in_cfg_test = True
                brace_depth = 0
                saw_brace = False
                test_lines.add(idx)
            continue

        test_lines.add(idx)
        # Count braces outside string literals and // comments
        in_str = False
        escaped = False
        i = 0
        while i < len(line):
            ch = line[i]
            if not in_str and ch == "/" and i + 1 < len(line) and line[i + 1] == "/":
                break
            if ch == '"' and not escaped:
                in_str = not in_str
            elif ch == "\\" and in_str:
                escaped = not escaped
                i += 1
                continue
            else:
                escaped = False
            if not in_str:
                if ch == "{":
                    brace_depth += 1
                    saw_brace = True
                elif ch == "}":
                    brace_depth -= 1
            i += 1
        if saw_brace and brace_depth <= 0:
            in_cfg_test = False
            saw_brace = False
            brace_depth = 0
    return frozenset(test_lines)


def _unquote_git_path(raw: str) -> str:
    s = raw.strip()
    if s.startswith('"') and s.endswith('"'):
        s = s[1:-1].encode("utf-8").decode("unicode_escape")
    if s.startswith("b/"):
        s = s[2:]
    return s


def parse_unified_diff(diff_text: str) -> list[FileDiff]:
    """Parse git unified diff (-U0) into FileDiff objects."""
    added_by_path: dict[str, set[int]] = {}
    del_count_by_path: dict[str, int] = {}
    add_count_by_path: dict[str, int] = {}
    order: list[str] = []

    current_path: str | None = None
    next_new_line = 0

    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            current_path = None
            next_new_line = 0
            continue
        if line.startswith("+++ "):
            target = line[4:].strip()
            if target == "/dev/null":
                current_path = None
                continue
            path = _unquote_git_path(target)
            if is_ignored_path(path):
                current_path = None
                continue
            current_path = path
            if path not in added_by_path:
                added_by_path[path] = set()
                del_count_by_path[path] = 0
                add_count_by_path[path] = 0
                order.append(path)
            continue
        if current_path is None:
            continue
        m = _HUNK_RE.match(line)
        if m:
            start = int(m.group(1))
            count = int(m.group(2)) if m.group(2) is not None else 1
            next_new_line = start
            if count == 0:
                # pure deletion hunk
                next_new_line = start
            continue
        if line.startswith("+") and not line.startswith("+++"):
            added_by_path[current_path].add(next_new_line)
            add_count_by_path[current_path] += 1
            next_new_line += 1
        elif line.startswith("-") and not line.startswith("---"):
            del_count_by_path[current_path] += 1
        elif line.startswith(" "):
            next_new_line += 1

    out: list[FileDiff] = []
    for path in order:
        out.append(
            FileDiff(
                path=path,
                language=detect_language(path),
                is_test=is_test_file(path),
                added_lines=frozenset(added_by_path[path]),
                deleted_count=del_count_by_path[path],
                added_count=add_count_by_path[path],
            )
        )
    return out


def _run_git(repo_root: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=repo_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def _file_all_lines_diff(repo_root: Path, rel_path: str) -> FileDiff | None:
    norm = rel_path.replace("\\", "/")
    if is_ignored_path(norm):
        return None
    full = repo_root / norm
    if not full.is_file():
        return None
    try:
        text = full.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    line_count = len(text.splitlines())
    lines = frozenset(range(1, line_count + 1))
    return FileDiff(
        path=norm,
        language=detect_language(norm),
        is_test=is_test_file(norm),
        added_lines=lines,
        deleted_count=0,
        added_count=line_count,
    )


def _diff_for_commit(repo_root: Path, sha: str) -> list[FileDiff]:
    res = _run_git(
        repo_root,
        ["show", "--format=", "-U0", "--no-color", "--no-ext-diff", "--root", sha],
    )
    if res.returncode != 0:
        raise RuntimeError(f"git show failed for {sha}: {res.stderr.strip()}")
    return parse_unified_diff(res.stdout)


def _find_latest_source_commit(
    repo_root: Path, max_walk: int = 10
) -> tuple[str, str, list[FileDiff]] | None:
    log_res = _run_git(repo_root, ["log", f"-n{max_walk}", "--format=%H\t%s"])
    if log_res.returncode != 0 or not log_res.stdout.strip():
        return None
    first_any: tuple[str, str, list[FileDiff]] | None = None
    for row in log_res.stdout.splitlines():
        if "\t" not in row:
            continue
        sha, subject = row.split("\t", 1)
        diffs = _diff_for_commit(repo_root, sha)
        if first_any is None and diffs:
            first_any = (sha, subject, diffs)
        has_supported_prod = any(
            (not d.is_test) and d.language != Language.OTHER and d.added_lines for d in diffs
        )
        if has_supported_prod:
            return (sha, subject, diffs)
    return first_any


def collect_diff(
    repo_root: Path,
    *,
    staged: bool = False,
    base: str | None = None,
    commit: str | None = None,
    files: list[str] | None = None,
) -> tuple[str, list[FileDiff], str | None]:
    """Collect target FileDiffs and return (diff_target_label, diffs, fallback_note)."""
    if files:
        out: list[FileDiff] = []
        for f in files:
            fd = _file_all_lines_diff(repo_root, f)
            if fd is not None:
                out.append(fd)
        return ("files", out, None)

    check_git = _run_git(repo_root, ["rev-parse", "--is-inside-work-tree"])
    if check_git.returncode != 0:
        raise RuntimeError(
            f"{repo_root} is not a git repository (pass --files <path> to audit files directly)."
        )

    if commit:
        return (f"commit:{commit[:7]}", _diff_for_commit(repo_root, commit), None)

    if base:
        res = _run_git(repo_root, ["diff", "-U0", "--no-color", "--no-ext-diff", f"{base}...HEAD"])
        if res.returncode != 0:
            raise RuntimeError(f"git diff {base}...HEAD failed: {res.stderr.strip()}")
        return (f"base:{base}", parse_unified_diff(res.stdout), None)

    if staged:
        res = _run_git(repo_root, ["diff", "--cached", "-U0", "--no-color", "--no-ext-diff"])
        if res.returncode != 0:
            raise RuntimeError(f"git diff --cached failed: {res.stderr.strip()}")
        return ("staged", parse_unified_diff(res.stdout), None)

    # Default: working tree (tracked diff vs HEAD + untracked files)
    head_exists = _run_git(repo_root, ["rev-parse", "--verify", "HEAD"]).returncode == 0
    diffs: list[FileDiff] = []
    if head_exists:
        res = _run_git(repo_root, ["diff", "HEAD", "-U0", "--no-color", "--no-ext-diff"])
        if res.returncode == 0:
            diffs.extend(parse_unified_diff(res.stdout))

    existing_paths = {d.path for d in diffs}
    untracked = _run_git(repo_root, ["ls-files", "--others", "--exclude-standard"])
    if untracked.returncode == 0:
        for rel in untracked.stdout.splitlines():
            rel = rel.strip()
            if not rel or rel in existing_paths:
                continue
            fd = _file_all_lines_diff(repo_root, rel)
            if fd is not None:
                diffs.append(fd)

    if diffs:
        return ("working-tree", diffs, None)

    # Clean working tree -> auto-fallback to latest source-touching commit
    latest = _find_latest_source_commit(repo_root)
    if latest is not None:
        sha, subject, commit_diffs = latest
        short = sha[:7]
        note = f"Working tree clean — auto-auditing latest commit {short} ({subject})"
        return (f"HEAD:{short}", commit_diffs, note)

    return ("working-tree", [], None)

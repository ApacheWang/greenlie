"""Test runner auto-detection, parallel sandbox execution, and result classification."""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from greenlie.models import FileDiff, Language, Mutant, MutantResult, MutantStatus
from greenlie.sandbox import create_shadow_sandbox

_COMPILE_ERROR_PATTERNS: dict[Language, tuple[re.Pattern[str], ...]] = {
    Language.PYTHON: (
        re.compile(r"^(?:E\s+)?(?:SyntaxError|IndentationError|TabError):", re.MULTILINE),
    ),
    Language.TYPESCRIPT: (
        re.compile(r"\berror TS\d{4}:"),
        re.compile(r"\bSyntaxError\b"),
        re.compile(r"Transform failed with \d+ error"),
    ),
    Language.JAVASCRIPT: (
        re.compile(r"\bSyntaxError\b"),
        re.compile(r"Transform failed with \d+ error"),
    ),
    Language.GO: (
        re.compile(r"\[build failed\]"),
        re.compile(r"\[setup failed\]"),
        re.compile(r"^\./.*\.go:\d+:\d+:", re.MULTILINE),
    ),
    Language.RUST: (
        re.compile(r"\berror\[E\d{4}\]:"),
        re.compile(r"could not compile `"),
        re.compile(r"aborting due to \d+ previous error"),
    ),
}


def detect_test_command(repo_root: Path, diffs: list[FileDiff]) -> str | None:
    """Auto-detect the fastest appropriate test command for the repository."""
    changed_langs = {d.language for d in diffs if d.language != Language.OTHER}
    py_tests = [
        d.path
        for d in diffs
        if d.is_test and d.language == Language.PYTHON and (repo_root / d.path).is_file()
    ]

    # Python priority when Python files changed or Python project markers exist
    has_py_marker = any(
        (repo_root / marker).exists()
        for marker in ("pyproject.toml", "pytest.ini", "setup.cfg", "setup.py")
    )
    if Language.PYTHON in changed_langs or (not changed_langs and has_py_marker):
        exe = f'"{sys.executable}"'
        if py_tests and len(py_tests) <= 8:
            quoted = " ".join(f'"{p}"' for p in py_tests)
            return f"{exe} -m pytest -x -q {quoted}"
        return f"{exe} -m pytest -x -q"

    # JS / TS via package.json
    pkg_json = repo_root / "package.json"
    if pkg_json.is_file() and (
        bool(changed_langs & {Language.JAVASCRIPT, Language.TYPESCRIPT}) or not changed_langs
    ):
        try:
            data = json.loads(pkg_json.read_text(encoding="utf-8", errors="replace"))
        except (OSError, json.JSONDecodeError):
            data = {}
        dev_deps = data.get("devDependencies", {}) or {}
        deps = data.get("dependencies", {}) or {}
        scripts = data.get("scripts", {}) or {}
        test_script = str(scripts.get("test", "")).strip()
        if "vitest" in dev_deps or "vitest" in deps or "vitest" in test_script:
            return "npx vitest run --bail 1"
        if "jest" in dev_deps or "jest" in deps or "jest" in test_script:
            return "npx jest --bail"
        if "node --test" in test_script:
            return "node --test"
        if test_script and "no test specified" not in test_script.lower():
            return "npm test"

    # Go
    if (repo_root / "go.mod").is_file() and (Language.GO in changed_langs or not changed_langs):
        return "go test -failfast ./..."

    # Rust
    if (repo_root / "Cargo.toml").is_file() and (
        Language.RUST in changed_langs or not changed_langs
    ):
        return "cargo test"

    # Fallback: if any .py files exist in repo
    if any(repo_root.glob("test_*.py")) or (repo_root / "tests").is_dir():
        return f'"{sys.executable}" -m pytest -x -q'

    return None


def classify_failure(language: Language, returncode: int, output: str) -> MutantStatus:
    """Separate compile/syntax/type errors from genuine test failures."""
    if returncode == 0:
        return MutantStatus.SURVIVED
    patterns = _COMPILE_ERROR_PATTERNS.get(language, ())
    for pat in patterns:
        if pat.search(output):
            return MutantStatus.INCOMPILABLE
    return MutantStatus.KILLED


def _build_sandbox_env(sandbox_root: Path, env_overrides: dict[str, str]) -> dict[str, str]:
    env = os.environ.copy()
    env.update(env_overrides)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    # Prepend sandbox source dirs so editable-installed packages resolve inside the sandbox!
    py_paths: list[str] = []
    src_dir = sandbox_root / "src"
    if src_dir.is_dir():
        py_paths.append(str(src_dir))
    py_paths.append(str(sandbox_root))
    existing = env.get("PYTHONPATH", "")
    if existing:
        py_paths.append(existing)
    env["PYTHONPATH"] = os.pathsep.join(py_paths)
    return env


def _kill_process_tree(proc: subprocess.Popen[str]) -> None:
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            capture_output=True,
        )
    else:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except OSError:
            proc.kill()
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        proc.kill()


def _exec_command(
    cwd: Path,
    cmd: str,
    env: dict[str, str],
    timeout: float,
) -> tuple[int | None, float, str]:
    """Run test command with reliable cross-platform process-tree timeout cleanup."""
    t0 = time.perf_counter()
    popen_kwargs: dict[str, object] = {
        "cwd": cwd,
        "env": env,
        "shell": True,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.STDOUT,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        popen_kwargs["start_new_session"] = True

    proc = subprocess.Popen(cmd, **popen_kwargs)  # type: ignore[arg-type]
    try:
        stdout, _ = proc.communicate(timeout=timeout)
        dur = time.perf_counter() - t0
        return (proc.returncode, dur, stdout or "")
    except subprocess.TimeoutExpired:
        _kill_process_tree(proc)
        dur = time.perf_counter() - t0
        return (None, dur, f"Timed out after {timeout:.1f}s")


def _excerpt(output: str, max_chars: int = 400) -> str:
    lines = [ln.rstrip() for ln in output.splitlines() if ln.strip()]
    tail = "\n".join(lines[-8:])
    if len(tail) > max_chars:
        return tail[-max_chars:]
    return tail


def run_baseline(
    sandbox_root: Path,
    test_cmd: str,
    env_overrides: dict[str, str],
    timeout: float = 300.0,
) -> tuple[bool, float, str]:
    """Run baseline test suite once in clean shadow sandbox."""
    env = _build_sandbox_env(sandbox_root, env_overrides)
    rc, dur, out = _exec_command(sandbox_root, test_cmd, env, timeout=timeout)
    return (rc == 0, dur, _excerpt(out, max_chars=800))


def _worker_run_chunk(
    repo_root: Path,
    mutants: list[Mutant],
    test_cmd: str,
    timeout: float,
    commit_sha: str | None,
    link_target_dir: bool,
) -> list[MutantResult]:
    results: list[MutantResult] = []
    with create_shadow_sandbox(
        repo_root, commit_sha=commit_sha, link_target_dir=link_target_dir
    ) as sb:
        env = _build_sandbox_env(sb.root, sb.env_overrides)
        # Cache original file bytes per worker for instant exact restoration
        orig_cache: dict[str, bytes] = {}
        for m in mutants:
            target = sb.root / m.path
            if m.path not in orig_cache:
                orig_cache[m.path] = target.read_bytes()
            orig_bytes = orig_cache[m.path]
            try:
                target.write_bytes(m.mutated_source.encode("utf-8"))
                rc, dur, out = _exec_command(sb.root, test_cmd, env, timeout=timeout)
                if rc is None:
                    status = MutantStatus.KILLED_TIMEOUT
                else:
                    status = classify_failure(m.language, rc, out)
                results.append(
                    MutantResult(
                        mutant=m,
                        status=status,
                        duration_sec=dur,
                        test_cmd=test_cmd,
                        output_excerpt=_excerpt(out),
                    )
                )
            finally:
                target.write_bytes(orig_bytes)
    return results


def evaluate_mutants(
    repo_root: Path,
    mutants: list[Mutant],
    test_cmd: str,
    *,
    jobs: int = 4,
    timeout: float = 20.0,
    commit_sha: str | None = None,
) -> list[MutantResult]:
    """Evaluate mutants across isolated parallel shadow sandboxes."""
    if not mutants:
        return []

    has_rust = any(m.language == Language.RUST for m in mutants)
    effective_jobs = 1 if has_rust else max(1, min(jobs, len(mutants)))

    if effective_jobs == 1:
        return _worker_run_chunk(
            repo_root, mutants, test_cmd, timeout, commit_sha, link_target_dir=True
        )

    # Round-robin shard mutants across workers
    shards: list[list[Mutant]] = [[] for _ in range(effective_jobs)]
    for idx, m in enumerate(mutants):
        shards[idx % effective_jobs].append(m)

    order_map = {m.id: i for i, m in enumerate(mutants)}
    all_results: list[MutantResult] = []
    with ThreadPoolExecutor(max_workers=effective_jobs) as pool:
        futures = [
            pool.submit(
                _worker_run_chunk,
                repo_root,
                shard,
                test_cmd,
                timeout,
                commit_sha,
                True,
            )
            for shard in shards
            if shard
        ]
        for fut in futures:
            all_results.extend(fut.result())

    all_results.sort(key=lambda r: order_map[r.mutant.id])
    return all_results

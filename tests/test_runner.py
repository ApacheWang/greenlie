from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

from greenlie.models import FileDiff, Language, Mutant, MutantStatus
from greenlie.runner import classify_failure, detect_test_command, evaluate_mutants, run_baseline


def test_detect_test_command_across_ecosystems(tmp_path: Path) -> None:
    py_repo = tmp_path / "py"
    py_repo.mkdir()
    (py_repo / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    (py_repo / "tests").mkdir()
    (py_repo / "tests" / "test_a.py").write_text("def test_ok(): assert True\n", encoding="utf-8")
    cmd_py = detect_test_command(
        py_repo,
        [FileDiff("tests/test_a.py", Language.PYTHON, True, frozenset({1}), 0, 1)],
    )
    assert cmd_py is not None and "pytest" in cmd_py and "tests/test_a.py" in cmd_py

    go_repo = tmp_path / "go"
    go_repo.mkdir()
    (go_repo / "go.mod").write_text("module example.com/x\n", encoding="utf-8")
    assert detect_test_command(go_repo, []) == "go test -failfast ./..."

    rs_repo = tmp_path / "rs"
    rs_repo.mkdir()
    (rs_repo / "Cargo.toml").write_text("[package]\nname='x'\n", encoding="utf-8")
    assert detect_test_command(rs_repo, []) == "cargo test"

    js_repo = tmp_path / "js"
    js_repo.mkdir()
    (js_repo / "package.json").write_text(
        '{"devDependencies":{"vitest":"^2.0.0"},"scripts":{"test":"vitest run"}}',
        encoding="utf-8",
    )
    cmd_js = detect_test_command(js_repo, [])
    assert cmd_js is not None and "vitest" in cmd_js


def test_classify_failure_distinguishes_compile_errors_from_real_kills() -> None:
    assert (
        classify_failure(Language.PYTHON, 1, "SyntaxError: invalid syntax")
        == MutantStatus.INCOMPILABLE
    )
    assert (
        classify_failure(
            Language.PYTHON,
            1,
            '    MutantResult("M4", INCOMPILABLE, "SyntaxError")\nE   AssertionError: assert 1 == 2',
        )
        == MutantStatus.KILLED
    )
    assert (
        classify_failure(Language.TYPESCRIPT, 1, "src/a.ts(4,2): error TS2322: Type")
        == MutantStatus.INCOMPILABLE
    )
    assert (
        classify_failure(Language.RUST, 101, "error[E0308]: mismatched types")
        == MutantStatus.INCOMPILABLE
    )
    assert (
        classify_failure(
            Language.GO, 2, "# pkg\n./a.go:4:2: undefined: foo\nFAIL\tpkg [build failed]"
        )
        == MutantStatus.INCOMPILABLE
    )
    assert (
        classify_failure(Language.PYTHON, 1, "AssertionError: assert 10 == 20")
        == MutantStatus.KILLED
    )
    assert (
        classify_failure(Language.RUST, 101, "test tests::works ... FAILED") == MutantStatus.KILLED
    )


def test_evaluate_mutants_parallel_killed_survived_and_timeout(tmp_path: Path) -> None:
    repo = tmp_path / "proj"
    repo.mkdir()
    (repo / "calc.py").write_text(
        """def discount(amount: int) -> int:
    if amount <= 100:
        return 0
    return amount - 10
""",
        encoding="utf-8",
    )
    (repo / "test_calc.py").write_text(
        """from calc import discount

def test_basic():
    assert discount(200) == 190
    assert discount(50) == 0
""",
        encoding="utf-8",
    )
    cmd = f'"{sys.executable}" -m pytest -x -q test_calc.py'
    ok, dur, out = run_baseline(repo, cmd, {})
    assert ok, out
    assert dur >= 0.0

    # M1: boundary <= to < (amount=100 is NOT tested -> SURVIVED Green Lie!)
    m_survived = Mutant(
        id="M1",
        path="calc.py",
        language=Language.PYTHON,
        line=2,
        col=14,
        operator="boundary_flip",
        priority=10,
        original_line="if amount <= 100:",
        mutated_line="if amount < 100:",
        mutated_source="def discount(amount: int) -> int:\n    if amount < 100:\n        return 0\n    return amount - 10\n",
        description="<= to <",
    )
    # M2: amount - 10 -> amount + 10 (tested by discount(200) == 190 -> KILLED!)
    m_killed = Mutant(
        id="M2",
        path="calc.py",
        language=Language.PYTHON,
        line=4,
        col=18,
        operator="arith_flip",
        priority=8,
        original_line="return amount - 10",
        mutated_line="return amount + 10",
        mutated_source="def discount(amount: int) -> int:\n    if amount <= 100:\n        return 0\n    return amount + 10\n",
        description="- to +",
    )
    # M3: infinite loop -> KILLED_TIMEOUT
    m_timeout = Mutant(
        id="M3",
        path="calc.py",
        language=Language.PYTHON,
        line=2,
        col=4,
        operator="hang",
        priority=5,
        original_line="if amount <= 100:",
        mutated_line="while True: pass",
        mutated_source="def discount(amount: int) -> int:\n    while True:\n        pass\n",
        description="hang",
    )

    results = evaluate_mutants(repo, [m_survived, m_killed, m_timeout], cmd, jobs=2, timeout=2.0)
    by_id = {r.mutant.id: r.status for r in results}
    assert by_id["M1"] == MutantStatus.SURVIVED
    assert by_id["M2"] == MutantStatus.KILLED
    assert by_id["M3"] == MutantStatus.KILLED_TIMEOUT
    # Real source file untouched!
    assert "if amount <= 100:" in (repo / "calc.py").read_text(encoding="utf-8")


@pytest.mark.skipif(shutil.which("node") is None, reason="node runtime not installed")
def test_evaluate_mutants_real_nodejs_runner(tmp_path: Path) -> None:
    repo = tmp_path / "jsproj"
    repo.mkdir()
    (repo / "package.json").write_text(
        '{"type":"module","scripts":{"test":"node --test"}}', encoding="utf-8"
    )
    (repo / "math.js").write_text(
        "export function clamp(x, limit) {\n  if (x <= limit) return x;\n  return limit;\n}\n",
        encoding="utf-8",
    )
    (repo / "math.test.js").write_text(
        """import test from 'node:test';
import assert from 'node:assert/strict';
import { clamp } from './math.js';

test('clamps above limit', () => {
  assert.equal(clamp(20, 10), 10);
  assert.equal(clamp(5, 10), 5);
});
""",
        encoding="utf-8",
    )
    m_kill = Mutant(
        id="JS1",
        path="math.js",
        language=Language.JAVASCRIPT,
        line=2,
        col=8,
        operator="boundary_flip",
        priority=10,
        original_line="if (x <= limit) return x;",
        mutated_line="if (x >= limit) return x;",
        mutated_source="export function clamp(x, limit) {\n  if (x >= limit) return x;\n  return limit;\n}\n",
        description="<= to >=",
    )
    results = evaluate_mutants(repo, [m_kill], "node --test", jobs=1, timeout=10.0)
    assert results[0].status == MutantStatus.KILLED

from __future__ import annotations

import ast
from pathlib import Path

from greenlie.models import FileDiff, Language
from greenlie.mutators import generate_mutants, generate_python_mutants, generate_token_mutants


def test_python_mutator_is_diff_scoped_syntax_valid_and_skips_noise() -> None:
    src = '''"""Module docstring with x <= 10."""
import logging

logger = logging.getLogger(__name__)

def untouched(a: int) -> int:
    return a + 1

def apply_discount(amount: int, limit: int, vip: bool) -> int:
    logger.info("checking amount <= limit")
    if amount <= limit and not vip:
        return 0
    return max(0, amount - 10)
'''
    # Target only lines 10-13 (inside apply_discount)
    mutants = generate_python_mutants("src/pricing.py", src, frozenset({10, 11, 12, 13}))
    assert mutants, "Expected surgical mutants on diff lines"
    # Every mutant must parse cleanly and only touch lines 11-13 (line 10 logger.info must be skipped!)
    for m in mutants:
        ast.parse(m.mutated_source)
        assert m.line in {11, 12, 13}
        assert m.original_line != m.mutated_line

    ops = {m.operator for m in mutants}
    assert "boundary_flip" in ops
    assert "bool_op_swap" in ops
    assert "clamp_bypass" in ops or "arith_flip" in ops


def test_token_mutator_skips_comments_strings_and_rust_cfg_test() -> None:
    ts_src = """// if (a <= b) return true;
/* block: a === b && c !== d */
export function allowed(age: number, active: boolean): boolean {
  const msg = "age <= 18 && active === true";
  const tpl = `value >= 10 || false`;
  if (age <= 18 && active === true) {
    return false;
  }
  return true;
}
"""
    mutants = generate_token_mutants(
        "src/auth.ts", ts_src, Language.TYPESCRIPT, frozenset(range(1, 11))
    )
    lines_touched = {m.line for m in mutants}
    assert 1 not in lines_touched
    assert 2 not in lines_touched
    assert 4 not in lines_touched
    assert 5 not in lines_touched
    assert 6 in lines_touched
    assert any("<=" in m.original_line and "<" in m.mutated_line for m in mutants if m.line == 6)
    assert any("&&" in m.original_line and "||" in m.mutated_line for m in mutants if m.line == 6)
    assert any("===" in m.original_line and "!==" in m.mutated_line for m in mutants if m.line == 6)

    rust_src = """pub fn clamp(x: i32, hi: i32) -> i32 {
    let raw = r#"x >= hi && true"#;
    if x >= hi {
        return hi;
    }
    x
}

#[cfg(test)]
mod tests {
    #[test]
    fn t() {
        assert!(super::clamp(5, 3) == 3);
    }
}
"""
    rs_mutants = generate_token_mutants(
        "src/lib.rs", rust_src, Language.RUST, frozenset(range(1, 16))
    )
    rs_lines = {m.line for m in rs_mutants}
    assert 2 not in rs_lines
    assert 3 in rs_lines
    assert all(line < 9 for line in rs_lines)


def test_generate_mutants_round_robin_cap_spreads_across_files(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text(
        "def f(x, y):\n    if x <= y and x == 10:\n        return x + y\n    return 0\n",
        encoding="utf-8",
    )
    (tmp_path / "b.py").write_text(
        "def g(n):\n    if n >= 5:\n        return n - 1\n    return 1\n",
        encoding="utf-8",
    )
    diffs = [
        FileDiff("a.py", Language.PYTHON, False, frozenset({2, 3, 4}), 0, 3),
        FileDiff("b.py", Language.PYTHON, False, frozenset({2, 3, 4}), 0, 3),
    ]
    selected, total = generate_mutants(tmp_path, diffs, max_mutants=4)
    assert total >= 6
    assert len(selected) == 4
    assert {m.path for m in selected} == {"a.py", "b.py"}

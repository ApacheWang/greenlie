# greenlie

> **Your AI coding agent wrote 40 passing tests. Break the code — do they still pass?**

[![CI](https://github.com/ApacheWang/greenlie/actions/workflows/ci.yml/badge.svg)](https://github.com/ApacheWang/greenlie/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/greenlie.svg)](https://pypi.org/project/greenlie/)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-0%20(stdlib)-10b981.svg)](#why-greenlie)
[![Live Demo](https://img.shields.io/badge/live%20demo-interactive%20autopsy-ef4444.svg)](https://apachewang.github.io/greenlie/)
[![License: MIT](https://img.shields.io/badge/license-MIT-gray.svg)](LICENSE)

**`greenlie`** catches **green lies** in AI-written tests in seconds — without ever touching your working tree.

- **Diff-scoped shadow-sandbox mutation verification:** Mutates *only* the executable lines in your current diff (Python AST + JS/TS/Go/Rust lexical mutators) inside disposable parallel sandboxes and computes your real **Truth Score**.
- **<1s Static Test-Slop X-Ray (`GL-SLOP-001..005`):** Catches assertion-free smoke tests, `assert True` / `is not None`-only hollow checks, self-confirming mocks that patch the function under test, silent `except: pass`, and untested diffs.
- **Native Closed-Loop Agent Skill (`SKILL.md`):** One command (`greenlie install-skill`) plugs into **Claude Code, Codex, Cursor, OpenCode, and Antigravity** so agents fix every green lie *before* claiming "all tests pass."
- **Interactive `<80 KiB` Offline HTML Autopsy & PR Proof Cards:** Zero-CDN HTML report + `--format pr-comment` Markdown proof cards for GitHub PRs.

👉 **[Click here to explore the Live Interactive Autopsy Demo](https://apachewang.github.io/greenlie/)** (zero install).

---

## See It Catch Fake-Green Tests in 10 Seconds

```bash
pip install greenlie
greenlie demo
# or run with zero install via uv:
uvx greenlie demo
```

```text
========================================================================
greenlie v0.1.0  |  TRUTH SCORE: 56.2% — 7 GREEN LIE(S) EXPOSED
Target: files  |  Killed: 9/16  |  Incompilable: 0  |  Slop: 2  |  Time: 10.21s
========================================================================

STATIC TEST-SLOP (2):
  [GL-SLOP-002 HIGH] test_pricing.py:11 (test_apply_discount_smoke)
    Test only checks presence/type (`is not None` / `isinstance`) without verifying values.
  [GL-SLOP-003 HIGH] test_pricing.py:21 (test_apply_discount_mocked_sut)
    Test mocks modified production symbol `apply_discount` instead of executing it.

SURVIVING GREEN LIES (7) — code broken, tests STILL passed:
  #1 pricing.py:8 [boundary_flip] — Mutated `<=` to `<`
    - if amount <= 100 and not is_vip:
    + if amount < 100 and not is_vip:
  #2 pricing.py:17 [boundary_flip] — Mutated `<` to `<=`
    - if retries < 0:
    + if retries <= 0:
  #7 pricing.py:6 [bool_literal_flip] — Flipped boolean literal `False` to `True`
    - def apply_discount(amount: int, tier: str, is_vip: bool = False) -> int:
    + def apply_discount(amount: int, tier: str, is_vip: bool = True) -> int:
```

All 4 pytest tests in `demo` passed green — yet `greenlie` proved you could flip `<=` to `<` and even invert the default `is_vip=False` to `True` without a single test failing.

---

## Dogfooding Receipt: What `greenlie` Caught in Its *Own* Passing Suite

Right after all 33 tests in `greenlie` passed, we ran `greenlie` against its own core (`models.py`, `diff.py`, `skill.py`):

| Phase | Pytest | Truth Score | Killed / Evaluable | Green Lies | Time |
| :--- | :--- | :--- | :--- | :--- | :--- |
| Before Truth Loop | 33 / 33 PASSED | **75.0%** | 12 / 16 | **4** | 19.6s |
| After Fixing 4 Blind Spots | 33 / 33 PASSED | **100.0%** | **20 / 20** | **0** | 17.0s |

Real holes caught inside our own passing suite:
1. `models.py:167` — flipping `f.severity == SlopSeverity.HIGH` to `!= SlopSeverity.HIGH` still passed because our fixture had 1 `HIGH` and 1 `MEDIUM` item (symmetric `1 == 1` blind spot!).
2. `skill.py:80` — flipping `if target == "auto":` to `!= "auto"` still passed because tests only exercised `project=True`.
3. `diff.py:128` & `diff.py:132` — breaking Rust trailing `/` and escaped `\"` quote handling still passed.

Static rules were also calibrated across **15 open-source AI repositories** (`Megatron-LM`, `verl`, `OLMo-core`, `LMCache`, `OpenRLHF`, `unsloth`, `LlamaFactory`, `ao`, `ColossalAI`, `Automodel`, `SkyRL`, `AReaL`, `prime-rl`, `open-instruct`, `NeMo-RL`) with **0 crashes** and intra-file helper/callback assertion propagation (`mp.spawn`, `run_distributed_test`, `self._test_*`) to eliminate false positives.

---

## Quickstart

### 1. Run Zero-Config Audit on Any Repo
```bash
greenlie
```
- If your working tree has uncommitted changes, `greenlie` audits your live diff + untracked files.
- **If your working tree is clean**, `greenlie` automatically falls back to auditing the latest source-touching commit (`HEAD`) read-only via `git archive` — instant results on the first run.

### 2. Give Your AI Coding Agent the Closed-Loop Truth Skill
```bash
greenlie install-skill              # auto-detects Claude Code, Codex, Cursor, OpenCode, Antigravity
greenlie install-skill --target all # install to every supported agent
greenlie install-skill --project    # install into current repo (.agents/skills & .claude/skills)
```
Once installed, your agent runs `greenlie check --format agent` before declaring victory and repairs every surviving Green Lie until `TRUTH_SCORE=100.0%`.

### 3. Generate an Offline HTML Autopsy or GitHub PR Proof Card
```bash
# Interactive <80 KiB offline HTML report (zero external CDN)
greenlie check --base main --html autopsy.html

# Collapsible GitHub PR comment with Truth Score badge
greenlie check --base main --format pr-comment

# Static Test-Slop scan only (<1 second, no test runner needed)
greenlie check --static-only

# Benchmark the last 10 commits of any repository read-only
greenlie audit-history --last 10 --html benchmark.html
```

---

## Why `greenlie` vs Traditional Mutation Testers?

| Capability | Traditional (`mutmut` / `stryker`) | `greenlie` |
| :--- | :--- | :--- |
| **Scope & Speed** | Whole repository (minutes to hours) | **Diff-scoped** changed lines only (**seconds**) |
| **Working-Tree Safety** | Mutates files in place (`Ctrl+C` leaves broken code!) | **Zero-pollution parallel shadow sandboxes** (Unix symlinks & admin-free Windows Junctions with safe reparse teardown) |
| **Languages** | Single language per tool | **Python (full AST) + JS/TS + Go + Rust** in one zero-dep CLI |
| **Static Test-Slop Detection** | None | **5 calibrated rules (`GL-SLOP-001..005`)** in `<1s` |
| **AI Coding Agent Loop** | None | **Native `SKILL.md` + `--format agent`** closed-loop repair contract |
| **Shareable Artifacts** | Plain logs | **`<80 KiB` interactive HTML Autopsy + GitHub PR Proof Card** |

---

## Supported Ecosystems & Auto-Detection

| Language | Mutation Engine | Auto-Detected Test Runner | Compile-Error Filtering |
| :--- | :--- | :--- | :--- |
| **Python** | Full stdlib `ast` exact-span mutator (syntax-verified) | `pytest -x -q` (targets changed test files first) | `SyntaxError` / `IndentationError` excluded |
| **JS / TS** | Comment/string/template-literal-safe lexical mutator | `vitest`, `jest`, `node --test`, `npm test` | `TSxxxx` / `SyntaxError` excluded |
| **Go** | Comment/raw-string-safe lexical mutator | `go test -failfast ./...` | `[build failed]` excluded |
| **Rust** | Nested-comment / `r#"..."#` / lifetime-safe mutator (skips `#[cfg(test)]`) | `cargo test` | `error[Exxxx]` excluded |

Override any runner explicitly with `--cmd "<your test command>"`.

---

## Exit Codes

- `0`: Verified — Truth Score `>= --min-score` (default `100.0`) and 0 high-severity static slop findings.
- `1`: One or more surviving **Green Lies** or high-severity **Test-Slop** violations exposed.
- `2`: Clean baseline test suite failed before mutation, or invalid repo/runner configuration.

---

## License

MIT © [ApacheWang](https://github.com/ApacheWang)

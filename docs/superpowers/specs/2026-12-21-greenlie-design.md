# `greenlie` v0.1 Design Specification

> **Catch green lies in AI-written tests.**
> Diff-scoped shadow-sandbox mutation verifier, static test-slop & diff-drift auditor, `<80 KiB` interactive HTML autopsy reporter, and native closed-loop Agent Skill for Claude Code, Codex, Cursor, OpenCode, and Antigravity.

- **Date:** 2026-12-21
- **Location:** `F:\oss_fast\projects\greenlie`
- **Runtime:** Pure Python `>=3.10`, zero mandatory runtime dependencies (stdlib only).
- **License:** MIT

---

## 1. Problem & Product Positioning

AI coding agents (Claude Code, Codex, Cursor, OpenCode, Antigravity) routinely generate dozens of passing unit tests alongside code changes. In practice, many of these tests are **"green lies"** (self-confirming tests): they over-mock the system under test, assert tautologies (`assert True`, `assert res is not None`), contain zero assertions, swallow exceptions, or never test the changed boundary conditions. Traditional mutation testers (`mutmut`, `stryker`) are slow (whole-repo runs), language-siloed, mutate user files in place (dangerous under `Ctrl+C` or concurrent agent edits), and provide no closed-loop integration with AI agents.

**`greenlie` solves this with three concrete guarantees:**
1. **Diff-scoped speed (seconds, not hours):** Mutates *only* executable lines added or modified in the current diff (working tree, `--staged`, `--base <ref>`, or `--commit <sha>`), prioritized by fault impact and capped by `--max-mutants`.
2. **Zero-pollution shadow isolation:** Never writes a single byte to the user's real working tree. Runs all baseline and mutant executions inside disposable parallel shadow workspaces (`-j N`) that link heavy dependency directories (`node_modules`, `target`, `.venv`) via Unix symlinks or admin-free Windows Directory Junctions (`mklink /J`).
3. **Agent-native closed loop + undeniable proof:** Combines instant (<1s) static test-slop detection with empirical mutation proof (`Truth Score = killed / (killed + survived)`), outputs a copyable `--format agent` repair contract + `<80 KiB` offline HTML Autopsy Report, and ships a one-command `install-skill` loop so coding agents fix every green lie before declaring victory.

---

## 2. CLI Interface & Exit Codes

Entrypoint: `greenlie` (`python -m greenlie`).

### 2.1 `greenlie [check] [PATH]`
Audits a git repository (default: current directory `.`). Running bare `greenlie` with no subcommand invokes `check` automatically.

**Zero-Friction Clean-Tree Auto-Fallback:** If the working tree has no uncommitted changes and neither `--staged`, `--base`, `--commit`, nor `--files` is passed, `greenlie check` automatically falls back to auditing the latest commit touching supported source files (walking back up to 10 commits from `HEAD`) and clearly displays the audited commit SHA and subject. This ensures every first-time user who runs `greenlie` inside any clean repo gets an immediate, verifiable audit on the first try.

| Flag | Default | Meaning |
|---|---|---|
| `--staged` | `False` | Inspect staged diff (`git diff --cached`) instead of full working-tree diff. |
| `--base <ref>` | `None` | Inspect `git diff <ref>...HEAD` (plus uncommitted changes if `--include-dirty`, default `False` when `--base` is set). |
| `--commit <sha>` | `None` | Inspect the diff of a single commit (`<sha>^..<sha>`). |
| `--files <p1,p2>` | `None` | Restrict audit to explicit relative file paths (mutates all executable lines in those files; works even outside a git repository). |
| `--cmd <command>` | Auto-detect | Explicit test command executed inside each shadow workspace. |
| `--static-only` | `False` | Run static Test-Slop & Diff-Drift checks only (<1s, no sandbox/test execution). |
| `--max-mutants <N>` | `30` | Maximum prioritized diff mutants to execute. |
| `-j, --jobs <N>` | `min(4, cpu_count)` | Number of parallel shadow worker sandboxes. |
| `--timeout <sec>` | Auto (`max(5, 4 * T_base)`) | Explicit per-mutant timeout override in seconds. |
| `--min-score <pct>` | `100.0` | Minimum Truth Score (%) required for exit code `0` when testable mutants exist. |
| `--format <fmt>` | `text` | Stdout format: `text`, `json`, `agent`, `pr-comment`, or `html`. |
| `--html <file>` | `None` | Write self-contained `<80 KiB` interactive HTML Autopsy Report to `<file>`. |
| `--json <file>` | `None` | Write machine-readable JSON report to `<file>`. |
| `--no-slop-fail` | `False` | Report static Test-Slop findings without failing exit code if Truth Score passes. |

### 2.2 `greenlie audit-history [PATH]`
Benchmarks the last `N` commits that modify both production code and tests (built-in viral benchmark engine for real open-source repositories).

| Flag | Default | Meaning |
|---|---|---|
| `--last <N>` | `10` | Number of qualifying recent commits to audit. |
| `--ref <ref>` | `HEAD` | Starting git ref. |
| `--max-mutants <N>` | `15` | Per-commit mutant budget. |
| `--cmd <command>` | Auto-detect | Test command override. |
| `-j, --jobs <N>` | `min(4, cpu_count)` | Parallel workers per commit. |
| `--html <file>` | `None` | Write aggregated multi-commit HTML Benchmark Report. |
| `--json <file>` | `None` | Write aggregated JSON benchmark data. |

### 2.3 `greenlie install-skill`
Installs `greenlie`'s closed-loop `SKILL.md` into supported AI coding agent skill directories.

| Flag | Default | Meaning |
|---|---|---|
| `--target <name>` | `auto` | One of `auto`, `claude`, `codex`, `cursor`, `opencode`, `antigravity`, `all`. `auto` installs to all detected existing tool config directories (or project `.agents/skills/greenlie` if `--project`). |
| `--project` | `False` | Install into current repository (`.agents/skills/greenlie/SKILL.md` / `.claude/skills/greenlie/SKILL.md`) instead of user home. |
| `--dry-run` | `False` | Print destination paths without writing files. |

### 2.4 `greenlie demo`
Runs a self-contained 3-second local showcase in a temporary repo demonstrating an AI-written function (`apply_discount` / `clamp_rate_limit`) paired with classic AI fake-green tests (mocked SUT, `assert res is not None`, missing boundary checks). Prints the terminal autopsy and optionally writes `--html <path>`.

### 2.5 `greenlie version`
Prints `greenlie <version>`.

### 2.6 Exit Code Contract
- `0`: Audit completed cleanly; Truth Score `>= --min-score` (or 0 executable diff mutants) AND no high-severity static slop errors (unless `--no-slop-fail`).
- `1`: At least one verified `SURVIVED` Green Lie caused Truth Score `< --min-score`, OR high-severity static Test-Slop finding triggered (when `--no-slop-fail` is not set).
- `2`: Usage error, not a git repo (without `--files`), baseline test suite failed in the clean shadow workspace, or test runner could not be detected/invoked.

---

## 3. Architecture & Module Decomposition

All code lives under `src/greenlie/` with strict single-responsibility boundaries:

```
F:\oss_fast\projects\greenlie\
├── SKILL.md                          # Canonical root Agent Skill (directly installable)
├── pyproject.toml                    # Zero-dep Python >=3.10 package metadata
├── README.md                         # Punchy 1-sentence hook, demo, quickstart, benchmark table
├── docs/superpowers/specs/
│   └── 2026-12-21-greenlie-design.md
├── src/greenlie/
│   ├── __init__.py                   # Version & public API exports
│   ├── __main__.py                   # `python -m greenlie` entrypoint
│   ├── models.py                     # Core frozen dataclasses & enums
│   ├── diff.py                       # Unified git diff parser & file classifier
│   ├── slop.py                       # Static Test-Slop & Diff-Drift auditor (GL-SLOP-001..005)
│   ├── mutators.py                   # Python AST + JS/TS/Go/Rust token-safe diff mutators
│   ├── sandbox.py                    # Zero-pollution parallel shadow workspace manager
│   ├── runner.py                     # Test framework detector, executor & status classifier
│   ├── engine.py                     # Orchestrates check() and audit_history() pipelines
│   ├── report.py                     # Text, JSON, Agent-Loop, and <80 KiB HTML renderers
│   ├── skill.py                      # Canonical SKILL.md content & multi-agent installer
│   ├── demo.py                       # Built-in 3-second reproducible showcase
│   └── cli.py                        # Zero-dep argparse CLI dispatcher
└── tests/
    ├── test_diff.py
    ├── test_slop.py
    ├── test_mutators.py
    ├── test_sandbox.py
    ├── test_runner.py
    ├── test_engine.py
    ├── test_report.py
    ├── test_skill.py
    └── test_cli.py
```

---

## 4. Core Data Models (`models.py`)

- `Language(Enum)`: `PYTHON`, `JAVASCRIPT`, `TYPESCRIPT`, `GO`, `RUST`, `OTHER`.
- `FileDiff`: `path: str`, `language: Language`, `is_test: bool`, `added_lines: frozenset[int]`, `deleted_count: int`, `added_count: int`.
- `SlopSeverity(Enum)`: `HIGH`, `MEDIUM`, `INFO`.
- `SlopFinding`: `rule_id: str`, `severity: SlopSeverity`, `path: str`, `line: int`, `symbol: str`, `message: str`, `suggestion: str`.
- `Mutant`: `id: str`, `path: str`, `language: Language`, `line: int`, `col: int`, `operator: str`, `priority: int`, `original_line: str`, `mutated_line: str`, `mutated_source: str`, `description: str`.
- `MutantStatus(Enum)`: `KILLED`, `KILLED_TIMEOUT`, `SURVIVED`, `INCOMPILABLE`.
- `MutantResult`: `mutant: Mutant`, `status: MutantStatus`, `duration_sec: float`, `test_cmd: str`, `output_excerpt: str`.
- `CheckReport`: `repo_root: str`, `diff_target: str`, `test_cmd: str | None`, `baseline_duration_sec: float | None`, `files_changed: list[FileDiff]`, `slop_findings: list[SlopFinding]`, `results: list[MutantResult]`, `total_candidates: int`, `capped_at: int`, `duration_sec: float`.
  - Computed properties:
    - `killed_count` (`KILLED` + `KILLED_TIMEOUT`)
    - `survived_count` (`SURVIVED` — verified Green Lies)
    - `incompilable_count` (`INCOMPILABLE`)
    - `evaluable_count` (`killed_count + survived_count`)
    - `truth_score` (`100.0` if `evaluable_count == 0` else `round(100.0 * killed_count / evaluable_count, 1)`)
- `CommitAuditRow`: `commit_sha: str`, `subject: str`, `author_date: str`, `truth_score: float`, `killed: int`, `survived: int`, `slop_high: int`, `slop_medium: int`, `status: str` (`AUDITED`, `BASELINE_FAILED`, `NO_MUTANTS`).
- `HistoryReport`: `repo_root: str`, `ref: str`, `rows: list[CommitAuditRow]`, `duration_sec: float`.

---

## 5. Subsystem Specifications

### 5.1 Git Diff Parser & File Classifier (`diff.py`)
- Executes `git diff -U0 --no-color --no-ext-diff` for the requested scope:
  - Working tree default: `git diff -U0 HEAD` plus untracked non-ignored files (`git ls-files --others --exclude-standard`) treated as all-lines-added so freshly AI-created files are never missed!
  - `--staged`: `git diff -U0 --cached`.
  - `--base <ref>`: `git diff -U0 <ref>...HEAD`.
  - `--commit <sha>`: `git diff -U0 <sha>^ <sha>`.
- Parses `+++ b/<path>` and `@@ -a,b +c,d @@` hunks accurately (handling `d == 0` pure deletions, `d` omitted meaning `1`, and quoted git paths).
- Language detection by suffix: `.py` (`PYTHON`), `.js`/`.mjs`/`.cjs`/`.jsx` (`JAVASCRIPT`), `.ts`/`.tsx`/`.mts`/`.cts` (`TYPESCRIPT`), `.go` (`GO`), `.rs` (`RUST`).
- Test-file classification (normalized POSIX paths):
  - Matches `tests/`, `test/`, `__tests__/`, `spec/`, filename prefix `test_`, filename suffixes `_test.py`, `_test.go`, `.test.ts`, `.test.tsx`, `.test.js`, `.test.jsx`, `.spec.ts`, `.spec.js`, or Rust inline `#[cfg(test)]` blocks (for Rust, lines inside `#[cfg(test)] mod tests { ... }` are tagged as test lines rather than production mutation targets!).
- Excludes lockfiles, minified bundles, vendored/generated paths (`package-lock.json`, `pnpm-lock.yaml`, `yarn.lock`, `Cargo.lock`, `*.min.js`, `*.pb.go`, `node_modules/`, `dist/`, `build/`, `.venv/`).

### 5.2 Static Test-Slop & Diff-Drift Auditor (`slop.py`)
Runs in `<1s` with zero external dependencies on all modified/added test files and production diffs:

1. **`GL-SLOP-001` (HIGH) — Assertion-Free Test:**
   - Python AST: any `def test_*` / `async def test_*` (touching changed lines, or entire newly added test file) containing zero `Assert` nodes and zero calls matching assertion/verification helpers (`assert*`, `pytest.raises`, `pytest.warns`, `pytest.approx`, `raises`, `fail`, `expect`, `verify`, `check_*`, `mock.assert_*`). Excludes `@pytest.mark.parametrize` wrapper delegation to a helper whose name starts with `assert`/`check`/`verify`.
   - JS/TS/Go/Rust token-aware scanner: scans test blocks (`test(...)`, `it(...)`, `func Test*(t *testing.T)`, `#[test] fn ...`) for zero assertion tokens (`expect(`, `assert`, `should`, `t.Error`, `t.Fatal`, `t.Fail`, `require.`, `assert_eq!`, `assert_ne!`, `assert!`, `#[should_panic]`).
2. **`GL-SLOP-002` (HIGH) — Tautological or Hollow Assertion:**
   - Detects `assert True`, `assert 1`, `assert x == x`, `expect(true).toBe(true)`, or test functions whose *only* assertions are presence-only checks (`assert res is not None`, `assert isinstance(...)`, `expect(x).toBeDefined()`, `expect(x).not.toBeNull()`) without any value, state, or exception assertion.
3. **`GL-SLOP-003` (HIGH) — Self-Confirming Mock (Mocking the SUT):**
   - Collects production symbol names (functions, methods, classes) defined or modified in the current diff.
   - Flags any test function that patches/mocks (`monkeypatch.setattr`, `mock.patch`, `patch(...)`, `vi.mock`, `jest.mock`, `vi.spyOn`) a symbol directly modified in the diff AND asserts only mock call/return values without executing the real modified implementation.
4. **`GL-SLOP-004` (MEDIUM) — Swallowed Failure / Unconditional Skip:**
   - Flags `except ...: pass` / `except ...: return` inside test bodies or newly added production diff lines, and unconditional `pytest.skip(...)` / `it.skip(...)` / `test.skip(...)` / `t.Skip(...)` / `#[ignore]` added in the diff without a guard condition.
5. **`GL-SLOP-005` (MEDIUM / INFO) — Untested Diff or Scope Creep:**
   - `MEDIUM`: Production diff modifies `>= 10` executable lines across supported languages while the diff contains **zero** added/modified test lines.
   - `INFO`: Diff touches `>= 6` production files with small scattered edits (`< 4` changed lines per file across >60% of files), signaling potential unrequested agent churn.

### 5.3 Diff-Scoped Surgical Mutators (`mutators.py`)
Only mutates **added/modified executable production lines** in `diff_lines`. Never mutates test files, imports, type annotations, docstrings, comments, string literals, or pure logging calls (`logger.*`, `logging.*`, `print(...)`, `console.log(...)`, `println!(...)`, `fmt.Print*`).

#### Python AST Mutator (100% Syntax-Valid via `ast` + line/col spans)
Uses Python 3.10+ exact `lineno`, `col_offset`, `end_lineno`, `end_col_offset` byte/character offsets to perform surgical source-slice replacement (preserving exact formatting and line numbers!), then validates `ast.parse(mutated_source)` before emitting:
- **Priority 10 (Highest Fault Impact):**
  - Boundary comparison flips: `<` <-> `<=`, `>` <-> `>=`.
  - Equality inversion: `==` <-> `!=`, `is` <-> `is not`, `in` <-> `not in`.
  - Condition / guard negation: `if cond:` -> `if not (cond):` (for non-trivial `if` guards, especially early returns/raises).
  - Return value corruption: `return expr` (non-`None`) -> `return None`.
- **Priority 8 (High Impact):**
  - Boolean operator swap: `and` <-> `or`.
  - Boolean literal flip: `True` <-> `False`.
  - Arithmetic operator flip: `+` <-> `-`, `*` -> `/`, `//` -> `/`, `/` -> `*`.
- **Priority 6 (Medium Impact):**
  - Clamp / bound guard bypass: `max(a, b)` -> `a` (or `b`), `min(a, b)` -> `a`.
  - Integer constant off-by-one: `0` -> `1`, `1` -> `0`, `n` -> `n + 1` (restricted to arithmetic/comparison/slice/index contexts; skips dict keys & status codes in logging).
  - Unary negation drop: `-x` -> `x`, `not x` -> `x`.

#### Multi-Language Lexical Token-Safe Mutator (JS/TS, Go, Rust)
Implements a clean, shared comment-and-string-aware scanner per language:
- Properly skips `// ...`, `/* ... */` (including nested `/* */` in Rust), `"..."`, `'...'`, backtick template/raw strings (`` `...` ``), and Rust raw strings (`r#"..."#`) + lifetime tokens (`'a`).
- On Rust files, skips lines inside `#[cfg(test)]` modules.
- Emits surgical line/col token replacements with priority scoring:
  - Priority 10: `<=` <-> `<`, `>=` <-> `>`, `===` <-> `!==`, `==` <-> `!=`.
  - Priority 8: `&&` <-> `||`, `true` <-> `false`.
  - Priority 6: binary `+` <-> `-` (excluding `++`/`--`/`+=`/`-=`/`->`), negation `!expr` -> `expr` inside `if (...)` / `if ... {`.

#### Deterministic Cap & Diversity Selection
When candidate mutants exceed `--max-mutants`:
- Sorts by `(priority DESC, file_path ASC, line ASC, operator ASC)` and applies round-robin across distinct `(file, line)` locations first so one dense line doesn't starve the rest of the diff.

### 5.4 Isolated Shadow Sandbox (`sandbox.py`)
- **Zero-pollution guarantee:** User's repo root is treated strictly **read-only**.
- **Workspace construction:**
  - Creates temp root under `tempfile.mkdtemp(prefix="greenlie-")`.
  - Copies tracked + dirty repo files excluding heavy/VCS directories: `.git`, `node_modules`, `target`, `.venv`, `venv`, `__pycache__`, `.pytest_cache`, `.mypy_cache`, `.ruff_cache`, `.next`, `dist`, `build`, `.tox`.
  - Links heavy dependency directories (`node_modules`, `target`, `.venv`, `venv`) into each worker sandbox:
    - Unix/macOS: `os.symlink(src, dst, target_is_directory=True)`.
    - Windows: `cmd /c mklink /J <dst> <src>` (Directory Junction — requires **no Administrator privileges** and **no Developer Mode**). If junction creation ever fails, falls back gracefully to env injection (`NODE_PATH`, `CARGO_TARGET_DIR`, `VIRTUAL_ENV`).
  - Note on `Cargo` (`target`): for parallel Rust workers (`-j > 1`), sets `CARGO_TARGET_DIR` per worker (or serializes Rust builds to `-j 1` when sharing `target` to avoid Cargo lock contention while keeping incremental cache warm!).
- **Parallel workers (`-j N`):** Creates `min(jobs, len(mutants))` independent worker sandboxes (each copies only the lightweight source tree; heavy deps stay junctioned/symlinked). Within each worker, a single mutant modifies only its 1 target file and restores the exact original bytes in a `finally:` block before taking the next mutant.
- **Guaranteed cleanup:** Context manager + `atexit` registry removes temp sandboxes safely by unlinking every symlink and Windows Directory Junction (`os.path.islink(p)` or `bool(os.lstat(p).st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)` on Windows, compatible with Python 3.10+ before `os.path.isjunction`) via `os.unlink`/`os.rmdir` BEFORE calling `shutil.rmtree` — guaranteeing `shutil.rmtree` NEVER traverses into the user's real `node_modules`/`target`/`.venv` (**CRITICAL safety invariant explicitly tested in `test_sandbox.py`**).
- **Read-only history materialization (`audit-history`):** Historical commits are extracted into disposable temp shadow workspaces via `git archive <sha>` (never `git checkout` in the user's repo), keeping the user's `HEAD` and dirty working tree 100% untouched.

### 5.5 Test Runner & Status Classification (`runner.py`)
- **Auto-detection priority (when `--cmd` is omitted):**
  1. Python (`pyproject.toml` / `setup.cfg` / `pytest.ini` / `*.py` changed): uses `[sys.executable, "-m", "pytest", "-x", "-q"]`. If diff includes Python test files, tests those targeted test files first when baseline passes!
  2. JS/TS (`package.json`): inspects `package.json` `scripts.test` / `devDependencies` -> `npx vitest run`, `npx jest --bail`, or `npm test` (using `shell=True` / `shutil.which` cleanly on Windows & POSIX).
  3. Go (`go.mod`): `go test -failfast ./...` (or targeted changed package `./<pkg>/...`).
  4. Rust (`Cargo.toml`): `cargo test --no-fail-fast` / `cargo test`.
- **Baseline Verification:**
  - Runs the test command ONCE in a clean shadow sandbox before any mutations.
  - Captures `T_base`. If return code != 0 -> aborts immediately with exit code `2` and prints baseline stderr/stdout excerpt.
  - Default timeout per mutant: `max(5.0, min(120.0, 4.0 * T_base + 2.0))`.
- **Result Classification:**
  - `TimeoutExpired` -> `MutantStatus.KILLED_TIMEOUT` (counts as killed; infinite loop caught).
  - Return code `0` -> `MutantStatus.SURVIVED` (**verified Green Lie**).
  - Non-zero return code -> checks stderr/stdout against language compile-error patterns (`SyntaxError`, `IndentationError`, `error TS`, `error[E`, `could not compile`, `build failed`, `# ` Go compile error) -> `MutantStatus.INCOMPILABLE` (excluded from Truth Score denominator) else `MutantStatus.KILLED`.

### 5.6 Multi-Format Reporting (`report.py`)
1. **`text` (Terminal):** Crisp ANSI-aware (auto-disabled when not TTY) summary:
   - Truth Score banner (`e.g. 64.3% — 5 GREEN LIES FOUND`), baseline time, total runtime.
   - Static Test-Slop table (rule ID, severity, file:line, reason).
   - Every `SURVIVED` Green Lie with exact `- original` / `+ mutated` diff line so a human sees the hole in 2 seconds.
2. **`agent` (AI Coding Agent Closed-Loop Format):** Ultra-compact, token-efficient markdown checklist designed specifically to be read by Claude Code / Codex / Cursor / Antigravity:
   - Exact file:line, exact mutation that survived, exact instruction (`Write a test assertion that fails when line X is changed from A to B and passes on the real code`), plus any `GL-SLOP-*` fixes needed.
3. **`pr-comment` (GitHub PR Proof Card — Viral Loop):** Clean GitHub-Flavored Markdown block with Truth Score status badge, killed/survived/slop counts, collapsible `<details>` listing any surviving Green Lies with diff snippets, and attribution footer linking to `ApacheWang/greenlie` so every PR comment organically showcases the tool.
4. **`json`:** Deterministic structured schema suitable for CI gates, PR bots, and historical benchmarking.
5. **`html` (`<80 KiB` Self-Contained Offline Autopsy Report):**
   - Zero external JS/CSS/CDN links; works offline by double-clicking.
   - Clean high-contrast dark/light editorial layout with Truth Score SVG ring gauge, summary KPI pills (`Truth Score`, `Green Lies`, `Killed`, `Test-Slop`), filterable tabs (`Green Lies`, `Test Slop`, `Killed Mutants`, `All`), side-by-side red/green mutated code cards, and a 1-click **"Copy Fix Prompt for AI Agent"** button.
   - Also supports multi-commit `HistoryReport` leaderboard view for `audit-history` and powers the live GitHub Pages showcase (`docs/index.html`).

### 5.7 Native Agent Skill & Installer (`skill.py` + root `SKILL.md`)
- Root `SKILL.md` teaches any coding agent the exact 3-step Truth Loop:
  1. After writing code and tests, run `greenlie check --format agent`.
  2. If exit code != `0`, inspect every listed `SURVIVED` Green Lie and `GL-SLOP-*` finding; add real behavior/boundary assertions (never weaken code or silence checks).
  3. Re-run `greenlie check --format agent` until `Truth Score == 100%` and exit code `0` before claiming tests pass.
- `greenlie install-skill` writes `SKILL.md` to:
  - `claude`: `~/.claude/skills/greenlie/SKILL.md`
  - `codex`: `~/.codex/skills/greenlie/SKILL.md`
  - `cursor`: `~/.cursor/rules/greenlie.mdc` (Cursor rule header + body)
  - `opencode`: `~/.config/opencode/skills/greenlie/SKILL.md`
  - `antigravity`: `~/.agents/skills/greenlie/SKILL.md`

---

## 6. Testing & Real-World Calibration Plan

1. **Strict TDD Unit & Integration Suite (`pytest`):**
   - `test_diff.py`: staged/unstaged/base/commit/untracked diff parsing, hunk edge cases, Rust `#[cfg(test)]` line classification.
   - `test_slop.py`: all 5 rules (`GL-SLOP-001..005`) across Python + JS/TS + Go + Rust, including negative precision cases (legitimate helpers, parametrized tests, guarded skips, non-SUT mocks).
   - `test_mutators.py`: Python AST exact-span mutation + syntax validity + skip rules (imports/docstrings/logs/annotations); JS/TS/Go/Rust comment/string/template-literal immunity and priority capping.
   - `test_sandbox.py`: zero-mutation guarantee on source repo, Windows junction / Unix symlink creation & **safe teardown verifying real linked directory contents survive intact**, parallel `-j` isolation.
   - `test_runner.py`: framework auto-detection, baseline failure exit `2`, timeout -> `KILLED_TIMEOUT`, compile error -> `INCOMPILABLE`, real failure -> `KILLED`, pass -> `SURVIVED`.
   - `test_engine.py`: end-to-end git repo checks (`check` & `audit-history`) with both weak AI tests (`Truth Score < 100%`) and strong repaired tests (`Truth Score == 100%`).
   - `test_report.py`: JSON schema validity, `agent` format clarity, HTML `<80 KiB` size budget + zero external CDN URLs + valid escaping.
   - `test_skill.py` & `test_cli.py`: `install-skill` dry-run and real install across all targets, `demo` end-to-end, CLI exit codes `0/1/2`.
2. **Real-World Calibration & Day-1 Benchmark:**
   - Run `greenlie audit-history` against real open-source repos locally (`F:\oss_fast\repos`) + synthetic JS/TS/Go/Rust fixtures to verify zero crashes, zero false-positive `SURVIVED` on compile errors, and real empirical findings ready for README & Show HN / Reddit launch.
3. **CI Matrix (`.github/workflows/ci.yml`):**
   - Runs `ruff check`, `ruff format --check`, and `pytest` across **Python 3.10 & 3.12 on Ubuntu Linux AND Windows** (verifying Windows junction safety directly in GitHub Actions!).

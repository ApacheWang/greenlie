# `greenlie` v0.1.0 Multi-Channel Launch Kit

All numbers below are 100% empirically verified from real `greenlie` runs on 2026-12-21.

---

## 1. Hacker News (`Show HN`)

**Title:**
`Show HN: Greenlie – Catch AI-written tests that still pass when you break the code`

**Body:**
Hi HN,

One of the sneakiest failure modes with coding agents (Claude Code, Codex, Cursor) is "green lies": the agent finishes a task, writes 20 unit tests, all 20 pass, and prod still breaks because the tests mocked the function they were supposed to test, asserted `is not None`, or never hit the changed boundary condition.

Traditional mutation testers (`mutmut`, `stryker`) solve a related problem, but they mutate files in place (dangerous if you hit Ctrl+C or run alongside an agent), scan entire repos slowly, and don't speak to coding agents.

I built **greenlie** (pure Python 3.10+, zero runtime dependencies) to fix this specifically for diff-level and agentic workflows:

- **Diff-scoped & fast:** Only mutates executable lines touched in your current git diff (or auto-falls back to `HEAD` on a clean tree so running `greenlie` gives immediate output). Supports Python (full `ast`), plus comment/string-safe lexical mutators for JS/TS, Go, and Rust.
- **Zero-pollution shadow sandboxes:** Never writes a byte to your working tree. Runs mutations in parallel disposable temp workspaces, linking `node_modules`/`target`/`.venv` via symlinks (or admin-free Windows Directory Junctions with safe reparse-point teardown).
- **<1s Static Test-Slop X-Ray:** Flags assertion-free smoke tests, tautological/hollow assertions, self-confirming SUT mocks, silent `except: pass`, and untested diffs.
- **Closed-loop Agent Skill (`greenlie install-skill`):** Installs a `SKILL.md` for Claude Code / Codex / Cursor / OpenCode / Antigravity that forces the agent to run `greenlie check --format agent` and kill every surviving mutation before claiming "all tests pass."

Honest dogfooding moment: right after all 33 pytest tests in `greenlie` itself passed, I ran `greenlie` on its own core (`models.py`, `diff.py`, `skill.py`). In 19.6s it caught **4 real holes** (75.0% Truth Score), including flipping `f.severity == SlopSeverity.HIGH` to `!= SlopSeverity.HIGH` — which still passed because my test fixture had 1 HIGH and 1 MEDIUM finding (a symmetric `1 == 1` blind spot). Fixing those 4 holes brought it to 100.0% (20/20 killed).

- GitHub: https://github.com/ApacheWang/greenlie
- Live Interactive Autopsy Demo (zero install): https://apachewang.github.io/greenlie/
- Try in 10s: `pip install greenlie && greenlie demo`

Would love feedback on the mutation operators and false-positive heuristics across JS/TS/Go/Rust repos!

---

## 2. Reddit (`r/ClaudeAI` / `r/codex` / `r/LocalLLaMA`)

**Title:**
`I got tired of Claude Code / Codex writing "all green" tests that mock the bug away — so I built a zero-dep Skill + CLI that breaks your diff in a shadow sandbox to prove tests actually work`

**Body:**
Every week I see the same pattern with coding agents:
1. Agent edits 40 lines of code and adds 15 unit tests.
2. Agent proudly reports: *"All 15 tests pass!"*
3. You inspect the tests and find `assert result is not None`, mocked versions of the exact function it just edited, and zero boundary assertions (`<=` vs `<`).

So I built **`greenlie`** (open-source MIT, zero dependencies, works with Claude Code, Codex, Cursor, OpenCode, and Antigravity):

- **How it works:** It takes ONLY the lines in your current `git diff`, copies them into disposable parallel shadow sandboxes (so it NEVER corrupts your working tree), injects surgical bugs (`<=` -> `<`, `==` -> `!=`, `and` -> `or`, `return None`, `True` -> `False`), and re-runs your tests.
- Every injected bug where all your tests *still pass* is exposed as a **Green Lie**.
- Run `greenlie install-skill` once, and your agent automatically runs `greenlie check --format agent` in a loop until **Truth Score = 100%**.

When I ran it on its own passing 33-test suite, it immediately caught 4 holes where flipping `==` to `!=` still passed every test (75% -> 100% after fixing).

- **Live interactive demo (no install):** https://apachewang.github.io/greenlie/
- **Repo & Skill:** https://github.com/ApacheWang/greenlie
- **Try in 10 seconds:** `pip install greenlie && greenlie demo`

---

## 3. X / Twitter Thread

**Tweet 1:**
Your AI coding agent just wrote 40 passing tests.
Flip `<=` to `<` in your diff — do they still pass?

I built `greenlie`: a zero-dependency CLI & Claude/Codex Skill that breaks your git diff inside isolated shadow sandboxes to expose "green lies" in seconds.

Live interactive demo: https://apachewang.github.io/greenlie/
GitHub: https://github.com/ApacheWang/greenlie

**Tweet 2:**
Best proof it actually works:
Right after all 33 tests in `greenlie` itself passed, I pointed `greenlie` at its own core modules.

In 19s it exposed 4 real blind spots — including flipping `severity == HIGH` to `severity != HIGH` and STILL passing (symmetric `1 == 1` test fixture!).
Truth Score jumped 75% → 100% (20/20 killed).

**Tweet 3:**
Why not just use mutmut / stryker?
- Diff-scoped (seconds, not hours)
- Zero-pollution shadow sandboxes (safe under Ctrl+C & parallel agents)
- Python AST + JS/TS + Go + Rust
- <1s static Test-Slop X-Ray (empty tests, `is not None`-only, mocking SUT)
- `greenlie install-skill` gives Claude Code / Codex / Cursor a self-fixing Truth Loop.

---

## 4. 中文开发者社区（V2EX / 掘金 / 知乎 / 阮一峰科技爱好者周刊投稿）

**标题（V2EX / 掘金 / 知乎）：**
`受够了 Claude Code / Codex 写“把逻辑改崩依然全绿”的假测试，我做了个零依赖开源工具 + Agent Skill（greenlie）`

**核心正文：**
用 Claude Code / Codex / Cursor 写代码最坑的一个现象：AI 改完需求顺手给你补 30 个单测，跑完汇报“全部绿灯通过”，结果一上线还是崩。点进去一看全是**“绿色谎言（Green Lies）”**：
- 把正在测的函数自己给 mock 掉了，测了个寂寞；
- 全篇只有 `assert res is not None`；
- 边界条件 `<=` 改成 `<` 甚至默认参数 `False` 改成 `True`，测试依然全绿。

为此我做了开源工具 **`greenlie`**（纯 Python 3.10+ 零外部依赖，MIT 协议）：
1. **Diff 级影子沙箱实证变异（秒级出结果，绝不污染工作区）**：只针对当前 `git diff` 改动行在独立临时沙箱里注入真实故障（支持 Python 完整 AST + JS/TS/Go/Rust），Windows 免管理员权限自动联接 `node_modules`，随时 Ctrl+C 零脏代码。
2. **<1 秒静态假测试 X 光**：直接抓无断言空跑、敷衍断言、Mock 自证、吞异常 `except: pass`。
3. **一行接入 Agent 闭环 Skill**：`greenlie install-skill` 一键装进 Claude Code / Codex / Cursor / OpenCode / Antigravity，逼着 AI 在说“测试全过”前把所有 Green Lie 修到 **Truth Score 100%**。
4. **狗粮实测**：刚做完跑完 33 个全绿单测后，我拿 `greenlie` 扫了自己核心代码，19 秒直接揪出 4 个真实测试盲区（连 `== HIGH` 改成 `!= HIGH` 居然都能全过），补齐断言后 Truth Score 从 75.0% 拉到 100.0%（20/20 全击杀）。

- 在线交互式验尸报告 Demo（免安装可点）：https://apachewang.github.io/greenlie/
- GitHub 仓库：https://github.com/ApacheWang/greenlie
- 10 秒体验：`pip install greenlie && greenlie demo`

**阮一峰科技爱好者周刊（`ruanyf/weekly` Issues）投稿格式：**
- **名称**：greenlie — 专抓 AI 编程“假绿测试”的 Diff 级影子沙箱变异验真工具 & Agent Skill
- **地址**：https://github.com/ApacheWang/greenlie
- **在线演示**：https://apachewang.github.io/greenlie/
- **简介**：针对 AI 编程工具常生成“代码改坏但测试依然全绿”的自证测试问题，greenlie 仅针对当前 Git Diff 在零污染影子沙箱内注入边界/逻辑变异（支持 Python/JS/TS/Go/Rust），几秒内给出测试真相分（Truth Score）与离线交互式 HTML 验尸报告，并支持一键安装为 Claude Code / Codex / Cursor 闭环 Skill。

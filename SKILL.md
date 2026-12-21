---
name: greenlie
description: Verify that AI-written tests actually catch real bugs before claiming tests pass. Runs diff-scoped shadow-sandbox mutations and static test-slop checks via `greenlie check --format agent`.
---

# greenlie — Truth Loop for Coding Agents

NEVER claim "all tests pass" after writing or editing tests until `greenlie` proves those tests actually fail when your production diff is broken.

## Mandatory 3-Step Truth Loop

1. **Run the diff-scoped audit (zero risk to working tree):**
   ```bash
   greenlie check --format agent
   ```
   (If the project uses a custom test command, pass `--cmd "<command>"`.)

2. **Fix every exposed Green Lie & Static Test-Slop item:**
   - For each `SURVIVING_GREEN_LIE` (`file:line`: `original` -> `mutated` still passed):
     - Add a concrete behavioral or boundary test assertion that **FAILS** on `mutated` and **PASSES** on `original`.
     - NEVER weaken production code, delete lines, or skip checks to silence `greenlie`.
   - For each `GL-SLOP-*` finding:
     - Replace assertion-free smoke tests (`GL-SLOP-001`), tautological/presence-only assertions (`GL-SLOP-002`), self-confirming SUT mocks (`GL-SLOP-003`), or silent `except: pass` blocks (`GL-SLOP-004`) with real assertions against real production code.

3. **Re-run until verified 100%:**
   ```bash
   greenlie check --format agent
   ```
   Only report completion once exit code is `0` (`TRUTH_SCORE=100.0%`, `GREEN_LIES=0`).

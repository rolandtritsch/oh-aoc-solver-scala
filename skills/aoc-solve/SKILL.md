---
name: aoc-solve
description: Implement one Advent of Code part in Scala, from first principles, following scala3-aoc's project conventions.
triggers:
  - aoc-solve
  - implement solution
---

Implement the part assigned by `aoc-workflow` — one year, one day, one part —
in the `scala3-aoc` repository.

**Solve from the official problem statement and your own reasoning only.**
Never search for, read, or adapt another author's solution, editorial,
walkthrough, or code for this specific puzzle. Reusing your own general
Scala/algorithm knowledge is fine; reusing someone else's solution to *this*
puzzle is not.

Read `scala3-aoc/AGENTS.md` before writing any code — it's loaded
automatically as a project skill and defines the mandatory conventions
(package layout, ZIO-only effects, no `var`, end markers, pure `part1`/`part2`
functions, domain typing at the input boundary, etc.). Follow it exactly;
these rules are scalafix/scalafmt-enforced, not just suggestions.

Concretely, for year `YYYY` day `NN` part `P`:
1. The problem statement is at `YYYY/problems/DayNNProblem.txt` and the
   personal input at `YYYY/src/main/resources/inputs/DayNN.txt` (from
   `aoc-gather` — run it first if either is missing).
2. `YYYY/` itself always exists by the time you're solving a day — a
   brand-new year is bootstrapped from `0000/`'s template by its own
   year-probe-claim phase (see `aoc-workflow` SKILL.md's step 4d), once
   every prior year is fully accepted and the site confirms the new year is
   published, before any day's part1 of the new year can be claimed. If
   `YYYY/src/main/scala/aocYYYY/dayNN/` doesn't exist yet (this day's first
   part), create it following the `0000` template's shape (`Part1.scala`,
   `Part2.scala`, `ReadFile.scala`, plus any day-local helpers) — do not
   copy `0000`'s actual Day00 logic, only its structure.
3. Implement `PartP.scala`'s pure function; wire it into `Main.scala` if not
   already wired.
4. Add/extend tests under `YYYY/src/test/scala/aocYYYY/dayNN/` covering the
   official worked example(s) from the problem statement, plus the real
   input's computed answer once known.
5. From inside `YYYY/`, run:
   ```bash
   sbt --server --batch 'scalafmtAll; scalafmtSbt'
   sbt --server --batch 'clean; compile; testOnly *'
   sbt --server --batch 'scalafixAll --check'
   ```
   All must pass before handing off to `aoc-submit`. `testOnly *`, not
   `test` — the pinned sbt thin client can silently select `testQuick`
   for plain `test`.
6. Run `git diff --check` from the repo root before committing.

Commit with the configured bot identity (`git config user.name`/`user.email`
— already set up by `aoc-workflow`'s setup step, don't override it) directly
to `main`. There's no integrator/reviewer role here — verify it yourself via
step 5, then commit. Do not push yet; `aoc-workflow` pushes after `aoc-submit`
confirms acceptance, so a submission failure doesn't leave a wrong answer's
commit as the latest pushed state.

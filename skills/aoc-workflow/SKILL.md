---
name: aoc-workflow
description: Top-level entry point for the AoC solver. Do exactly one year/day/part, then stop. Invoked by the aoc-solver-daily automation and by manual runs.
triggers:
  - aoc-workflow
  - solve next day
  - work on aoc
---

This is the only skill the automation prompt names directly; it coordinates
`aoc-build-state`, `aoc-gather`, `aoc-solve`, and `aoc-submit`. **Do exactly
one part this run, then stop** — never loop across multiple parts in the
same invocation, even if one finishes quickly.

## 0. Set up the workspace (every run)

Each automation run gets its own fresh `$AUTOMATION_WORKSPACE_BASE`
(`/home/openhands/.openhands/workspaces/automation-runs/<run_id>/`) — not a
directory shared across runs, so `scala3-aoc/` never already exists here.
(`$HOME`, i.e. `/home/openhands`, is the persistent EFS-backed path, so `sbt`
and Coursier's own caches under `$HOME/.sbt`/`$HOME/.cache/coursier` DO
survive across runs even though the git checkout doesn't — only the
checkout itself is always fresh.) Clone and configure it every time:

```bash
cd "$AUTOMATION_WORKSPACE_BASE"   # falls back to the current working dir if unset
if [ ! -d scala3-aoc ]; then
  git clone https://github.com/rolandtritsch/scala3-aoc.git
fi
cd scala3-aoc
git fetch origin && git reset --hard origin/main
git config user.name "OpenHands AoC Solver"
git config user.email "openhands-aoc-solver@users.noreply.github.com"
git config credential.https://github.com.helper '!gh auth git-credential'
export GH_TOKEN AOC_SESSION
```

`GH_TOKEN` and `AOC_SESSION` are injected as profile secrets, but **only as
shell variables, not exported** — `echo "$AOC_SESSION"` sees it, but a child
process like `python3 script.py` does not unless you `export` it first. The
`export GH_TOKEN AOC_SESSION` above (exporting already-set variables,
no `=value` needed) fixes this for the rest of the run, as long as every
subsequent command runs in the **same** terminal session (don't `reset` the
terminal mid-run). `gh auth git-credential` then picks up `GH_TOKEN`
automatically — you don't need to run `gh auth login`.

## 1. Build state if missing

```bash
test -f .openhands.state || echo "need aoc-build-state"
```

If it's missing, invoke the `aoc-build-state` skill now, commit the result,
then continue to step 2 in the **same** run (building state isn't "the one
unit of work" by itself — it's a prerequisite).

## 2. Find the next unsolved part

```bash
python3 <aoc-workflow skill directory>/scripts/next_unsolved.py
```

If it prints `DONE`, say so and stop — every part 2015-2025 is accepted,
there's nothing to do.

Otherwise it prints the `year`, `day`, `part`, and which of
`problem_exists`/`input_exists`/`code_exists`/`confirmed_answer_cached` are
already true for that part.

## 3. Do exactly that one part

- If `problem_exists` or `input_exists` is `False`: invoke `aoc-gather` for
  that year/day first.
- If `code_exists` is `False` (or `part == 2` and part 1's code exists but
  part 2's doesn't): invoke `aoc-solve` for that year/day/part.
- Invoke `aoc-submit` for that year/day/part with the answer your solution
  computed (run the `Main` app or the test that prints it — don't hand-type a
  number you haven't actually computed this run).
- If `aoc-submit` exits `2` (rate-limited): stop immediately, don't retry,
  don't mark anything accepted, just report the rate limit and end the run.
  The next scheduled tick will pick this same part back up.
- If `aoc-submit` exits `0` (accepted or matched): update
  `.openhands.state` — add `"<year>/<day>/<part>": {"status": "accepted",
  "answer": "<value>", "source": "submitted"|"compared", "verified_at":
  "<now, ISO8601>"}` to its `parts` object, bump `updated_at`, commit
  everything (state file, any new `problems/`/`inputs/` files, the Scala
  solution) with one descriptive commit, and `git push`.
- If `aoc-submit` exits `1` (wrong answer, or a mismatch in compare-only
  mode): do **not** update state as accepted, do **not** push. Report the
  failure clearly (this is a real bug in the solution, not something to
  paper over) and stop — don't keep guessing answers in the same run.

## 3a. Day 25 part 1 acceptance also claims part 2, in the same run

If the part you just accepted in step 3 is `<year>/25/1`, immediately also
run `aoc-submit`'s `scripts/claim_day25.py --year <year>` (see that skill's
doc for why this exists — it's not assumed automatic). Record its result
into `.openhands.state` under `"<year>/25/2"` before committing:
- exit `0`: `{"status": "accepted", "answer": "auto", "source": "claimed",
  "verified_at": "<now>"}`.
- exit `1`: don't add an entry — this means you don't actually hold all 49
  other stars for that year yet (a real bug: some earlier part for this
  year is wrong or unaccepted despite what local state says). Report this
  clearly; it's more serious than a normal wrong-answer case because it
  implies a false "accepted" entry already exists for a different part.

This still counts as "exactly one part" for step 3's rule — it's a direct,
automatic consequence of the part you already solved, not separate new work.

## 4. Stop

Whether this part succeeded, failed, or the site rate-limited you: end the
run after handling exactly one part. The next invocation re-reads
`.openhands.state` and the repository from scratch — nothing here depends on
this conversation's memory.

# oh-aoc-solver-scala

A git-tracked configuration repo for an OpenHands "agent profile" (the
`aoc-solver`) that solves [Advent of Code][] puzzles in Scala inside the
[scala3-aoc][] repository. Several conversations of this profile run
concurrently, each claiming one part at a time via a git-branch
compare-and-swap protocol (no external lock service) — see [CLAUDE.md][]'s
"parallel claim protocol" section for exactly how. Pushed to the live
`openhands.tritsch.org` instance via its REST API with `scripts/apply.sh` —
this repo contains no application code or infrastructure of its own.

Mirrors the shape of [OS.OpenHands.Config][] (a sibling instance's config
repo) and borrows both the state-management and parallel-branch lessons from
the earlier, more elaborate 4-agent [pcc-aoc-solver-scala][] effort — kept
deliberately simpler here: one agent profile, a small handful of skills, and
git itself as the only coordination mechanism between concurrent runs.

[Advent of Code]: https://adventofcode.com
[scala3-aoc]: ../scala3-aoc
[OS.OpenHands.Config]: ../../Work/transit9/OS.OpenHands.Config
[pcc-aoc-solver-scala]: ../pcc-aoc-solver-scala
[CLAUDE.md]: CLAUDE.md

## How it works

What one automation run does — claim one unit of work via a git branch,
handle it, integrate it, stop:

```mermaid
flowchart TD
    A[Start: fresh clone, reset to origin/main] --> B{".openhands.state exists?"}
    B -- no --> C[aoc-build-state: full reconciliation scan]
    C --> D[claim_next_part.py]
    B -- yes --> D
    D --> E{"unmerged finished-marker<br/>branch found?"}
    E -- yes --> F[integrate_part.py on that branch]
    F --> Z[Stop]
    E -- no --> G{claim a candidate<br/>for the current phase}
    G -- DONE --> Z
    G -- NOTHING_AVAILABLE --> Z
    G -- claimed, kind=year_bootstrap --> R["bootstrap YYYY/ from 0000/<br/>+ add to ci.yml matrix"]
    R --> S["commit 'bootstrap:' marker"]
    S --> N
    G -- claimed, kind=normal_part --> H[gather / solve / submit]
    H --> I{aoc-submit exit code}
    I -- "0 accepted" --> J["commit 'submitted:' marker"]
    I -- "1 wrong answer" --> K[delete claim branch]
    I -- "2 rate limited" --> L[leave claim branch, stop]
    J --> N[integrate_part.py]
    G -- claimed, kind=day25_claim --> O[full-year verification<br/>+ cleanup commit if needed]
    O --> P[claim_day25.py]
    P -- "0 confirmed" --> J
    P -- "1 not complete" --> Q[re-check against fresh main;<br/>retry once or delete claim]
    N --> Z
    K --> Z
    L --> Z
    Q --> Z
```

Which year/phase is "current" — the state a single git repository (`main`'s
`.openhands.state`) moves through, independent of how many runs are
claiming work inside it at once:

```mermaid
stateDiagram-v2
    [*] --> yearBootstrap: new current year,<br/>YYYY/ doesn't exist yet
    [*] --> part1Sweep: new current year,<br/>YYYY/ already exists
    yearBootstrap --> part1Sweep: YYYY/ scaffolded<br/>from 0000/ + added to ci.yml
    part1Sweep --> part1Sweep: claim + solve one day's part1
    part1Sweep --> part2Sweep: every day 1-25 part1 accepted
    part2Sweep --> part2Sweep: claim + solve one day's part2
    part2Sweep --> day25Claim: every day 1-24 part2 accepted
    day25Claim --> day25Claim: verification fix-up, or a<br/>not-yet-landed part2 retry
    day25Claim --> yearDone: year/25/2 accepted
    yearDone --> [*]: next year becomes current
    yearDone --> [*]: 2025 done — DONE
```

See [CLAUDE.md][]'s "parallel claim protocol" section for the branch-naming,
staleness, and crash-recovery details these diagrams gloss over.

## Prerequisites

- The `openhands.tritsch.org` instance already deployed (`pulumi-openhands`),
  with its image toolchain extended to include `git`, `gh`, a JDK, and `sbt`.
- An `openrouter-deepseek-v4-flash` LLM profile already saved on that
  instance (see `pulumi-openhands`'s `scripts/configure-llm.sh`).
- `curl` and `jq` installed locally.
- `GH_TOKEN` — push access to `scala3-aoc`, read access to this repo.
- `AOC_SESSION` — an authenticated adventofcode.com session cookie.

## Apply

```bash
export OPENHANDS_FQDN=openhands.tritsch.org
export OPENHANDS_API_KEY=<the instance's LOCAL_BACKEND_API_KEY>
export GH_TOKEN=<bot PAT>
export AOC_SESSION=<aoc session cookie>
./scripts/apply.sh
```

This pushes, in order: the `aoc-solver` agent profile, all 5 skills
(installed by having the instance `git clone` this repo), the
`aoc-solver-daily` cron automation, and the two secrets above. Safe to
re-run — it only ever creates/updates, never deletes (deleting a file here
does **not** remove it from the live instance).

## First run

Before the schedule takes over, build `scala3-aoc/.openhands.state` once by
asking the `aoc-solver` profile (via a manual conversation, or by
dispatching the `aoc-solver-daily` automation once by hand) to run the
`aoc-build-state` skill. After that, the automation (`*/5 * * * *` UTC, see
`automations/aoc-solver-daily.json`) picks up — each tick claims and solves
one part, with up to `AUTOMATION_MAX_CONCURRENT_RUNS` ticks (see
`pulumi-openhands/src/compute.py`) in flight at once.

## Logs / observability

Conversation history and automation run logs live in the OpenHands Canvas UI
at `https://openhands.tritsch.org`, under the `aoc-solver` profile and the
`aoc-solver-daily` automation respectively.

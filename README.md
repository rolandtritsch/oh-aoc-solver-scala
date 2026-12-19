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

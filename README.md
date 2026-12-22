# oh-aoc-solver-scala

A git-tracked configuration repo for an OpenHands "agent profile" (the
`aoc-solver`) that solves [Advent of Code][] puzzles in Scala inside the
[scala3-aoc][] repository. Several conversations of this profile run
concurrently, each claiming one part at a time via a git-branch
compare-and-swap protocol (no external lock service) — see [CLAUDE.md][]'s
"parallel claim protocol" section for exactly how. The agent profile, skills,
secrets, and daily cron automation definition here are pushed to the live
`oh-aoc-solver-scala.openhands.tritsch.org` backend instance via its REST
API with `scripts/apply.sh`. A sibling repo,
[oh-aoc-solver-scala-automation][], receives an encrypted backup copy of
the live automation via OpenHands' native Git Sync — see this file's
"Automation" section below for why that's a backup, not a place to edit
from. This repo contains no application code or infrastructure of its
own.

Mirrors the shape of [OS.OpenHands.Config][] (a sibling instance's config
repo) and borrows both the state-management and parallel-branch lessons from
the earlier, more elaborate 4-agent [pcc-aoc-solver-scala][] effort — kept
deliberately simpler here: one agent profile, a small handful of skills, and
git itself as the only coordination mechanism between concurrent runs.

[Advent of Code]: https://adventofcode.com
[scala3-aoc]: ../scala3-aoc
[OS.OpenHands.Config]: ../../Work/transit9/OS.OpenHands.Config
[pcc-aoc-solver-scala]: ../pcc-aoc-solver-scala
[oh-aoc-solver-scala-automation]: ../oh-aoc-solver-scala-automation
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
    D --> E{"unmerged 'submitted:'<br/>branch found?"}
    E -- yes --> F[integrate_part.py on that branch]
    F --> Z[Stop]
    E -- no --> G{claim a candidate<br/>for the current phase}
    G -- DONE --> Z
    G -- NOTHING_AVAILABLE --> Z
    G -- claimed, kind=normal_part --> H[gather / solve / submit]
    H --> I{aoc-submit exit code}
    I -- "0 accepted" --> J["commit 'submitted:' marker"]
    I -- "1 wrong answer" --> K[delete claim branch]
    I -- "2 rate limited" --> L[leave claim branch, stop]
    J --> N[integrate_part.py]
    G -- claimed, kind=last_day_claim --> O[full-year verification<br/>+ cleanup commit if needed]
    O --> P[claim_last_day.py]
    P -- "0 confirmed" --> J
    P -- "1 not complete" --> Q[re-check against fresh main;<br/>retry once or delete claim]
    G -- claimed, kind=year_probe_claim --> R[probe_next_year.py]
    R -- "0 published" --> S["bootstrap YYYY/ from 0000/<br/>+ add to ci.yml;<br/>commit 'year_bootstrapped:' marker"]
    R -- "1 not published" --> U["commit 'year_probe: exists=false';<br/>notify Roland (gh issue);<br/>pause automation (state=INACTIVE)"]
    S --> N
    U --> N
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
    [*] --> part1Sweep: earliest known year with<br/>an unaccepted part
    part1Sweep --> part1Sweep: claim + solve one day's part1
    part1Sweep --> part2Sweep: every day's part1 accepted<br/>(day count discovered per year)
    part2Sweep --> part2Sweep: claim + solve one day's part2
    part2Sweep --> lastDayClaim: every day but the last's<br/>part2 accepted
    lastDayClaim --> lastDayClaim: verification fix-up, or a<br/>not-yet-landed retry
    lastDayClaim --> yearDone: year/lastday/2 accepted
    yearDone --> part1Sweep: next year already known<br/>(bootstrapped earlier)
    yearDone --> yearProbeClaim: every known year done
    yearProbeClaim --> part1Sweep: year+1 published —<br/>bootstrapped from 0000/
    yearProbeClaim --> [*]: year+1 not published —<br/>Roland notified, automation paused
```

See [CLAUDE.md][]'s "parallel claim protocol" section for the branch-naming,
staleness, and crash-recovery details these diagrams gloss over.

## Prerequisites

- The `oh-aoc-solver-scala.openhands.tritsch.org` backend instance already
  deployed (`pulumi-openhands`), with its image toolchain extended to
  include `git`, `gh`, a JDK, and `sbt`. (The shared WebUI itself lives at
  `openhands.tritsch.org`, a separate `webui` stack — see
  `pulumi-openhands`'s README; this repo only ever talks to the backend's
  own REST API, never the WebUI.)
- An `openrouter-deepseek-v4-flash` LLM profile already saved on that
  instance (see `pulumi-openhands`'s `scripts/configure-llm.sh`).
- `curl` and `jq` installed locally.
- `GH_TOKEN` — push access to `scala3-aoc`, read access to this repo.
- `AOC_SESSION` — an authenticated adventofcode.com session cookie.

## Apply

```bash
export OPENHANDS_FQDN=oh-aoc-solver-scala.openhands.tritsch.org
export OPENHANDS_API_KEY=<the instance's LOCAL_BACKEND_API_KEY>
export GH_TOKEN=<bot PAT>
export AOC_SESSION=<aoc session cookie>
./scripts/apply.sh
```

This pushes, in order: the `aoc-solver` agent profile, all 5 skills
(installed by having the instance `git clone` this repo), the
`aoc-solver-daily` automation, the Git Sync connection (if its token/key are
set), and the two secrets above. Safe to re-run — it only ever
creates/updates, never deletes (deleting a file here does **not** remove it
from the live instance).

## Automation

The `aoc-solver-daily` cron automation (`*/15 * * * *` UTC) is defined in
`automations/aoc-solver-daily.json` — plain JSON, the source of truth,
pushed by `apply.sh` the same way as `agent-profiles/`, via
`POST /api/automation/v1/preset/prompt` (create) or
`PATCH /api/automation/v1/{id}` (update). To change the schedule, prompt,
or timeout, edit that file and re-run `apply.sh`.

`apply.sh` separately configures a **Git Sync connection** pointed at the
dedicated [oh-aoc-solver-scala-automation][] repo, via the instance's own
`/api/automation/v1/git-sync/*` REST endpoints — see `git-sync/config.json`
and `scripts/apply.sh`'s "Git Sync" section. This needs `GIT_SYNC_TOKEN`
(falls back to `GH_TOKEN` if unset — needs push access to
[oh-aoc-solver-scala-automation][] specifically, which the bot's own
`GH_TOKEN` may not have) and `GIT_SYNC_ENCRYPTION_KEY` set — see
`secrets/aoc-solver.md`. That connection exists purely so the automation
gets an encrypted off-host backup/version history and is portable to a
rebuilt instance — it is **not** an edit target: what it holds is encrypted
ciphertext, not plain YAML (confirmed by inspecting the actual exported
content; see [oh-aoc-solver-scala-automation][]'s README.md). Editing
`automations/aoc-solver-daily.json` here is the only way to actually change
the automation; Git Sync exports the resulting live state out to the
backup repo on its own interval afterward.

### Troubleshooting: `apply.sh` hangs or every call times out

The instance has no app-level login — access is gated purely by an ALB
security-group IP allowlist (`pulumi-openhands`'s `allowed_cidrs` config).
If your current egress IP isn't on that list, every `curl`/API call in
`apply.sh` just hangs until it times out; there's no helpful error message,
it looks identical to the instance being down. Fix it from
`pulumi-openhands`:

```bash
cd ../pulumi-openhands
curl -s https://ifconfig.me                           # your current public IP
pulumi stack select rolandtritsch/openhands/openhands  # once per checkout
pulumi config get allowed_cidrs
pulumi config set --path allowed_cidrs[<next index>] "<your-ip>/32"
AWS_PROFILE=roland pulumi preview   # should show only `~ aws:ec2:SecurityGroup openhands-alb-sg [diff: ~ingress]`
AWS_PROFILE=roland make up
curl -sf https://oh-aoc-solver-scala.openhands.tritsch.org/health  # confirms you're through
```

This only updates a security-group rule — it takes effect in seconds, no
ECS task replacement needed (unlike an `image_tag` change). Append your IP
rather than replacing the list; the existing entries are other people's (or
your own other networks') access and removing them locks them out. Leaving
an added IP in `allowed_cidrs` afterward is a judgement call, not a
required cleanup step — ask before removing one you didn't add yourself.

## First run

Before the schedule takes over, build `scala3-aoc/.openhands.state` once by
asking the `aoc-solver` profile (via a manual conversation, or by
dispatching the `aoc-solver-daily` automation once by hand) to run the
`aoc-build-state` skill. After that, the automation (`*/15 * * * *` UTC, see
`automations/aoc-solver-daily.json`) picks up — each tick claims and solves
one part, with up to `AUTOMATION_MAX_CONCURRENT_RUNS` ticks (see
`pulumi-openhands/src/compute.py`) in flight at once.

## Logs / observability

Conversation history and automation run logs live in the OpenHands Canvas UI
at `https://openhands.tritsch.org`, under the `aoc-solver` profile and the
`aoc-solver-daily` automation respectively.

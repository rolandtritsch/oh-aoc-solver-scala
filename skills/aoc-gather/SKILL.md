---
name: aoc-gather
description: Fetch the official AoC puzzle statement, personal input, and (if already accepted) the confirmed answer for one year/day, caching them into the scala3-aoc repo.
triggers:
  - aoc-gather
  - gather puzzle
---

Fetches official material only — never read or search for another author's
solution, editorial, or walkthrough for this puzzle.

Run from the root of the `scala3-aoc` checkout. `AOC_SESSION` is injected as
a profile secret (don't ask the user for it) but **only as an unexported
shell variable** — `export AOC_SESSION` first, or a child process like
`python3` won't see it even though `echo "$AOC_SESSION"` would.
`invoke_skill`'s response includes this skill's on-disk directory — use that
path to locate `scripts/fetch.py`:

```bash
export AOC_SESSION
python3 <this-skill's-directory>/scripts/fetch.py --year 2018 --day 22
```

This writes, idempotently (safe to re-run):
- `<year>/problems/Day<NN>Problem.txt` — the puzzle statement. Part 2's text
  only appears on the site after part 1 is accepted, so re-running this after
  a part-1 acceptance appends part 2's section.
- `<year>/src/main/resources/inputs/Day<NN>.txt` — your personal input,
  matching the existing convention in `scala3-aoc/AGENTS.md`.
- `<year>/problems/Day<NN>Answer.txt` — if the site already shows a confirmed
  answer for this day (i.e. it was accepted on a previous run, before
  `.openhands.state` existed or was lost), the script caches it here as
  `part1=...`/`part2=...`. This is what `aoc-submit` checks before ever
  submitting, so it never double-submits.

Do not hand-edit these files if the script produced them — re-run the script
instead so the cache stays trustworthy.

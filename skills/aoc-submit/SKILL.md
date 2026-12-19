---
name: aoc-submit
description: Submit an AoC answer, or — if this part was already accepted on a previous run — compare instead of submitting again.
triggers:
  - aoc-submit
  - submit answer
---

Run from the root of the `scala3-aoc` checkout. `AOC_SESSION` is only needed
for an actual submission (not for the compare-against-cache path) — `export
AOC_SESSION` first if you haven't already this run; it's injected as an
unexported shell variable, invisible to `python3` otherwise. Use the skill
directory from `invoke_skill`'s response to locate `scripts/submit.py`:

```bash
export AOC_SESSION
python3 <this-skill's-directory>/scripts/submit.py --year 2018 --day 22 --part 1 --answer 42
```

The script **always checks `<year>/problems/Day<NN>Answer.txt` first** (run
`aoc-gather` beforehand so that cache is populated if this part might already
be accepted). If a confirmed answer is already on record there, it compares
your `--answer` against it and exits — it never POSTs a second time. Only
when nothing is cached does it actually submit to adventofcode.com.

Exit codes: `0` = accepted or matched a confirmed answer; `1` = wrong
answer, or didn't match; `2` = rate-limited by the site (stop — do not retry
in a loop within this run); `3` = the site says this part is already
complete but nothing was cached locally — run `aoc-gather` again, then retry
with `--compare-only`.

Record the outcome in `scala3-aoc/.openhands.state` yourself after this
returns (see `aoc-workflow`) — this script only touches
`problems/Day<NN>Answer.txt`, not the state file.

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

## Day 25 part 2: `scripts/claim_day25.py`

Day 25 has no second puzzle — but its day page shows a real HTML form
(`<form method="post" action="25/answer">`, hidden `level=2`/`answer=0`,
e.g. labeled "[Turn It Off and On Again]") that the site itself invites you
to submit once you hold the other 49 stars for that year. Whether the star
is actually *granted* by this submission or purely auto-awarded the instant
you reach 49 is genuinely unverified — a browser click leaves no trace
either way, so don't assume; submit the same POST the site's own form sends:

```bash
export AOC_SESSION
python3 <this-skill's-directory>/scripts/claim_day25.py --year 2018
```

Confirmed by live testing: a successful response is a year-completion page
("Congratulations! You've finished every puzzle..."), not the day page's
ordinary "Both parts of this puzzle are complete" banner — the script checks
for both. Exit `0` = confirmed; exit `1` = not complete (you're missing a
star elsewhere that year — a real problem, not a transient failure); exit
`2` = `AOC_SESSION` unset. Called from `aoc-workflow` immediately after
`<year>/25/1` is accepted — see that skill for how the result is recorded.

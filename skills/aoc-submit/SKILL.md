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

On exit `0`, commit a `submitted:` marker on your claim branch and push it
(see `aoc-workflow` step 3) — don't touch `.openhands.state` yourself.
That file is only ever written by `integrate_part.py` against the freshest
`origin/main`, never on a claim branch, so concurrent runs solving
different parts can never clobber each other's state entries. This script
itself only ever touches `problems/Day<NN>Answer.txt`.

## Last day's part 2: `scripts/claim_last_day.py`

The year's last day (normally day 25, but shorter for some years — e.g.
2025, which only published 12 days) has no second puzzle — but its day page
shows a real HTML form (`<form method="post" action="<day>/answer">`,
hidden `level=2`/`answer=0`, e.g. labeled "[Turn It Off and On Again]") that
the site itself invites you to submit once you hold every other star for
that year. **This submission is required** — confirmed by the user (for a
normal 25-day year): the final star does not auto-grant once you hold the
others, you must actually submit this form:

```bash
export AOC_SESSION
python3 <this-skill's-directory>/scripts/claim_last_day.py --year 2018 --day 25
```

**CAUTION — unverified for short years**: the behavior below was confirmed
by live testing against normal 25-day years only. Whether a short year's
actual last day exposes the same form at all is unconfirmed — treat an
unexpected response as a hard stop to investigate, not a bug to work
around, the first time this runs against one.

Confirmed by live testing (25-day years): a successful response is a
year-completion page ("Congratulations! You've finished every puzzle..."),
not the day page's ordinary "Both parts of this puzzle are complete"
banner — the script checks for both. Exit `0` = confirmed; exit `1` = not
complete (either you're genuinely missing a star elsewhere that year, or —
under concurrent execution — another run's integration simply hasn't
landed on `main` yet, see `aoc-workflow`'s step 4 for how to tell the two
apart); exit `2` = `AOC_SESSION` unset.

`aoc-workflow` only ever reaches this script once `claim_next_part.py`
reports `kind=last_day_claim` — which itself is only offered once every
other part of the year shows accepted in `origin/main`, and is claimed via
the same git-branch compare-and-swap as any other part, so two concurrent
runs can't both POST this form for the same year. See `aoc-workflow`'s
step 4 for how the result is recorded.

---
name: aoc-build-state
description: Rebuild scala3-aoc/.openhands.state from scratch by scanning existing code and the live AoC site. Run once, or whenever state is missing/lost.
triggers:
  - aoc-build-state
  - rebuild state
---

Only needed when `scala3-aoc/.openhands.state` doesn't exist yet. Run from
the root of the `scala3-aoc` checkout:

```bash
export AOC_SESSION   # exports the already-set shell variable; see aoc-workflow's note on why this matters
python3 <this-skill's-directory>/scripts/build_state.py
```

**Verify the output is non-trivial.** If `scala3-aoc` already has solved
years, `wrote .openhands.state: 0 accepted parts recorded` is a red flag,
not a clean slate — it almost always means `AOC_SESSION` wasn't actually
exported into this process's environment (a plain unexported shell
variable is invisible to `python3`, even though `echo "$AOC_SESSION"` would
show it). Check with `python3 -c "import os; print(bool(os.environ.get('AOC_SESSION')))"`
before trusting a near-zero result.

This walks every year from 2015 through whatever `YYYY/` directories
actually exist in the checkout (not a fixed end year — the loop just stops
once a year's directory is missing, bounded by today's year + 1 as a
generous ceiling) and, for each year, each day/part:
- checks `<year>/problems/Day<NN>Answer.txt` for an already-cached confirmed
  answer;
- if nothing is cached but Scala code for that part already exists, makes
  **one** live request per day (not per part) to adventofcode.com to see if
  it's already accepted there, caching any confirmed answer it finds (with a
  1-second pause between requests — don't remove that, AoC asks automated
  clients to be polite);
- records only **accepted** parts into `.openhands.state`. A part with no
  entry simply hasn't been accepted yet — this matches
  `scala3-aoc`'s older (and unrelated) `.aoc/progress.json` convention of
  never trusting a stale "in progress" label.

Each year's day-count is also discovered, not assumed to be 25: **one**
extra targeted live request per year (beyond the per-day requests above)
checks whether the day after the highest touched day actually exists,
recording a shorter count in `.openhands.state`'s `years.<year>.day_count`
if it 404s (e.g. 2025, which only published 12 days). This only fires when
`AOC_SESSION` is set and the year hasn't already touched day 25.

This does **not** run `sbt test` against every existing day — that would be
slow and isn't needed to answer "what's the next unsolved part." It only
needs filesystem + cached-answer + (for ambiguous days) one page fetch.

After this finishes, commit `scala3-aoc/.openhands.state` and any newly
written `Day<NN>Answer.txt` files, then hand off to `aoc-workflow` to
continue normally.

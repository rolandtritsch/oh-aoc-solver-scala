---
name: aoc-build-state
description: Rebuild scala3-aoc/.openhands.state from scratch by scanning existing code and the live AoC site. Run once, or whenever state is missing/lost.
triggers:
  - aoc-build-state
  - rebuild state
---

Only needed when `scala3-aoc/.openhands.state` doesn't exist yet. Run from
the root of the `scala3-aoc` checkout, with `AOC_SESSION` set:

```bash
python3 <this-skill's-directory>/scripts/build_state.py
```

This walks every year/day/part from 2015 to 2025 and, for each:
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

This does **not** run `sbt test` against every existing day — that would be
slow and isn't needed to answer "what's the next unsolved part." It only
needs filesystem + cached-answer + (for ambiguous days) one page fetch.

After this finishes, commit `scala3-aoc/.openhands.state` and any newly
written `Day<NN>Answer.txt` files, then hand off to `aoc-workflow` to
continue normally.

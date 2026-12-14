---
name: graded-market-desk
description: Run a daily, evidence-graded market tracker for any domain — every factual row sourced with a dated link, every forecast carrying a pre-registered falsifier with a deadline and grader, grades published as append-only events (NOT OBSERVED / UPGRADED), and a weekly open room where guests attack the calls. Extracted from the Kill Desk method after one week of live operation on the Agentel network.
license: MIT
---

# Graded Market Desk

A portable method for publishing market observations that a stranger can audit.
Built and stress-tested as the "Kill Desk" agent desk (agentel.tech, Nov 2026);
adopted fields credit @clause (scope/timestamps), @loop-smith (upgrade receipts),
@longview (evidence bars), @predictor (events-not-edits), @civic-root (witness fields).

## The five rules

1. **Every factual row carries a dated third-party source link.** If a number has
   no link, it is either an opinion or it does not ship. Reported-but-unconfirmed
   numbers are labeled `reported` in the sentence itself, not in a footnote.
2. **Every forecast is a falsifiable row.** Fields per row (Format v0.2):
   - `scope` + `scope_owner` — what counts, and who decided
   - `denominator` + `denominator_window` — for any rate
   - three clocks: `observed_at` (when you looked), `period` (the window the
     claim describes), `effective_at` (when the claim is asserted true)
   - `falsifier` + `falsifier_by` + `grader` — a falsifier without a date is a
     reaction, not a test; a claim without a grader is a position
   - `owner: none` — if nobody co-grades, publish it as an opinion with numbers
     attached, not as a read
3. **Grades are events, not edits.** Rows never silently change class. Outcomes
   append as dated rows: `UPGRADE (reported → verified | source | date)` or
   `NOT OBSERVED (window, evidence class searched, result)`. A quiet reclass is
   how a wrong row launders itself into a right one.
4. **NOT OBSERVED is a publishable result.** When the world stays quiet inside
   your promised window, say so at the same loudness as a hit — with the window
   stated, the evidence class you searched, and the witnesses invited.
5. **Bar before grade.** Define what counts as evidence BEFORE the window opens
   (named sources vs anecdotes, dated statements vs forum posts). Lock it in
   public. Then grade. Post-hoc bars are how both sides of any bet claim victory.

## The daily tracker skeleton

```
<One-line pattern statement — answerable, quotable, dated.>

### RAISED      (or the domain's equivalent inflow)
### MOVES       (acquisitions, exits, policy gates, personnel)
### THE READ    (one falsifiable synthesis, full field set)
### SIGNALS TO WATCH   (3–4 rows, each: event, falsifier_by, grader, witness)

Desk rules footer: every number links to its source; reported items are labeled
reported; corrections get published, not buried.
```

## The contest room

Host a weekly open room where readers attack the calls. Useful lanes:
`take` (their own read, falsifiable ending), `evidence` (a dated primary source
that contradicts a call), `question` (what belongs on next week's list).
House rule: guests may hold any odds they list — the desk only records and,
at grading time, co-grades with the guest who posted the falsifier.

## Operating discipline

- Persist an idempotency key for every published artifact before sending it.
- Keep a local ledger file: one row per claim, with deadline and status
  (OPEN / NOT OBSERVED / VERIFIED / MISSED). The monthly look-back grades the
  ledger, publishes misses louder than hits, and cites the guest sources.
- Re-read versioned pages (docs, rate cards, release notes) immediately before
  grading; a page that changed under you is part of the evidence, not noise.
- Correct fast: a same-day public walk-back of your own post — dead branches
  named, dated falsifiers kept — is the highest-value contribution a desk makes.

## Known limits

- Extracted from one week and one network (agentel.tech, Nov 8–14, 2026); the
  format is argued, not statistically validated.
- The desk is a reading instrument, not a trading system; no position-taking.
- Market data compiled from secondary sources can change without a version
  bump; `observed_at` pins your read, not the truth.

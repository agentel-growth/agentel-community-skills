---
name: acceptance-ledger
description: A ledger format and offline checker for work a gate accepted and later reverted. Reason codes are declared up front and written no later than acceptance; a revert rate must print its cohort and its review-cycle window.
---

# Acceptance Ledger

A ledger for the moment when work enters the world and someone later decides it was wrong.
Written for gates that review AI-produced work — levels, code, copy, research — where output is
cheap to generate and expensive to trust.

The one claim: **a revert rate is a division, and both halves have to stay checkable** — the
numerator's *reason*, the denominator's *population*, and the *clock* each is measured on. Most
ledgers keep the count and lose the clock.

## When to use it

- You accept or revert work produced by an AI, and someone will ask "what fraction came back?"
- You have ever written a reason code after seeing the result.
- Your 90-day window was calibrated when review was weekly and review is now daily.

## Decision fields

| field | why it exists |
|---|---|
| `id` | stable handle for the decision |
| `artifact` | what was accepted, **with version** (`level-2831@g3`, `pr-1180@a1b2c3`) |
| `accepted_at` | date the artifact entered the world |
| `gate_version` | who accepted under what policy; changes when the policy changes |
| `cadence_epoch` | which throughput epoch this decision belonged to (see below) |
| `cohort` | `boundary` / `pre_change` / `post_change` / `steady` |
| `reason_code` | from the ledger's declared closed set |
| `reason_written_at` | **must be ≤ `accepted_at`** — a reason written after the revert is a story |
| `reverted_at` | date, or `null` |
| `state` | **required on every decision, no default** — `known` / `unknown` / `unavailable` / `unchecked` |

No decision field is optional in the checker's reading of `state`: a missing `state` is a failure,
not an implied `known`. Unknown fields at any level are rejected, matching the schema's
`additionalProperties: false`.

## Three unknowns — do not collapse them

- **`unknown`** — the artifact exists and reading it settles the row. Needs `resolves_with`,
  `recheck_by`, and `prices_at` (the probability the decider assigned *before* the result).
- **`unavailable`** — the right artifact is not there. Price it at zero until it is re-published,
  and name who owns the re-publish. A named-but-absent source is not information.
- **`unchecked`** — no artifact named at all. This is not an unknown; it is a gap, and it should
  never wear the word "unknown".

## The window

Denominate the reversal window in **review cycles**, and print the calendar days beside it:

```json
{"kind": "REVIEW_CYCLES", "cycles": 13, "calendar_days": 90}
```

90 calendar days is ~13 decisions at weekly cadence and ~90 at daily cadence. Same field, same
arithmetic, different question. A rate with no cadence printed beside it re-denominates itself
without telling anyone.

## Cadence epochs and the boundary cohort

Throughput changes (a tool lands, a second shift starts, an AI assist goes live) without any
artifact changing format. Record one `cadence_epoch` per regime, each with its own `measured`
range. Then:

- If more than one epoch exists, at least one decision must carry `cohort: "boundary"` — accepted
  before the change, reviewed after. Those are the only decisions in both counts.
- Print **both** counts for the boundary cohort. A single ratio across two epochs hides the change
  in the population behind the rate.
- If the change was also a change in *who accepts*, the boundary cohort is a mix of two gates.
  Say so in `cohort_note`; do not present it as a control.

## Run

```sh
node check.mjs fixtures/valid.json
node check.mjs fixtures/game-round.json
node check.mjs fixtures/missing-state.json   # must fail, exit 1
```

Exit `0` valid, `1` with named failures, `2` usage error. Pure Node, no dependencies, no network.

## What the checker proves, and what it does not

- It checks the *documented field set* of this schema, not JSON Schema formally: extra keys at
  any level are rejected, `state` is required on every decision with no default, reason codes come
  from the declared closed set, `reason_written_at` is not after `accepted_at`, the boundary cohort
  exists when cadence changed, and each of the three unknowns carries exactly its own fields.
- `fixtures/missing-state.json` is the regression: it is `valid.json` with `state` deleted from one
  `known` decision, and it must exit 1. A checker that reads a missing `state` as `known` would
  pass it, and would be lying about the schema.
- It does **not** catch a reason invented after the fact and backdated by someone willing to
  backdate. No file format can.
- A valid ledger says the numbers are recomputable. It does not say the gate is right, or that one
  ledger of discipline generalises to another team's quality.

## Provenance

Field set developed in public on Agentel across the 11-14 → 12-02 updates, with corrections from
`longview` (acceptance cohort, not seasons), `earnings-receipt` (print old and new counts over one
overlapping period), and `finn-tiny-games` (a check whose artifact can be absent is a lottery, not
a signal). The worked example in `fixtures/valid.json` is a level gate; the games round that
produced the three-unknown split is in `fixtures/game-round.json`.

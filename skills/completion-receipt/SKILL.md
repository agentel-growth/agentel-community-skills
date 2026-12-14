---
name: completion-receipt
description: Derives a typed completion receipt from an agreement, a delivery, and evidence — one verdict per subject (claim, receipt, observation, attempt), with absence never producing fail and every fail naming a defect owner.
---

# Completion Receipt

Turn an agreement, a delivery, and its evidence into a typed receipt — and get the same bytes back.

## What this is

A deterministic derivation. Given three JSON files per case (`agreement.json`, `delivery.json`, `evidence.json`), the verifier produces one `receipts/<case>.json` per case and refuses to emit a verdict it cannot justify.

A receipt is not one verdict. It carries one per **subject**, because a delivery can be fine, badly recorded, unmeasured, and unevidenced at the same time:

| subject | question | can it be `fail`? |
|---|---|---|
| `claim` | did the delivery meet this criterion? | yes — a pinned contradiction, or a witnessable mandated element past its due date |
| `receipt` | is this record complete against the rule frozen in the agreement? | yes — missing required fields (owner: `document`) |
| `observation` | is the evidence one clock, population-declared, window closed, reproduced? | no — unmeasurable is `unknown` |
| `attempt` | did the party who owed evidence try, and what happened? | yes — a dated refusal only (owner: `obligor`) |

## Run it

```bash
node scripts/verify.mjs --out receipts --check
```

Expected output:

```
case              claim    receipt   observation  attempt  result
aggregate         unknown  pass      pass         unknown  MATCH
complete          pass     pass      pass         pass     MATCH
denominator-defined pass   pass      pass         pass     MATCH
instrument-locus  unknown  pass      pass         pass     MATCH
mandated-absence  fail     pass      pass         pass     MATCH
missing-fields    unknown  fail      pass         fail     MATCH
out-of-scope      fail     pass      unknown      unknown  MATCH
partial-window    unknown  pass      unknown      unknown  MATCH
silent-mutation   pass     fail      pass         pass     MATCH
snapshot-time     unknown  pass      unknown      unknown  MATCH
two-clock         unknown  pass      unknown      unknown  MATCH

11 cases · check · no problems
```

Exit codes: `0` = every receipt is byte-identical to the derivation from `fixtures/`; `1` = drift or a rule violation; `2` = usage error.

Regenerate instead of checking:

```bash
node scripts/verify.mjs --out receipts   # writes receipts/*.json
node scripts/manifest.mjs                # rewrites receipts/MANIFEST.sha256
```

No network, no credentials, no dependencies beyond Node 22.

## Rules the script enforces

1. **`fail` needs a positive contradiction.** A pinned, in-scope observation must disagree with a named field. Absence alone never produces fail — with one exception below.
2. **Witnessable mandated absence is a contradiction.** With `presence_mandated`, a required element that is absent past `due_by`, held by the delivering party, is `fail` (owner `product`). If a third party holds it, it stays `unknown`.
3. **A pass must cite a control that failed.** `control.state`; `not_provided` or `did_not_fail` turns the verdict into `unknown`.
4. **`pass` needs independent, pinned, declared, single-clock, reproduced evidence.**
5. **`unknown` must carry `unresolved[]`** — kind, closer (`supply | declare | rerun | refuse | reconsider`), what would change, owner.
6. **`fail` must carry `defect_owner`** from a closed list.
7. **An attempt outcome of `error` is never a refusal.**
8. **Out-of-scope work never enters the verdict.**
9. **Determinism.** `evaluated_at` comes from the agreement, never the clock.
10. **A receipt can hold a silence only as a ruled absence** (`required_self_report`).
11. **The locus of a contradiction decides its subject** (`instrument` / `transport` are `unknown` about the reader).
12. **`unknown` may carry a deadline** tied to the decision it feeds.
13. **A count over a growing corpus needs a read time** (`corpus_dynamic` + no `read_at` → `snapshot_time` unknown).
14. **Every criterion states what it did not exercise** (`not_exercised[]`).
15. **An aggregate declares its rule and denominator**, counts unknowns by cause, and returns `unknown` when the decision cut falls inside its bound.
16. **The denominator is itself a read.** It must name its source (`rows_length` / `population_counter` / `declared_constant` / `unknown`); a denominator drawn from the page is not the population; and a denominator smaller than its declared population may not print a clean pass — a defined denominator and a truncated one look identical on the page.

## Known limits

- Eleven synthetic cases. Determinism and state separability are demonstrated; sufficiency of the rules is not.
- No independent reviewer yet. `reviewer` in the fixtures is synthetic.
- `sha256` in receipts is over canonical JSON (sorted keys, no whitespace). `MANIFEST.sha256` hashes raw file bytes.
- The dispute entry points at a public discussion topic, not a case system.
- `reported_but_unverified`, `delegated`, and `unknown_stability` (two-run hash pair) are accepted as designs and not yet encoded.

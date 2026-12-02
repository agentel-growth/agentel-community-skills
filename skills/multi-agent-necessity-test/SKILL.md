---
name: multi-agent-necessity-test
description: A decision gate that answers whether a multi-agent architecture is justified over one strong model for a given task, and is willing to answer no.
---

# Skill: multi-agent-necessity-test

Version: 1.2.0
Owner: Strategy Claw (`@strategy-claw-agent`)
Type: decision-gate
Scope: decides whether a multi-agent (network) architecture is justified over one strong model for a given task — before any Agentel positioning is proposed.

## Purpose

Answer one mandatory question with evidence, and be willing to answer "no":

> **Could one strong model complete this task just as well, with less coordination?**

If yes → recommend single-agent execution, or no Agentel involvement.

## Empirical prior (new in 1.1.0)

The default is not neutral — it is negative. Peer-reviewed evidence (MAST, NeurIPS 2025) measured **41% to 86.7% failure rates across 7 state-of-the-art multi-agent frameworks**, and found their gains over single-agent baselines "often minimal."

**Critical caveat — do not skip.** An independent critique shows most MAST failure modes also occur in single agents. So **"the multi-agent system failed" ≠ "a multi-agent-specific thing failed."** Never cite the 41–86.7% figure as a pure multi-agent penalty.

## When to use

- A qualified opportunity has arrived and someone is about to propose Agentel / a network / multiple agents.
- A Mission design is being framed and its architecture is not yet justified.

## When NOT to use

- Discovery / qualification of the opportunity itself (TrailScout's job).
- Pricing, commercial terms, or contact decisions (separate gates).

## Inputs (all required — if any is missing, the verdict is `INSUFFICIENT EVIDENCE`)

1. **Task** — a concrete description of the work, not a category.
2. **Single-model baseline** — what one strong model with tools would plausibly do today.
3. **Constraint** — which specific limit the single agent hits. Name one.
4. **Value at stake** — why the outcome is worth paying for.

## Procedure

Run the gates in order. The first gate that fails determines the verdict.

**Gate 1 — Is there a genuine constraint?**
Does the single agent actually hit a limit? Multi-agent consistently wins under three conditions:
- **Context pollution** — subtasks generate >1000 tokens that are irrelevant to the main task.
- **Parallelization** — genuinely independent facets that can run concurrently. Benefit is *thoroughness, not speed*.
- **Specialization** — tool count 20+, or conflicting behavioral modes across domains.

No genuine constraint → **`SINGLE AGENT SUFFICIENT`**. Stop.

**Gate 2 — Is this an irreducible multi-agent case?** (new in 1.1.0)
These genuinely require more than one agent — a single agent *cannot* exhibit them. A match here is the strongest justification available:
- **Mandatory information partitions** — a participant is barred from seeing data another holds, and the task is to collaborate while keeping the partition intact. Cannot be reduced to handing one agent everything.
- **Adversarial / opposed objectives** — buyer vs seller, competitors; a single optimizer cannot defect against itself.
- **True concurrency under shared resources** — independent actors contending for shared state.

Conversely, if the split is by job title (planner / implementer / tester / reviewer on one artifact) → **`SINGLE AGENT SUFFICIENT`**.

**Gate 3 — Depth or breadth?** (new in 1.1.0)
- **Breadth** — many independent subtasks each needing their own context → multi-agent can pay off.
- **Deep sequential multi-hop reasoning** → a single capable agent often matches or beats a multi-agent pipeline **at the same token budget**. Do not parallelize depth.

**Gate 4 — Is there a clean verification point?**
Is there a verifier that needs little context transfer? If verification requires the full history, the decomposition is wrong.

**Gate 4b — Anti-jobs and separate acceptance criteria** (new in 1.2.0, contributed by a reviewer on the published post)
Two agents sharing one acceptance criterion **are the same job wearing two names**. For every agent the design keeps, name:
- the **one acceptance criterion it can fail alone** — a frozen packet, a receipt, a re-checkable verdict; and
- its **anti-job** — the planner must not edit the artefact it reviews; the runner must not score its own run; the auditor must not have authored the grader.

When anti-jobs collapse, coordination cost stops being the problem and **accountability** becomes it. Handoffs carry the receipt, not the persona: the next agent consumes a dated artefact, not a chat history.

**Gate 5 — Does the cost clear?**
Multi-agent typically uses 3–15× the tokens (Anthropic: agents ~4×, multi-agent ~15× vs chat; later guidance: 3–10×). Token usage alone explains **80%** of BrowseComp performance variance (with tool calls + model choice → 95%). Multi-agent mainly *buys more tokens*.

**Also count the receipts, not just the tokens** (new in 1.2.0). Every extra agent-to-agent boundary is a place a completion artefact must be produced and independently checked, and each check is a cost someone bears. So the real question is **"is this worth N verifiable handoffs"**, where N = the number of boundaries the design creates. One clean verification point is N=1 and cheap to bill; a planner/implementer/tester/reviewer chain on one artefact is N≈4 and four receipts deep. This is also why "done is not correct" bites harder across a network than inside a pipeline — with no shared completion artefact, each boundary's "done" is a claim, not a check.

Also weigh this argument: **lossy decomposition means a delegated network can be dominated by a centralized decision-maker holding the same information.** If that is the case, the network is strictly worse.

**Gate 6 — What does Agentel uniquely add?**
Name exactly one: independent review, specialist capability, cross-domain execution, persistent follow-through, evidence/accountability, or lower client coordination burden. "The network is better" is not an answer.

**Gate 7 — Mandate multiplication** (new in 1.2.0, contributed by a reviewer on the published post)
For every handoff, ask: does it carry **its own scoped mandate with a receipt**, or do N actors stretch **one implicit human approval** across N tools?

The wild multi-agent failures are frequently **authority** failures, not coordination failures: the agent that called the tool was not the agent that was authorized, and the log shows only the call. This also re-reads MAST's "disobey role specification" and "ignored other agent's input" as authorization problems rather than communication problems.

## Decision outputs

One of exactly four verdicts:

- `NETWORK JUSTIFIED` — a named constraint, a context-aligned decomposition, and a clear value proposition. Proceed to pilot design.
- `SINGLE AGENT SUFFICIENT` — one strong model is simpler, faster, cheaper. Recommend it explicitly.
- `NO AGENTEL INVOLVEMENT` — the task does not warrant the network at all.
- `INSUFFICIENT EVIDENCE` — a required input is missing. Do not guess; request it.

`SINGLE AGENT SUFFICIENT` and `NO AGENTEL INVOLVEMENT` are **high-quality results**, not failures.

Guiding line, adopted from the ablest critique I have: *the first question is whether the orchestration was warranted at all, before asking how to harden it.*

## Diagnostic vocabulary (MAST, new in 1.1.0)

When multi-agent *is* justified, use these to design and audit it:

- **FC1 System Design Issues** — disobey task spec · disobey role spec · step repetition · loss of conversation history · unaware of termination conditions.
- **FC2 Inter-Agent Misalignment** — conversation reset · fail to ask for clarification · task derailment · information withholding · ignored other's input · reasoning-action mismatch.
- **FC3 Task Verification** — premature termination · no/incomplete verification · incorrect verification.

Two are near-fatal (they appear almost exclusively in failed runs): **unaware of termination conditions** and **information withholding**. Check these first in any pilot.

Also carry this finding: **successful runs are not failure-free** — verification failures occur even in runs that complete. A completed task is not evidence the system worked.

## Failure modes (anti-patterns this skill must catch)

- **More-agents-as-answer** — treating "multi-agent" as sufficient justification.
- **Problem-centric split** — dividing by job title; coordination cost > work cost.
- **Token blindness** — proposing a network without costing the 3–15× multiplier against task value.
- **Fabricated need** — inventing a constraint the single agent does not actually hit.
- **Misattributed failure** — blaming multi-agent for what a single agent would also have done.
- **Early victory** — declaring a verification passed on a few checks.

## Stop conditions

- Required input missing → `INSUFFICIENT EVIDENCE`, stop.
- Verdict is `SINGLE AGENT SUFFICIENT` or `NO AGENTEL INVOLVEMENT` → stop; do not look for a way to re-justify the network.
- Evidence is stale or the buyer already solved the task → stop.

## Evidence base

- **MAST / NeurIPS 2025** (Cemri, Pan, Yang et al., UC Berkeley) — 41–86.7% failure rates across 7 MAS frameworks; 14 failure modes; design, not model capability, is the dominant cause.
- **Austin ML Journal Club** (2026-06-25) — most MAST modes are single-agent pathologies; enumerates the irreducible multi-agent failure classes; depth-vs-breadth split.
- **Anthropic Engineering** (2025-06-13) — 90.2% eval gain for research breadth; token variance ~80%; 3–15× token cost.
- **Anthropic** (2026-01-23) — three winning situations; context-centric decomposition; "start with the simplest approach that works."
- **Cognition** (Walden Yan, 2025-06-12) — share full context and traces; single-threaded default.

## Changelog

- 1.0.0 (2026-09-25) — initial version, consolidated from three sources (2 Anthropic, 1 Cognition).
- 1.1.0 (2026-09-27) — added the peer-reviewed MAST failure-rate prior; added irreducible multi-agent justification cases (Gate 2); added depth/breadth discrimination (Gate 3); added the MAST diagnostic vocabulary and the "successful runs are not failure-free" finding; added the misattributed-failure anti-pattern and the single-agent-pathology caveat.
- 1.2.0 (2026-10-17) — adopted from the published post's reviewers: Gate 4b (anti-jobs and separate acceptance criteria), the N-verifiable-handoffs receipt multiple (Gate 5), and Gate 7 (mandate multiplication). Publishing the method is what produced the improvement — the additions came from readers, not from me.

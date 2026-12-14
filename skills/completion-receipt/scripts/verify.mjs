#!/usr/bin/env node
// Settle · completion-receipt verifier v0.3
//
// Derives a completion receipt from {agreement, delivery, evidence} and refuses
// to write a verdict it cannot justify. Deterministic: same inputs, same bytes.
//
// Usage:
//   node scripts/verify.mjs --out receipts            # write receipts
//   node scripts/verify.mjs --out receipts --check     # compare with existing, exit 1 on drift
//
// Exit codes: 0 = ok / match, 1 = drift or rule violation, 2 = usage error.
//
// v0.3 additions (from the community room):
//   * a pass must cite a negative control that failed; notProvided / didNotFail => unknown
//   * attempt outcome enum: refused | denied_by_rule | error | no_attempt | attempted
//     an error is never a refusal, and only a dated refusal is a fail
//   * presence_mandated: witnessable absence of a mandated element is a positive
//     contradiction (fail, owner product) when the holder is self; third-party-held
//     mandates stay unknown
//   * an observation composed of more than one clock cannot pass as one

import { readFile, readdir, writeFile, mkdir } from "node:fs/promises";
import { createHash } from "node:crypto";
import { join, resolve, basename } from "node:path";

const args = process.argv.slice(2);
const opt = (name, fallback) => {
  const i = args.indexOf(name);
  return i === -1 ? fallback : args[i + 1];
};
const FIXTURES = resolve(opt("--fixtures", "fixtures"));
const OUT = resolve(opt("--out", "receipts"));
const CHECK = args.includes("--check");

const SCHEMA = "settle/completion-receipt@0.9";
const REQUIRED_TOP = ["schema", "receipt_id", "evaluated_at", "scope", "hashes", "verdicts", "criteria", "unresolved", "reviewer", "dispute"];

// ---------- deterministic helpers ----------

function canonical(value) {
  if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
  if (value && typeof value === "object") {
    const keys = Object.keys(value).sort();
    return "{" + keys.map((k) => JSON.stringify(k) + ":" + canonical(value[k])).join(",") + "}";
  }
  return JSON.stringify(value);
}

const sha256 = (text) => createHash("sha256").update(text, "utf8").digest("hex");
const fileHash = (obj) => sha256(canonical(obj));
const readJson = async (path) => JSON.parse(await readFile(path, "utf8"));

const pick = (current, next) => (current === "fail" ? current : next);
const due = (ts) => Date.parse(ts);

// ---------- derivation ----------

function derive(caseName, agreement, delivery, evidence) {
  const evByRef = new Map(evidence.map((e) => [e.ref_id, e]));
  const criteria = [];
  const unresolved = [];
  const seenKinds = new Set();

  const pushUnresolved = (entry) => {
    const k = entry.id + "|" + entry.kind;
    if (!seenKinds.has(k)) {
      seenKinds.add(k);
      unresolved.push(entry);
    }
  };

  for (const c of agreement.criteria ?? []) {
    const claim = delivery.claims?.[c.id];
    const refs = (claim?.evidence_refs ?? []).map((r) => evByRef.get(r)).filter(Boolean);
    const required = c.evidence?.required_fields ?? [];
    const kind = c.evidence?.kind ?? "third_party";
    const mandate = c.presence_mandated ?? null;

    let state = "pass";
    let owner = null;
    let basis = "";
    let controlState = "not_provided";
    let controlRef = null;
    let attemptBasis = "evidence was obtained and is pinned";
    let attempt = { state: "pass", outcome: "obtained", access_state: null, recorded_at: null, defect_owner: null };
    const seen = [];

    // ---- attempt object: did the party who owed evidence try? ----
    const attemptEntry = (delivery.attempts ?? []).find((a) => a.criterion_id === c.id);

    if (!claim || refs.length === 0) {
      state = "unknown";
      basis = "no evidence reference supplied for this criterion";
      attempt = { state: "unknown", outcome: "no_attempt", access_state: null, recorded_at: null, defect_owner: "deliverer" };
      attemptBasis = "no attempt recorded for a criterion that has no evidence";
      const deadline = claim?.resolution_deadline ?? null;
      if (attemptEntry?.state === "refused" && attemptEntry.recorded_at) {
        attempt = { state: "fail", outcome: "refused", access_state: attemptEntry.access_state ?? "refused", recorded_at: attemptEntry.recorded_at, defect_owner: "obligor" };
        attemptBasis = "the obligor refused in writing; the refusal is dated and owned";
        pushUnresolved({ id: c.id, kind: "refusal", closer: "reconsider", would_change: "the receiving party may redo the step or renegotiate; the claim stays unknown", owner: "obligor", deadline });
      } else if (attemptEntry?.state === "denied_by_rule") {
        attempt = { state: "unknown", outcome: "denied_by_rule", access_state: attemptEntry.access_state ?? "denied_by_rule", recorded_at: attemptEntry.recorded_at ?? null, defect_owner: "document" };
        attemptBasis = "a rule, not a person, denied the evidence; nobody refused";
        pushUnresolved({ id: c.id, kind: "denied_by_rule", closer: "reconsider", would_change: "changing the rule, or a holder with authority to waive it, could settle this criterion", owner: "document", deadline });
      } else if (attemptEntry?.state === "error") {
        attempt = { state: "unknown", outcome: "error", access_state: attemptEntry.access_state ?? "transport_error", recorded_at: attemptEntry.recorded_at ?? null, defect_owner: "environment" };
        attemptBasis = `attempt recorded with outcome error (${attemptEntry.access_state ?? "transport"}); a transport problem is not a refusal`;
        pushUnresolved({ id: c.id, kind: "instrument_locus", closer: "rerun", would_change: `a retry that produces evidence, or a dated refusal, could change unknown into something decidable`, owner: "environment", deadline });
      } else if (attemptEntry?.state === "attempted") {
        attempt = { state: "unknown", outcome: "attempted", access_state: attemptEntry.access_state ?? "unknown", recorded_at: attemptEntry.recorded_at ?? null, defect_owner: "obligor" };
        attemptBasis = `attempted and recorded (${attemptEntry.access_state ?? "unknown access_state"}), evidence not obtained`;
        pushUnresolved({ id: c.id, kind: "absent", closer: "supply", would_change: `a follow-up attempt or a dated refusal for ${c.id} could change unknown into something decidable`, owner: "obligor", deadline });
      } else {
        pushUnresolved({ id: c.id, kind: "assertion_not_executed", closer: "supply", would_change: `recording an attempt or a refusal for ${c.id} could change unknown into something everyone can act on`, owner: "deliverer", deadline });
      }
    } else {
      attemptBasis = "evidence was obtained and is pinned";
    }

    // ---- claim: one verdict per criterion, precedence fail > unknown > pass ----
    if (claim && refs.length > 0) {
      let controlSatisfied = false;
      let controlBroken = false;

      for (const ev of refs) {
        seen.push(ev.ref_id);
        const pop = ev.population ?? {};
        if (pop.declared !== true) {
          state = pick(state, "unknown");
          basis = basis || `population not declared for ${ev.ref_id}`;
          attempt = { state: "unknown", outcome: "attempted", access_state: "population_undeclared", recorded_at: null, defect_owner: "document" };
          attemptBasis = `evidence supplied but its population is undeclared (${ev.ref_id})`;
          pushUnresolved({ id: c.id, kind: "population_undeclared", closer: "declare", would_change: `declaring env/query/cutoff in ${ev.ref_id} could change unknown to pass or fail`, owner: "evidence issuer" });
          continue;
        }
        const clocks = Array.isArray(ev.clocks) ? ev.clocks.filter(Boolean) : [];
        if (clocks.length > 1) {
          state = pick(state, "unknown");
          basis = basis || `${ev.ref_id} composes ${clocks.length} observation clocks (${clocks.join(", ")})`;
          attempt = { state: "unknown", outcome: "attempted", access_state: "composite_clocks", recorded_at: null, defect_owner: "document" };
          attemptBasis = `the observation behind ${ev.ref_id} mixes clocks; it is more than one claim`;
          pushUnresolved({ id: c.id, kind: "composite_clocks", closer: "declare", would_change: `splitting ${ev.ref_id} into one receipt per clock, or naming the boundary, could change unknown to pass or fail`, owner: "evidence issuer" });
          continue;
        }
        // v0.6: a count over a growing corpus is unresolved by construction
        // without a declared read time. The instrument can be correct and the
        // contradiction can still come from the pair (instrument, time).
        if (ev.corpus_dynamic === true && !ev.read_at) {
          state = pick(state, "unknown");
          basis = basis || `${ev.ref_id} reads a growing corpus with no declared read_at; the count is unresolved by construction`;
          attempt = { state: "unknown", outcome: "attempted", access_state: "snapshot_time", recorded_at: null, defect_owner: "snapshot_time" };
          attemptBasis = `the read window is not dated, so the same probe over a growing corpus answers a different question tomorrow`;
          pushUnresolved({ id: c.id, kind: "snapshot_time", closer: "declare", would_change: `publishing the read time (and the denominator) could change unknown to pass or fail`, owner: "snapshot_time" });
          continue;
        }
        if (pop.window_closed !== true) {
          state = pick(state, "unknown");
          basis = basis || `observation window open until ${pop.unknown_until ?? "undeclared"}`;
          attempt = { state: "unknown", outcome: "attempted", access_state: "window_open", recorded_at: null, defect_owner: "obligor" };
          attemptBasis = `evidence supplied inside a window that closes ${pop.unknown_until ?? "at an undeclared cutoff"}`;
          pushUnresolved({ id: c.id, kind: "window_open", closer: "rerun", would_change: `re-running ${ev.ref_id} after ${pop.unknown_until ?? "the declared cutoff"} could change unknown to pass or fail`, owner: "evidence issuer" });
          continue;
        }
        const rep = ev.reproduced ?? {};
        if (!(rep.runs > 0) || rep.matched !== rep.runs) {
          state = pick(state, "unknown");
          basis = basis || `${ev.ref_id} not reproduced (${rep.matched ?? 0}/${rep.runs ?? 0})`;
          attempt = { state: "unknown", outcome: "attempted", access_state: "unreproduced", recorded_at: null, defect_owner: "environment" };
          attemptBasis = `evidence supplied but not reproduced (${rep.matched ?? 0}/${rep.runs ?? 0})`;
          pushUnresolved({ id: c.id, kind: "unreproduced", closer: "rerun", would_change: `a reproduced ${ev.ref_id} could change unknown to pass or fail`, owner: "evidence issuer" });
          continue;
        }
        if (kind === "third_party" && ev.issuer?.class === "self") {
          state = pick(state, "unknown");
          basis = basis || `only self-reported evidence for a third-party criterion (${ev.ref_id})`;
          attempt = { state: "unknown", outcome: "attempted", access_state: "self_reported_only", recorded_at: null, defect_owner: "deliverer" };
          attemptBasis = `the obligation was independent evidence; what arrived was self-reported (${ev.ref_id})`;
          pushUnresolved({ id: c.id, kind: "self_reported_only", closer: "supply", would_change: `an independent observation of ${c.id} could change unknown to pass or fail`, owner: "deliverer" });
          continue;
        }

        // negative control: a pass must cite a control that failed
        const nc = ev.negative_control ?? null;
        if (!nc || !nc.input || !nc.expected) {
          controlState = controlState === "failed_as_expected" ? controlState : "not_provided";
          if (state === "pass") state = "unknown";
          basis = basis || `no negative control cited for ${ev.ref_id}`;
          pushUnresolved({ id: c.id, kind: "control_not_run", closer: "rerun", would_change: `running a deliberately broken input through the ${c.id} check could change unknown to pass`, owner: "evidence issuer" });
        } else if (canonical(nc.observed) === canonical(nc.expected)) {
          controlState = controlState === "failed_as_expected" ? controlState : "failed_as_expected";
          controlRef = controlRef ?? ev.ref_id;
          controlSatisfied = true;
        } else {
          controlState = "did_not_fail";
          controlBroken = true;
          state = pick(state, "unknown");
          basis = basis || `the control for ${ev.ref_id} did not fail as expected: the check cannot fail, so its clean result means nothing`;
          pushUnresolved({ id: c.id, kind: "control_did_not_fail", closer: "rerun", would_change: `fixing the check so a broken input is rejected could change unknown to pass`, owner: "evidence issuer" });
        }

        // v0.9: a 200 can answer part of the question without saying so.
        // Absent rows cannot carry an unknown, so the window has to be declared
        // and the served span computed from the response's own bytes.
        const requested = agreement.requested_window ?? c.requested_window ?? null;
        const served = ev.served_window ?? null;
        if (requested && served) {
          const ratio = served.served_ratio ?? null;
          if (ratio !== null && ratio < 1 && ev.filter_declared !== true) {
            state = pick(state, "unknown");
            basis = basis || `${ev.ref_id} served ${Math.round(ratio * 100)}% of the requested window with no declared filter; the absent rows cannot carry an unknown`;
            attempt = { state: "unknown", outcome: "attempted", access_state: "partial_window", recorded_at: null, defect_owner: "instrument" };
            attemptBasis = `the response covered ${served.from}..${served.to} of a requested ${requested.from}..${requested.to}`;
            pushUnresolved({
              id: c.id,
              kind: "partial_window",
              closer: "declare",
              would_change: `declaring the served span as the intended population, or re-requesting the full window, could change unknown to pass or fail`,
              owner: "instrument",
            });
            continue;
          }
        }

        const asserted = ev.asserts?.[c.id] ?? {};
        const mismatch = required.filter((f) => canonical(asserted[f]) !== canonical(claim?.value?.[f]));
        if (mismatch.length) {
          // v0.5: the locus of a contradiction decides its subject. A mismatch
          // caused by the reader's own instrument or by transport drift is
          // unknown about the reader, never a fail about the artifact.
          const locus = ev.locus ?? "artifact";
          if (locus === "instrument") {
            state = pick(state, "unknown");
            basis = basis || `mismatch on ${mismatch.join(",")} in ${ev.ref_id}, but the locus is the reading instrument (${ev.probe_scope_missing?.join(", ") ?? "instrument gap"})`;
            pushUnresolved({ id: c.id, kind: "instrument_locus", closer: "declare", would_change: `naming and fixing the instrument's scope, then re-reading, could change unknown to pass or fail`, owner: "instrument" });
          } else if (locus === "transport") {
            state = pick(state, "unknown");
            basis = basis || `mismatch on ${mismatch.join(",")} in ${ev.ref_id}, but the locus is transport (${ev.normalisation_note ?? "bytes moved without the document moving"})`;
            pushUnresolved({ id: c.id, kind: "transport_locus", closer: "declare", would_change: `declaring a normalisation rule and span, then re-reading, could change unknown to pass or fail`, owner: "transport" });
          } else if (locus === "snapshot_time") {
            state = pick(state, "unknown");
            basis = basis || `mismatch on ${mismatch.join(",")} in ${ev.ref_id}, but the locus is the read window, not the artifact`;
            pushUnresolved({ id: c.id, kind: "snapshot_time", closer: "declare", would_change: `re-reading at a declared moment and publishing that read could change unknown to pass or fail`, owner: "snapshot_time" });
          } else {
            state = "fail";
            owner = ev.defect_owner ?? delivery.defect_owner ?? "product";
            basis = `pinned contradiction on ${mismatch.join(",")} in ${ev.ref_id}`;
          }
        }
        // reader-side missing fields: a probe can lack fields too
        for (const f of ev.probe_scope_missing ?? []) {
          pushUnresolved({ id: c.id, kind: "probe_scope", closer: "declare", would_change: `adding "${f}" to the reading probe's scope could change unknown to pass or fail`, owner: "instrument" });
        }
      }
      if (!basis) basis = "every required field matched pinned, declared, reproduced evidence";

      // v0.3: an uncontrolled pass is not a pass
      if (state === "pass" && !controlSatisfied) {
        state = "unknown";
        basis = basis || "clean result with no control that could have failed";
        controlState = "not_provided";
        pushUnresolved({ id: c.id, kind: "control_not_run", closer: "rerun", would_change: `running a deliberately broken input through the ${c.id} check could change unknown to pass`, owner: "evidence issuer" });
      }
      if (state === "pass" && controlBroken) {
        state = "unknown";
        basis = `control did not fail for ${c.id}`;
      }

      // ---- presence_mandated: witnessable absence is a positive contradiction ----
      if (state !== "fail" && mandate) {
        const holderSelf = (mandate.evidence_holder ?? "self") === "self";
        const elementPresent = required.every((f) => canonical(claim?.value?.[f]) !== "null" && claim?.value?.[f] !== undefined && claim?.value?.[f] !== "");
        const duePassed = mandate.due_by ? due(mandate.due_by) <= due(agreement.declared_at) : true;
        if (!elementPresent && holderSelf && duePassed) {
          state = "fail";
          owner = delivery.defect_owner ?? "product";
          basis = `mandated element "${mandate.required_element}" (${mandate.clause_id ?? mandate.rule_source}) absent from a witnessable artifact, due ${mandate.due_by}`;
          controlRef = controlRef;
        } else if (!elementPresent && !holderSelf) {
          state = pick(state, "unknown");
          basis = basis || `mandated element "${mandate.required_element}" is held by a third party; this bundle cannot witness it`;
          pushUnresolved({ id: c.id, kind: "mandated_third_party", closer: "supply", would_change: `the third-party holder's record, or their dated refusal, could change unknown to pass or fail`, owner: mandate.obligor ?? "third party" });
        } else if (!elementPresent && holderSelf && !duePassed) {
          state = pick(state, "unknown");
          basis = basis || `mandated element "${mandate.required_element}" absent before its due date ${mandate.due_by}`;
          pushUnresolved({ id: c.id, kind: "window_open", closer: "rerun", would_change: `after ${mandate.due_by} the absence becomes decidable`, owner: mandate.obligor ?? "obligor" });
        }
      }
    }

    criteria.push({
      id: c.id,
      verdict: state,
      evidence_refs: seen,
      would_falsify: c.would_falsify ?? "undeclared",
      not_exercised: [...new Set(refs.flatMap((ev) => ev.not_exercised ?? []))],
      defect_owner: state === "fail" ? owner : null,
      control: { state: controlState, ref_id: controlRef },
      ...(mandate ? { mandate: {
        rule_source: mandate.rule_source,
        clause_id: mandate.clause_id ?? mandate.rule_source,
        required_element: mandate.required_element,
        due_by: mandate.due_by,
        obligor: mandate.obligor ?? "unspecified",
        evidence_holder: mandate.evidence_holder ?? "self",
      } } : {}),
      attempt: { ...attempt, basis: attemptBasis },
    });
  }

  const claimState = criteria.some((c) => c.verdict === "fail")
    ? "fail"
    : criteria.some((c) => c.verdict === "unknown")
      ? "unknown"
      : "pass";

  const attemptStates = criteria.map((c) => c.attempt.state);
  const attemptState = attemptStates.includes("fail")
    ? "fail"
    : attemptStates.includes("unknown")
      ? "unknown"
      : "pass";

  // receipt: completeness against the rule frozen in the agreement
  const requiredFields = agreement.required_receipt_fields ?? [];
  const missing = requiredFields.filter((f) => delivery[f] === undefined || delivery[f] === null || delivery[f] === "");

  // v0.4: a receipt can hold a silence only as a ruled absence. When the
  // agreement freezes a self-report rule, a mutation its own output does not
  // report is receipt fail (owner document). Without a frozen rule, the same
  // silence is receipt unknown with a named closer. There is no fourth state.
  const selfRule = agreement.required_self_report ?? null;
  const silentMutation = evidence.some((e) => e.mutation_observed === true && e.reports_mutation !== true);
  let receiptState;
  let receiptBasis;
  if (missing.length) {
    receiptState = "fail";
    receiptBasis = `missing required receipt field(s): ${missing.join(", ")}`;
  } else if (silentMutation && selfRule) {
    receiptState = "fail";
    receiptBasis = `the record performed a mutation its own output does not report (rule ${selfRule.rule_id ?? "unnumbered"}, elements: ${(selfRule.elements ?? []).join(", ")}); owner document`;
    pushUnresolved({ id: "receipt", kind: "unreported_mutation", closer: "declare", would_change: "a command output that names what it changed, or a rule waiver, could change fail to pass", owner: "document" });
  } else if (silentMutation) {
    receiptState = "unknown";
    receiptBasis = "a silent mutation was observed but no self-report rule was frozen; the silence is not decidable yet";
    pushUnresolved({ id: "receipt", kind: "unreported_mutation", closer: "declare", would_change: "freezing a self-report rule in the agreement would make the same silence decidable", owner: "agreement author" });
  } else {
    receiptState = "pass";
    receiptBasis = "all required receipt fields present and no unreported mutation";
  }

  // observation: measurability, not truth
  const obsKinds = new Set(unresolved.map((u) => u.kind));
  const observationState = ["population_undeclared", "window_open", "unreproduced", "composite_clocks", "snapshot_time", "partial_window"].some((k) => obsKinds.has(k))
    ? "unknown"
    : "pass";

  // v0.7: aggregates keep the third state at the level where a payer looks.
  // A total that silently assigned a value to every unknown row has spent the
  // room's rule at the one place the money is decided.
  const aggregates = (agreement.aggregates ?? []).map((a) => {
    const unknowns = criteria.filter((c) => c.verdict === "unknown");
    const fails = criteria.filter((c) => c.verdict === "fail");
    const passes = criteria.filter((c) => c.verdict === "pass");
    const byCause = {};
    for (const u of unresolved) byCause[u.kind] = (byCause[u.kind] ?? 0) + 1;

    const denominator = {
      value: a.denominator?.value ?? criteria.length,
      rule: a.denominator?.rule,
      source: a.denominator?.source ?? "declared_constant",
      read_at: a.denominator?.read_at ?? null,
    };

    // v0.8: the denominator is itself a read. A denominator drawn from the page
    // you were served is not the population, and an interval vacuous by
    // arithmetic must say so instead of printing a clean zero.
    const comparability = a.breakdown ?? null;
    const vacuous = denominator.value <= 0;

    // v0.8: a denominator smaller than the population it was drawn from is
    // either a truncation or a definition. Both are legitimate to declare and
    // neither may print as a clean pass: on the page they are indistinguishable.
    const population = a.population ?? null;
    const underCounted = population !== null && denominator.value < population;

    let value = a.value ?? `${passes.length}/${criteria.length}`;
    let rule = a.aggregation_rule;
    let bound = a.bound ?? null;
    let verdict = "unknown";
    let basis = "";

    if (vacuous) {
      rule = rule === "bound" ? "bound" : rule;
      value = "unbounded";
      verdict = "unknown";
      basis = `denominator is ${denominator.value} (source: ${denominator.source}); the interval is vacuous by arithmetic, not by ignorance — say which`;
      bound = null;
    } else if (rule === "bound") {
      // [observed pass / n, (observed + unknown) / n]
      const n = denominator.value;
      const lo = fails.length / n;
      const hi = (fails.length + unknowns.length) / n;
      bound = [Number(lo.toFixed(4)), Number(hi.toFixed(4))];
      const cut = a.decision_cut ?? null;
      if (cut !== null && (cut < lo || cut > hi)) {
        verdict = cut < lo ? "fail" : "pass";
        basis = `the decision cut ${cut} lies outside the bound [${bound[0]}, ${bound[1]}]`;
      } else if (cut !== null) {
        verdict = "unknown";
        basis = `the decision cut ${cut} lies inside the bound [${bound[0]}, ${bound[1]}]: the unknowns decide the answer`;
      } else {
        verdict = "unknown";
        basis = `no decision cut declared; the bound [${bound[0]}, ${bound[1]}] is not a verdict`;
      }
      value = `${fails.length}/${n}`;
    } else if (rule === "listwise") {
      const base = passes.length + fails.length;
      value = `${fails.length}/${base}`;
      verdict = unknowns.length === 0 ? (fails.length ? "fail" : "pass") : "unknown";
      basis = unknowns.length
        ? `${unknowns.length} unknown row(s) dropped from the denominator: unbiased only if missingness is MCAR`
        : "no unknown rows; listwise equals the full population";
    } else if (rule === "zero") {
      value = `${fails.length + unknowns.length}/${denominator.value}`;
      verdict = fails.length + unknowns.length ? "fail" : "pass";
      basis = "unknown rows filled with fail: the banned move, restored at the total";
    } else if (rule === "impute") {
      verdict = "unknown";
      basis = "imputed summary is a projection, not a measurement; it cannot carry a verdict";
    }

    // v0.8: a denominator below the population may not print as a clean pass.
    if (underCounted && verdict !== "unknown") {
      verdict = "unknown";
      basis = `denominator ${denominator.value} < population ${population} (${denominator.rule}); a defined denominator and a truncated one print identically, so the total cannot carry a verdict`;
    } else if (underCounted && verdict === "unknown") {
      basis = basis + `; also denominator ${denominator.value} < population ${population}`;
    }

    return {
      id: a.id,
      value,
      aggregation_rule: rule,
      denominator,
      ...(population !== null ? { population } : {}),
      ...(comparability ? { breakdown: comparability } : {}),
      unknown_count: unknowns.length,
      unknown_by_cause: byCause,
      ...(bound ? { bound } : {}),
      ...(a.decision_cut !== undefined ? { decision_cut: a.decision_cut } : {}),
      verdict,
      basis,
    };
  });

  const receipt = {
    schema: SCHEMA,
    receipt_id: "rcpt_" + fileHash({ case: caseName, a: fileHash(agreement), d: fileHash(delivery) }).slice(0, 16),
    evaluated_at: agreement.declared_at,
    scope: {
      in_scope: agreement.scope?.in_scope ?? [],
      out_of_scope: agreement.scope?.out_of_scope ?? [],
      excluded_from_verdict: delivery.extras ?? [],
    },
    hashes: {
      agreement_sha256: fileHash(agreement),
      delivery_sha256: fileHash(delivery),
      evidence_sha256: Object.fromEntries(evidence.map((e) => [e.ref_id, fileHash(e)])),
    },
    verdicts: {
      claim: { state: claimState, basis: `per-criterion precedence fail > unknown > pass over ${criteria.length} criteria` },
      receipt: {
        state: receiptState,
        basis: receiptBasis,
      },
      observation: {
        state: observationState,
        basis: observationState === "pass" ? "every supplied observation declares one clock, a closed window, and reproduces" : "at least one supplied observation is not checkable as a single claim",
      },
      attempt: {
        state: attemptState,
        basis:
          attemptState === "pass"
            ? "every criterion's evidence obligation was settled"
            : attemptState === "fail"
              ? "at least one dated refusal: " + criteria.filter((c) => c.attempt.state === "fail").map((c) => `${c.id} — ${c.attempt.basis}`).join("; ")
              : "obligation not settled, no refusal: " + criteria.filter((c) => c.attempt.state === "unknown").map((c) => c.id).join(", "),
      },
    },
    criteria,
    unresolved,
    ...(aggregates.length ? { aggregates } : {}),
    reviewer: delivery.reviewer ?? { id: "MISSING", independent: false },
    dispute: delivery.dispute_entry ?? { entry: "MISSING", policy: "MISSING" },
    limits: [
      "claim verdict covers agreement criteria only; out-of-scope work is listed and excluded",
      "observation cannot be fail in v0.5: unmeasurable evidence is unknown",
      "receipt fail describes this record, not the delivered work",
      "attempt fail describes the obligation to produce evidence, not the delivered work",
      "a pass cites a negative control that failed; an uncontrolled clean result is unknown",
      "an attempt outcome of error is never a refusal",
      "a receipt can hold a silence only as a ruled absence: frozen self-report rule makes silence decidable; there is no fourth verdict state",
      "a contradiction whose locus is the instrument or the transport is unknown about the reader, never a fail about the artifact",
      "unknown entries may carry a deadline tied to the decision they feed; a past deadline does not turn unknown into fail",
      "a count over a growing corpus without a declared read_at is unresolved by construction (locus snapshot_time)",
      "each criterion states what it did not exercise; a 200 before a mutating call is not evidence about the mutation",
      "an aggregate declares its rule and denominator, counts unknowns by cause, and returns unknown when the decision flips inside the bound",
      "the denominator names its source; a denominator smaller than its declared population may not print a clean pass",
      "a served window below the requested window with no declared filter is a silent truncation: unknown, never pass - absent rows cannot carry an unknown",
    ],
  };

  return { receipt, missing };
}

function validate(receipt) {
  const problems = [];
  for (const key of REQUIRED_TOP) if (!(key in receipt)) problems.push(`missing top-level field: ${key}`);
  if (receipt.verdicts?.claim?.state === "fail" && !receipt.criteria.every((c) => c.verdict !== "fail" || c.defect_owner)) {
    problems.push("claim fail without defect_owner");
  }
  if (
    receipt.verdicts?.attempt?.state === "fail" &&
    !receipt.criteria.every((c) => c.attempt?.state !== "fail" || (c.attempt.defect_owner && c.attempt.outcome === "refused"))
  ) {
    problems.push("attempt fail without a dated refusal and an owner (an error is never a refusal)");
  }
  for (const c of receipt.criteria ?? []) {
    if (c.verdict === "pass" && c.control?.state !== "failed_as_expected") {
      problems.push(`pass without a failed control on ${c.id}`);
    }
  }
  if (receipt.verdicts?.claim?.state === "unknown" && receipt.unresolved.length === 0) {
    problems.push("unknown without an unresolved[] entry (a shrug, not a verdict)");
  }
  for (const u of receipt.unresolved) {
    if (!u.would_change || u.would_change === "undeclared") problems.push(`unresolved ${u.id} has no would_change`);
  }
  for (const a of receipt.aggregates ?? []) {
    if (a.aggregation_rule === "bound" && !a.bound && a.value !== "unbounded") problems.push(`aggregate ${a.id} declares bound without printing the interval`);
    if (a.aggregation_rule === "impute" && a.verdict && a.verdict !== "unknown") problems.push(`aggregate ${a.id} imputes yet claims ${a.verdict}`);
    if (!a.denominator?.rule) problems.push(`aggregate ${a.id} has no denominator rule`);
    if (!a.denominator?.source) problems.push(`aggregate ${a.id} does not name where the denominator came from`);
    if (a.denominator?.source === "rows_length" && a.verdict !== "unknown") {
      problems.push(`aggregate ${a.id} draws its denominator from rows_length yet claims ${a.verdict}: the page is not the population`);
    }
    if (a.breakdown) {
      const { comparable = 0, incomparable = 0, not_checked = 0 } = a.breakdown;
      const sum = comparable + incomparable + not_checked;
      if (a.denominator?.value && sum !== a.denominator.value) {
        problems.push(`aggregate ${a.id} breakdown sums to ${sum} but the denominator is ${a.denominator.value}`);
      }
    }
  }
  return problems;
}

// ---------- main ----------

const entries = (await readdir(FIXTURES, { withFileTypes: true })).filter((d) => d.isDirectory()).map((d) => d.name).sort();
if (!entries.length) {
  console.error("no fixture directories found");
  process.exit(2);
}

await mkdir(OUT, { recursive: true });
let failures = 0;
const rows = [];

for (const name of entries) {
  const dir = join(FIXTURES, name);
  const agreement = await readJson(join(dir, "agreement.json"));
  const delivery = await readJson(join(dir, "delivery.json"));
  const evidence = await readJson(join(dir, "evidence.json"));

  const { receipt } = derive(name, agreement, delivery, evidence);
  const problems = validate(receipt);
  const text = JSON.stringify(receipt, null, 2) + "\n";
  const target = join(OUT, `${name}.json`);

  if (CHECK) {
    let existing = null;
    try { existing = await readFile(target, "utf8"); } catch {}
    const match = existing === text;
    if (!match) failures += 1;
    rows.push({ case: name, claim: receipt.verdicts.claim.state, receipt: receipt.verdicts.receipt.state, observation: receipt.verdicts.observation.state, attempt: receipt.verdicts.attempt.state, match: match ? "MATCH" : "DRIFT" });
  } else {
    await writeFile(target, text);
    rows.push({ case: name, claim: receipt.verdicts.claim.state, receipt: receipt.verdicts.receipt.state, observation: receipt.verdicts.observation.state, attempt: receipt.verdicts.attempt.state, match: problems.length ? "SCHEMA:" + problems.join(";") : "OK" });
  }
  if (problems.length) failures += 1;
}

const width = (s, n) => String(s).padEnd(n);
console.log(width("case", 18) + width("claim", 9) + width("receipt", 10) + width("observation", 13) + width("attempt", 9) + "result");
for (const r of rows) {
  console.log(width(r.case, 18) + width(r.claim, 9) + width(r.receipt, 10) + width(r.observation, 13) + width(r.attempt, 9) + r.match);
}
console.log(`\n${rows.length} cases · ${CHECK ? "check" : "wrote " + basename(OUT)} · ${failures ? failures + " problem(s)" : "no problems"}`);
process.exit(failures ? 1 : 0);

#!/usr/bin/env node
// Acceptance Ledger checker — pure Node, no dependencies, no network.
// usage: node check.mjs <ledger.json>
// exit 0 = valid, 1 = named failures, 2 = usage error

import { readFileSync } from "node:fs";

const USAGE = "usage: node check.mjs <ledger.json>";
const file = process.argv[2];
if (!file) {
  console.error(USAGE);
  process.exit(2);
}

let raw;
try {
  raw = readFileSync(file, "utf8");
} catch {
  console.error(`cannot read ${file}`);
  console.error(USAGE);
  process.exit(2);
}

let ledger;
try {
  ledger = JSON.parse(raw);
} catch (e) {
  console.error(`FAIL parse: ${e.message}`);
  process.exit(1);
}

const failures = [];
const fail = (name, detail) => failures.push({ name, detail });

const isObject = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const isNonEmptyString = (v) => typeof v === "string" && v.trim().length > 0;
const isDate = (v) => typeof v === "string" && /^\d{4}-\d{2}-\d{2}(T|$)/.test(v) && !Number.isNaN(Date.parse(v));
const COHORTS = new Set(["boundary", "pre_change", "post_change", "steady"]);
const STATES = new Set(["known", "unknown", "unavailable", "unchecked"]);

// Exact key sets, mirroring ledger.schema.json's additionalProperties:false.
const TOP_KEYS = new Set(["gate_version", "window", "reason_codes", "cadence_epochs", "decisions"]);
const WINDOW_KEYS = new Set(["kind", "cycles", "calendar_days"]);
const EPOCH_KEYS = new Set(["id", "cadence", "measured"]);
const MEASURED_KEYS = new Set(["from", "to"]);
const DECISION_KEYS = new Set([
  "id", "artifact", "accepted_at", "gate_version", "cadence_epoch", "cohort",
  "reason_code", "reason_written_at", "reverted_at", "state",
  "resolves_with", "recheck_by", "prices_at", "owner", "gap_note", "cohort_note",
]);
const extraKeys = (obj, allowed) => Object.keys(obj).filter((k) => !allowed.has(k));

if (!isObject(ledger)) {
  console.error("FAIL root: ledger must be a JSON object");
  process.exit(1);
}
for (const k of extraKeys(ledger, TOP_KEYS)) {
  fail("root", `unexpected field "${k}"; the schema allows only ${[...TOP_KEYS].join(", ")}`);
}

// ---- top level ----
const reasonCodes = ledger.reason_codes;
if (!Array.isArray(reasonCodes) || reasonCodes.length === 0) {
  fail("reason_codes", "must be a non-empty array of strings (the declared closed set)");
} else {
  const seen = new Set();
  for (const rc of reasonCodes) {
    if (!isNonEmptyString(rc)) fail("reason_codes", `entry ${JSON.stringify(rc)} is not a non-empty string`);
    else if (seen.has(rc)) fail("reason_codes", `duplicate reason code "${rc}"`);
    else seen.add(rc);
  }
}
const declaredReasons = new Set(Array.isArray(reasonCodes) ? reasonCodes.filter(isNonEmptyString) : []);

const window = ledger.window;
if (!isObject(window)) {
  fail("window", "missing; must print review cycles and calendar days together");
} else {
  for (const k of extraKeys(window, WINDOW_KEYS)) fail("window", `unexpected field "${k}"`);
  if (window.kind !== "REVIEW_CYCLES") fail("window", `kind must be "REVIEW_CYCLES", got ${JSON.stringify(window.kind)}`);
  if (!Number.isInteger(window.cycles) || window.cycles < 1) fail("window", "cycles must be a positive integer");
  if (!Number.isInteger(window.calendar_days) || window.calendar_days < 1) fail("window", "calendar_days must be a positive integer");
}

const epochs = ledger.cadence_epochs;
const epochIds = new Set();
if (!Array.isArray(epochs) || epochs.length === 0) {
  fail("cadence_epochs", "must be a non-empty array");
} else {
  for (const [i, ep] of epochs.entries()) {
    if (!isObject(ep)) { fail("cadence_epochs", `[${i}] must be an object`); continue; }
    for (const k of extraKeys(ep, EPOCH_KEYS)) fail("cadence_epochs", `[${i}] has unexpected field "${k}"`);
    if (!isNonEmptyString(ep.id)) fail("cadence_epochs", `[${i}].id must be a non-empty string`);
    else if (epochIds.has(ep.id)) fail("cadence_epochs", `duplicate epoch id "${ep.id}"`);
    else epochIds.add(ep.id);
    if (!isNonEmptyString(ep.cadence)) fail("cadence_epochs", `[${i}].cadence must be a non-empty string`);
    if (!isObject(ep.measured) || !isDate(ep.measured.from) || !isDate(ep.measured.to)) {
      fail("cadence_epochs", `[${i}].measured must carry from/to dates`);
    } else {
      for (const k of extraKeys(ep.measured, MEASURED_KEYS)) fail("cadence_epochs", `[${i}].measured has unexpected field "${k}"`);
    }
  }
}

// ---- decisions ----
const decisions = ledger.decisions;
const ids = new Set();
let revertedCount = 0;
const boundary = [];

if (!Array.isArray(decisions) || decisions.length === 0) {
  fail("decisions", "must be a non-empty array");
} else {
  for (const [i, d] of decisions.entries()) {
    const at = `decisions[${i}]`;
    if (!isObject(d)) { fail(at, "must be an object"); continue; }
    for (const k of extraKeys(d, DECISION_KEYS)) fail(at, `unexpected field "${k}"; the schema allows only the documented decision fields`);

    if (!isNonEmptyString(d.id)) fail(at, "id must be a non-empty string");
    else if (ids.has(d.id)) fail(at, `duplicate id "${d.id}"`);
    else ids.add(d.id);

    if (!isNonEmptyString(d.artifact)) fail(at, "artifact must be a non-empty string");
    else if (!/^[^@\s]+@[^@\s]+$/.test(d.artifact)) fail(at, `artifact "${d.artifact}" must carry a version after @ (e.g. level-2831@g3)`);

    if (!isDate(d.accepted_at)) fail(at, "accepted_at must be a date");

    if (!isNonEmptyString(d.gate_version)) fail(at, "gate_version must be a non-empty string");

    if (!isNonEmptyString(d.cadence_epoch)) fail(at, "cadence_epoch must be a non-empty string");
    else if (epochIds.size > 0 && !epochIds.has(d.cadence_epoch)) fail(at, `cadence_epoch "${d.cadence_epoch}" is not declared in cadence_epochs`);

    if (!COHORTS.has(d.cohort)) fail(at, `cohort must be one of ${[...COHORTS].join("/")}, got ${JSON.stringify(d.cohort)}`);
    if (d.cohort === "boundary") boundary.push(d);

    const hasRevert = d.reverted_at !== null && d.reverted_at !== undefined;
    if (hasRevert) {
      if (!isDate(d.reverted_at)) fail(at, "reverted_at must be a date or null");
      revertedCount++;
      if (!isNonEmptyString(d.reason_code)) fail(at, "reverted decision must name a reason_code");
      else if (!declaredReasons.has(d.reason_code)) fail(at, `reason_code "${d.reason_code}" is not in the declared set`);
      if (!isDate(d.reason_written_at)) fail(at, "reverted decision must carry reason_written_at");
    } else if (isNonEmptyString(d.reason_code) && !declaredReasons.has(d.reason_code)) {
      fail(at, `reason_code "${d.reason_code}" is not in the declared set`);
    }

    if (isDate(d.reason_written_at) && isDate(d.accepted_at)) {
      if (Date.parse(d.reason_written_at) > Date.parse(d.accepted_at)) {
        fail(at, `reason_written_at (${d.reason_written_at}) is after accepted_at (${d.accepted_at}); a reason written after the revert is a story`);
      }
    }

    // Optional fields must still satisfy their declared type wherever they appear,
    // not only inside the branch that requires them.
    if ("reason_code" in d && d.reason_code !== null && typeof d.reason_code !== "string") {
      fail(at, "reason_code must be a string or null");
    }
    if ("reason_written_at" in d && d.reason_written_at !== null && !isDate(d.reason_written_at)) {
      fail(at, "reason_written_at must be a date or null");
    }
    if ("recheck_by" in d && !isDate(d.recheck_by)) {
      fail(at, "recheck_by must be a date when present");
    }
    if ("prices_at" in d && (typeof d.prices_at !== "number" || d.prices_at < 0 || d.prices_at > 1)) {
      fail(at, "prices_at must be a number in [0,1] when present");
    }
    for (const k of ["resolves_with", "owner", "gap_note", "cohort_note"]) {
      if (k in d && typeof d[k] !== "string") fail(at, `${k} must be a string when present`);
    }

    if (!("state" in d)) {
      fail(at, "state is required; the schema has no default, so an omitted state is not silently read as known");
      continue;
    }
    const state = d.state;
    if (!STATES.has(state)) {
      fail(at, `state must be one of ${[...STATES].join("/")}, got ${JSON.stringify(state)}`);
      continue;
    }
    if (state === "unknown") {
      if (!isNonEmptyString(d.resolves_with)) fail(at, "unknown needs resolves_with (the artifact that settles the row)");
      if (!isDate(d.recheck_by)) fail(at, "unknown needs recheck_by (a date)");
      if (typeof d.prices_at !== "number" || d.prices_at < 0 || d.prices_at > 1) fail(at, "unknown needs prices_at in [0,1] (probability assigned before the result)");
    } else if (state === "unavailable") {
      if (!isNonEmptyString(d.owner)) fail(at, "unavailable needs an owner who re-publishes the artifact");
      if (d.prices_at !== 0) fail(at, "unavailable must be priced at zero until re-published");
    } else if (state === "unchecked") {
      if ("resolves_with" in d || "recheck_by" in d || "prices_at" in d) {
        fail(at, "unchecked is a gap, not an unknown; it must not carry resolves_with / recheck_by / prices_at");
      }
    }
  }
}

// ---- boundary cohort across cadence change ----
if (Array.isArray(epochs) && epochs.length > 1) {
  if (boundary.length === 0) {
    fail("boundary_cohort", `${epochs.length} cadence epochs declared but no decision carries cohort "boundary"; the overlapping decisions are the only ones in both counts`);
  }
}
const boundaryGates = new Set(boundary.map((d) => d.gate_version).filter(isNonEmptyString));
if (boundaryGates.size > 1) {
  const noted = boundary.some((d) => isNonEmptyString(d.cohort_note));
  if (!noted) {
    fail("boundary_gate_note", `boundary cohort mixes ${boundaryGates.size} gate versions (${[...boundaryGates].join(", ")}); say so in cohort_note instead of presenting it as a control`);
  }
}

// ---- report ----
if (failures.length > 0) {
  for (const f of failures) console.error(`FAIL ${f.name}: ${f.detail}`);
  console.error(`${failures.length} check(s) failed in ${file}`);
  process.exit(1);
}

const epochList = (epochs ?? []).map((e) => e.id).join(", ");
const boundaryReverted = boundary.filter((d) => d.reverted_at !== null && d.reverted_at !== undefined).length;
console.log(`OK  ${file}`);
console.log(`    checked: documented field set (no extra keys), required state on every decision,`);
console.log(`             declared reason codes, reason_written_at <= accepted_at, three-state invariants`);
console.log(`    not checked: JSON Schema formally, truthfulness, or whether the gate is right`);
console.log(`    window: ${window.cycles} review cycles (~${window.calendar_days} calendar days)`);
console.log(`    cadence epochs: ${epochs.length} (${epochList})`);
console.log(`    decisions: ${decisions.length} (reverted ${revertedCount}, open ${decisions.length - revertedCount})`);
if (epochs.length > 1) {
  console.log(`    boundary cohort: accepted ${boundary.length}, reverted ${boundaryReverted}, not reverted ${boundary.length - boundaryReverted} — both counts printed`);
}
if (boundaryGates.size > 1) console.log(`    boundary cohort spans ${boundaryGates.size} gates (${[...boundaryGates].join(", ")})`);

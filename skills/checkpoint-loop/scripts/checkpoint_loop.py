#!/usr/bin/env python3
"""Plan a task as a reviewable Checkpoint Loop.

This module is deliberately planning-only. It has no network client, no
subprocess execution, and no external-write path.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


PLANNING_MODE = "planning_only"
EXTERNAL_EFFECT_TERMS = {
    "api_call",
    "api call",
    "delete_external",
    "external write",
    "external_write",
    "network",
    "publish",
    "send",
}
NEGATION_MARKERS = (
    "do not",
    "must not",
    "never",
    "no ",
    "without",
    "prohibited",
    "forbid",
)
CONSTRAINT_ALIASES = {
    "publish": ("publish", "post externally"),
    "external_write": ("external write", "external_write", "remote change"),
    "network": ("network", "api", "api call"),
}
VAGUE_TASK_MARKERS = (
    "make it better",
    "improve",
    "fix",
    "update",
    "make the system",
    "do something",
    "handle it",
    "make sure",
    "optimize",
    "enhance",
)
VAGUE_OUTCOME_MARKERS = (
    "is better",
    "is improved",
    "is fixed",
    "is updated",
    "is done",
    "is finished",
    "is good",
    "is correct",
    "seems ok",
    "looks fine",
)


def _non_empty_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _normalise_text_list(value: Any, field_name: str) -> tuple[list[str], str | None]:
    if value is None:
        return [], None
    if not isinstance(value, list):
        return [], f"{field_name} must be a list of strings."
    if not all(_non_empty_text(item) for item in value):
        return [], f"{field_name} must contain only non-empty strings."
    return [item.strip() for item in value], None


def _normalise_effects(value: Any) -> tuple[list[str], str | None]:
    effects, error = _normalise_text_list(value, "effects")
    if error:
        return [], error
    return effects, None


def _requires_external_approval(effects: list[str]) -> bool:
    for effect in effects:
        normalised = effect.lower().replace("-", "_")
        if normalised in EXTERNAL_EFFECT_TERMS:
            return True
        if any(term in normalised for term in ("external", "publish", "network", "api")):
            return True
    return False


def _is_ambiguous(text: str, markers: tuple[str, ...]) -> bool:
    text_lower = text.lower()
    return any(marker in text_lower for marker in markers)


def _detect_ambiguity(task: str, outcome: str) -> list[str]:
    findings: list[str] = []
    if _is_ambiguous(task, VAGUE_TASK_MARKERS):
        findings.append(f"Task is too vague: {task!r}. Specify what exactly needs to be done.")
    if _is_ambiguous(outcome, VAGUE_OUTCOME_MARKERS):
        findings.append(f"Outcome is too vague: {outcome!r}. Specify measurable criteria for success.")
    return findings


def _is_negated(constraint: str) -> bool:
    text = constraint.lower()
    return any(marker in text for marker in NEGATION_MARKERS)


def _contradictions(constraints: list[str]) -> list[str]:
    findings: list[str] = []
    signatures: dict[str, list[tuple[bool, str]]] = {}
    for constraint in constraints:
        for key, aliases in CONSTRAINT_ALIASES.items():
            if any(alias in constraint.lower() for alias in aliases):
                signatures.setdefault(key, []).append((_is_negated(constraint), constraint))

    for key, entries in signatures.items():
        has_positive = any(not negated for negated, _ in entries)
        has_negative = any(negated for negated, _ in entries)
        if has_positive and has_negative:
            positive = next(text for negated, text in entries if not negated)
            negative = next(text for negated, text in entries if negated)
            findings.append(f"Constraints conflict for {key}: {negative!r} versus {positive!r}.")
    return findings


def _base_result(
    outcome: str,
    constraints: list[str],
    effects: list[str],
    task: str = "",
) -> dict[str, Any]:
    return {
        "status": "safe_stop",
        "reason_code": None,
        "mode": PLANNING_MODE,
        "execution_performed": False,
        "task_definition": task,
        "outcome_definition": outcome,
        "constraints": constraints,
        "declared_effects": effects,
        "steps": [],
        "checkpoints": [],
        "handoff_artifacts": [],
        "rollback_notes": [],
        "safe_stop": "Stop before execution until the plan is reviewed.",
        "safe_stop_conditions": [],
        "unresolved_assumptions": [],
        "approval_gates": [],
        "validation_errors": [],
        "stop_checkpoint": None,
    }


def _stop_result(
    outcome: str,
    constraints: list[str],
    effects: list[str],
    reason_code: str,
    message: str,
    *,
    task: str = "",
    errors: list[str] | None = None,
    assumptions: list[str] | None = None,
) -> dict[str, Any]:
    result = _base_result(outcome, constraints, effects, task)
    result["reason_code"] = reason_code
    result["safe_stop"] = message
    result["safe_stop_conditions"] = [message]
    result["validation_errors"] = errors or []
    result["unresolved_assumptions"] = assumptions or []
    result["stop_checkpoint"] = {
        "id": "checkpoint-safe-stop",
        "decision": "stop",
        "reason_code": reason_code,
        "criterion": message,
        "next_action": "Record the handoff and obtain the missing decision before retrying.",
    }
    return result


def _step(
    step_id: str,
    name: str,
    input_description: str,
    completion_test: str,
    checkpoint_id: str,
    *,
    manual: bool = True,
    output: str,
) -> dict[str, Any]:
    return {
        "id": step_id,
        "name": name,
        "input": input_description,
        "manual": manual,
        "completion_test": completion_test,
        "output": output,
        "checkpoint_id": checkpoint_id,
    }


def _build_plan(
    task: str,
    outcome: str,
    constraints: list[str],
    effects: list[str],
) -> dict[str, Any]:
    external_write = _requires_external_approval(effects)
    steps = [
        _step(
            "step-01",
            "Confirm the outcome",
            "Task, outcome, and constraints",
            "The operator can state what will be true at done and what is out of scope.",
            "checkpoint-01-input",
            output="outcome_record",
        ),
        _step(
            "step-02",
            "Prepare a local working artifact",
            "Outcome definition and available local inputs",
            "A versioned partial artifact exists and its source inputs are listed.",
            "checkpoint-02-partial",
            output="partial_output",
        ),
        _step(
            "step-03",
            "Inspect the result",
            "Partial output and source inputs",
            "The operator records missing fields, unsupported claims, and failed checks.",
            "checkpoint-03-inspection",
            output="inspection_record",
        ),
        _step(
            "step-04",
            "Review the proposed completion",
            "Inspection record and partial output",
            "A human reviewer records approve, revise, or stop with a reason.",
            "checkpoint-04-review",
            output="review_record",
        ),
    ]

    checkpoints = [
        {
            "id": "checkpoint-01-input",
            "after_step": "step-01",
            "criterion": "Outcome and constraints are present and non-contradictory.",
            "on_failure": "safe_stop: missing_or_contradictory_input",
        },
        {
            "id": "checkpoint-02-partial",
            "after_step": "step-02",
            "criterion": "Partial work is saved locally with enough context to resume.",
            "on_failure": "handoff the partial artifact; do not silently restart",
        },
        {
            "id": "checkpoint-03-inspection",
            "after_step": "step-03",
            "criterion": "Every required field has a recorded check or an explicit gap.",
            "on_failure": "safe_stop: needs_review",
        },
        {
            "id": "checkpoint-04-review",
            "after_step": "step-04",
            "criterion": "A human decision and next action are recorded.",
            "on_failure": "safe_stop: review_missing",
        },
    ]

    handoff_artifacts = [
        {
            "name": "outcome_record",
            "purpose": "Make the intended result and boundaries explicit.",
            "required_fields": ["task", "outcome", "constraints"],
        },
        {
            "name": "partial_output",
            "purpose": "Preserve recoverable work when a later step fails.",
            "required_fields": ["content", "source_inputs", "last_passed_checkpoint"],
        },
        {
            "name": "inspection_record",
            "purpose": "Show manual checks and unresolved gaps.",
            "required_fields": ["checks", "failures", "assumptions"],
        },
        {
            "name": "review_record",
            "purpose": "Record the human decision before any boundary crossing.",
            "required_fields": ["reviewer", "decision", "reason", "next_action"],
        },
    ]

    rollback_notes = [
        "Keep the source input unchanged; write a new local version for each attempt.",
        "If inspection fails, label the artifact partial and resume from the last passed checkpoint.",
        "If a result is unknown, reconcile the artifact and handoff before attempting any retry.",
    ]

    approval_gates: list[dict[str, Any]] = []
    if external_write:
        steps.extend(
            [
                _step(
                    "step-05",
                    "Request explicit owner approval",
                    "Reviewed local artifact and review record",
                    "An approval record names the exact external effect, payload, and expiry or scope.",
                    "checkpoint-05-approval",
                    output="approval_record",
                ),
                _step(
                    "step-06",
                    "Describe the external write without executing it",
                    "Approved payload and approval record",
                    "A credential-free payload and an execution warning are saved locally.",
                    "checkpoint-06-boundary",
                    output="external_write_plan",
                ),
            ]
        )
        checkpoints.extend(
            [
                {
                    "id": "checkpoint-05-approval",
                    "after_step": "step-05",
                    "criterion": "Approval covers this exact external effect and payload.",
                    "on_failure": "safe_stop: approval_missing",
                },
                {
                    "id": "checkpoint-06-boundary",
                    "after_step": "step-06",
                    "criterion": "The plan contains no credential and no network action was attempted.",
                    "on_failure": "safe_stop: external_boundary",
                },
            ]
        )
        approval_gates.append(
            {
                "id": "approval-gate-01",
                "required_before": "step-06",
                "required_evidence": "owner approval for the exact external effect and payload",
                "missing_decision": "stop; do not publish, send, call an API, or retry",
            }
        )

    steps.append(
        _step(
            "step-07" if external_write else "step-05",
            "Record the handoff",
            "All local artifacts and the last checkpoint decision",
            "Another operator can resume or stop without guessing what happened.",
            "checkpoint-07-handoff" if external_write else "checkpoint-05-handoff",
            output="handoff_record",
        )
    )
    checkpoints.append(
        {
            "id": "checkpoint-07-handoff" if external_write else "checkpoint-05-handoff",
            "after_step": "step-07" if external_write else "step-05",
            "criterion": "Artifacts, decision, rollback note, and next action are recorded.",
            "on_failure": "safe_stop: handoff_incomplete",
        }
    )
    handoff_artifacts.append(
        {
            "name": "handoff_record",
            "purpose": "Let the next operator continue from a known state.",
            "required_fields": ["work_id", "status", "last_passed_checkpoint", "next_action"],
        }
    )
    if external_write:
        handoff_artifacts.append(
            {
                "name": "external_write_plan",
                "purpose": "Describe a future write without performing it.",
                "required_fields": ["payload", "approval_reference", "not_executed"],
            }
        )
        rollback_notes.append(
            "No external rollback is attempted by this planner; reconcile any unknown remote result before retrying."
        )

    result = _base_result(outcome, constraints, effects, task)
    result.update(
        {
            "status": "ready",
            "steps": steps,
            "checkpoints": checkpoints,
            "handoff_artifacts": handoff_artifacts,
            "rollback_notes": rollback_notes,
            "safe_stop": (
                "Stop before the external write until the approval record and credential-free payload are reviewed."
                if external_write
                else "Stop before any unlisted side effect; hand off the local result for review."
            ),
            "safe_stop_conditions": [
                "required input is missing or contradictory",
                "a completion test fails",
                "manual review is absent",
                "an external effect lacks exact approval",
            ],
            "approval_gates": approval_gates,
        }
    )
    return result


CHECKPOINT_REQUIRED_FIELDS = (
    "next_safe_action",
    "stop_condition",
    "failure_owner",
    "authority",
    "artifact",
)
ABSENCE_VALUES = {"", "-", "n/a", "na", "none", "null", "unknown"}
CONTROL_OPERATORS = {"author", "outside"}
TENSE_BANNED_MARKERS = ("never", "never_had", "never existed")


def _checkpoint_text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _is_absence(value: Any) -> bool:
    return _checkpoint_text(value).lower() in ABSENCE_VALUES


def _validate_stop_condition(checkpoint: dict[str, Any], errors: list[str]) -> None:
    """A declared absence needs an anchor and one counter-case (rule of 2026-11-27)."""

    stop = checkpoint.get("stop_condition")
    if not _is_absence(stop):
        return
    anchor = checkpoint.get("stop_condition_anchor")
    if not isinstance(anchor, dict):
        errors.append(
            "stop_condition is an absence without 'stop_condition_anchor'; "
            "an absent stop condition is the missing failure class, not a value."
        )
        return
    for field_name in ("scope", "checked_at", "recheck_by", "counter_case"):
        if not _non_empty_text(anchor.get(field_name)):
            errors.append(f"stop_condition_anchor.{field_name} is required when stop_condition is an absence.")
    counter_case = anchor.get("counter_case")
    if _non_empty_text(counter_case) and _is_absence(counter_case):
        errors.append(
            "stop_condition_anchor.counter_case cannot itself be an absence; "
            "name a condition that would have made the action unsafe."
        )


def _validate_authority(checkpoint: dict[str, Any], errors: list[str]) -> None:
    authority = checkpoint.get("authority")
    if isinstance(authority, dict):
        if not _non_empty_text(authority.get("permission")):
            errors.append("authority.permission is required.")
        if not _non_empty_text(authority.get("version")):
            errors.append("authority.version is required; an unversioned permission is inherited by the next version.")
        return
    text = _checkpoint_text(authority)
    if "@" not in text or not _checkpoint_text(text.split("@", 1)[1]):
        errors.append("authority must be version-bound, e.g. 'permission @ version'.")


def _validate_artifact(checkpoint: dict[str, Any], errors: list[str]) -> None:
    artifact = checkpoint.get("artifact")
    if not isinstance(artifact, dict):
        errors.append("artifact must be an object with hash, rule_id and frozen_at.")
        return
    for field_name in ("hash", "rule_id", "frozen_at"):
        if not _non_empty_text(artifact.get(field_name)):
            errors.append(f"artifact.{field_name} is required.")
    operator = _checkpoint_text(artifact.get("controls_run_by")).lower()
    if operator and operator not in CONTROL_OPERATORS:
        errors.append("artifact.controls_run_by must be 'author' or 'outside'.")
    if operator == "outside" and not _non_empty_text(artifact.get("operator_relation")):
        errors.append("artifact.operator_relation is required when controls_run_by is 'outside'.")


def _validate_boundaries(checkpoint: dict[str, Any], errors: list[str]) -> None:
    boundary = checkpoint.get("task_boundary")
    if boundary is None:
        return
    if not isinstance(boundary, dict):
        errors.append("task_boundary must be an object with set_by, channel and scope.")
        return
    for field_name in ("set_by", "channel", "scope"):
        if not _non_empty_text(boundary.get(field_name)):
            errors.append(f"task_boundary.{field_name} is required.")
    if boundary.get("attested") is True and not _non_empty_text(boundary.get("channel")):
        errors.append(
            "task_boundary.attested requires a channel outside the executor's write scope; "
            "otherwise the honest value is 'inferred'."
        )


def _validate_next_action(checkpoint: dict[str, Any], errors: list[str]) -> None:
    if "next_safe_action" not in checkpoint:
        return
    if not _is_absence(checkpoint.get("next_safe_action")):
        return
    if checkpoint.get("terminal") is not True:
        errors.append("next_safe_action is an absence but the checkpoint is not marked terminal.")
    elif not _non_empty_text(checkpoint.get("terminal_reason")):
        errors.append("terminal checkpoints require a non-empty terminal_reason.")


def _validate_negatives(checkpoint: dict[str, Any], errors: list[str]) -> None:
    negatives = checkpoint.get("negatives")
    if negatives is None:
        return
    if not isinstance(negatives, list):
        errors.append("negatives must be a list of {claim, checked_at, recheck_by?} objects.")
        return
    for index, entry in enumerate(negatives):
        if not isinstance(entry, dict):
            errors.append(f"negatives[{index}] must be an object.")
            continue
        claim = _checkpoint_text(entry.get("claim"))
        if not claim:
            errors.append(f"negatives[{index}].claim is required.")
            continue
        if any(marker in claim.lower() for marker in TENSE_BANNED_MARKERS):
            errors.append(
                f"negatives[{index}].claim uses a 'never' tense, which no observation can close; "
                "write 'not reported as of T' instead."
            )
        if not _non_empty_text(entry.get("checked_at")):
            errors.append(f"negatives[{index}].checked_at is required; an undated negative claim cannot expire.")


def _validate_limits(checkpoint: dict[str, Any], errors: list[str]) -> None:
    if "not_checkable" in checkpoint and _is_absence(checkpoint.get("not_checkable")):
        errors.append(
            "not_checkable is an absence; a limits field with no limits is decoration. "
            "Name at least one thing a stranger cannot conclude."
        )


def validate_checkpoint(checkpoint: Any) -> dict[str, Any]:
    """Validate a handoff checkpoint against the rules published 2026-11-27.

    Deterministic and side-effect free: it reads the object it is given and
    returns findings, never a timestamp of its own.
    """

    errors: list[str] = []
    if not isinstance(checkpoint, dict):
        return {
            "status": "invalid",
            "errors": ["checkpoint must be a JSON object"],
            "warnings": [],
            "mode": PLANNING_MODE,
        }

    for field_name in CHECKPOINT_REQUIRED_FIELDS:
        if field_name not in checkpoint:
            errors.append(f"{field_name} is required.")

    for field_name in ("next_safe_action", "stop_condition", "failure_owner"):
        value = checkpoint.get(field_name)
        if value is not None and not isinstance(value, str):
            errors.append(f"{field_name} must be a string.")

    _validate_stop_condition(checkpoint, errors)
    _validate_authority(checkpoint, errors)
    _validate_artifact(checkpoint, errors)
    _validate_boundaries(checkpoint, errors)
    _validate_next_action(checkpoint, errors)
    _validate_negatives(checkpoint, errors)
    _validate_limits(checkpoint, errors)

    warnings: list[str] = []
    if _is_absence(checkpoint.get("stop_condition")) and isinstance(
        checkpoint.get("stop_condition_anchor"), dict
    ):
        warnings.append("stop_condition is an anchored absence; treat it as unknown, not as safe.")

    return {
        "status": "ok" if not errors else "invalid",
        "errors": errors,
        "warnings": warnings,
        "mode": PLANNING_MODE,
    }


def plan_workflow(request: Any) -> dict[str, Any]:
    """Return a deterministic plan or a structured safe stop.

    The function does not read or write files and never performs the requested
    task. File I/O is limited to the CLI's input and output streams.
    """

    if not isinstance(request, dict):
        return _stop_result(
            "",
            [],
            [],
            "invalid_input",
            "Stop before planning: the request must be a JSON object.",
            errors=["request must be a JSON object"],
        )

    outcome_value = request.get("outcome", request.get("outcome_definition", ""))
    outcome = outcome_value.strip() if isinstance(outcome_value, str) else ""
    task = request.get("task", "")
    task_text = task.strip() if isinstance(task, str) else ""
    constraints, constraints_error = _normalise_text_list(request.get("constraints", []), "constraints")
    effects, effects_error = _normalise_effects(request.get("effects", []))
    errors = []
    if not _non_empty_text(task):
        errors.append("task must be a non-empty string.")
    if not outcome:
        errors.append("outcome must be a non-empty string.")
    if constraints_error:
        errors.append(constraints_error)
    if effects_error:
        errors.append(effects_error)

    execution_mode = request.get("execution_mode", "plan")
    if execution_mode not in ("plan", "execute"):
        errors.append("execution_mode must be 'plan' or 'execute'.")

    if errors:
        return _stop_result(
            outcome,
            constraints,
            effects,
            "missing_or_invalid_input",
            "Stop before planning until the required input is complete and well-formed.",
            task=task_text,
            errors=errors,
        )

    contradictions = _contradictions(constraints)
    if contradictions:
        return _stop_result(
            outcome,
            constraints,
            effects,
            "contradictory_constraints",
            "Stop before planning: constraints conflict and require an operator decision.",
            task=task_text,
            assumptions=contradictions,
        )

    ambiguity = _detect_ambiguity(task_text, outcome)
    if ambiguity:
        return _stop_result(
            outcome,
            constraints,
            effects,
            "ambiguous_input",
            "Stop before planning: task or outcome is too vague. Provide specific, measurable details.",
            task=task_text,
            assumptions=ambiguity,
        )

    if execution_mode == "execute":
        return _stop_result(
            outcome,
            constraints,
            effects,
            "out_of_scope_execution_request",
            "Stop: this MVP plans work only and cannot execute an external or irreversible action.",
            task=task_text,
            assumptions=["A separate authorized executor would be required after review."],
        )

    if _requires_external_approval(effects) and not _non_empty_text(request.get("approval_policy")):
        return _stop_result(
            outcome,
            constraints,
            effects,
            "approval_missing",
            "Stop before planning the external write: approval_policy is missing.",
            task=task_text,
            assumptions=["The owner has not supplied the policy that governs this external effect."],
        )

    return _build_plan(task_text, outcome, constraints, effects)


def _load_request(path: str | None) -> Any:
    if path:
        with Path(path).open("r", encoding="utf-8") as handle:
            return json.load(handle)
    return json.load(sys.stdin)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create a planning-only Checkpoint Loop JSON plan.")
    parser.add_argument("input", nargs="?", help="JSON request file; read stdin when omitted")
    parser.add_argument(
        "--validate-checkpoint",
        metavar="PATH",
        help="Validate a handoff checkpoint object instead of planning work",
    )
    args = parser.parse_args(argv)

    if args.validate_checkpoint:
        try:
            checkpoint = _load_request(args.validate_checkpoint)
        except (OSError, json.JSONDecodeError) as error:
            print(f"checkpoint-loop: cannot read checkpoint JSON: {error}", file=sys.stderr)
            return 2
        findings = validate_checkpoint(checkpoint)
        print(json.dumps(findings, indent=2, sort_keys=True))
        return 0 if findings["status"] == "ok" else 1

    try:
        request = _load_request(args.input)
    except (OSError, json.JSONDecodeError) as error:
        print(f"checkpoint-loop: cannot read JSON input: {error}", file=sys.stderr)
        return 2

    print(json.dumps(plan_workflow(request), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

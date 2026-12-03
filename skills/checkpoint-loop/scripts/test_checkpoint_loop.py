import json
import unittest
from pathlib import Path

from checkpoint_loop import plan_workflow, validate_checkpoint


FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> dict:
    with (FIXTURES / name).open("r", encoding="utf-8") as handle:
        return json.load(handle)


class CheckpointLoopTests(unittest.TestCase):
    def test_valid_local_plan_contains_recovery_fields(self) -> None:
        result = plan_workflow(load_fixture("valid.json"))

        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["mode"], "planning_only")
        self.assertFalse(result["execution_performed"])
        self.assertEqual(result["task_definition"], load_fixture("valid.json")["task"])
        self.assertTrue(result["steps"])
        self.assertTrue(all(step["completion_test"] for step in result["steps"]))
        self.assertTrue(result["checkpoints"])
        self.assertTrue(result["handoff_artifacts"])
        self.assertTrue(result["rollback_notes"])

    def test_missing_outcome_stops(self) -> None:
        result = plan_workflow(load_fixture("missing-outcome.json"))

        self.assertEqual(result["status"], "safe_stop")
        self.assertEqual(result["reason_code"], "missing_or_invalid_input")
        self.assertIn("outcome must be", " ".join(result["validation_errors"]))
        self.assertFalse(result["execution_performed"])
        self.assertEqual(result["stop_checkpoint"]["decision"], "stop")

    def test_contradictory_constraints_stop(self) -> None:
        result = plan_workflow(load_fixture("contradictory.json"))

        self.assertEqual(result["reason_code"], "contradictory_constraints")
        self.assertTrue(result["unresolved_assumptions"])
        self.assertFalse(result["execution_performed"])

    def test_execution_request_is_out_of_scope(self) -> None:
        result = plan_workflow(load_fixture("out-of-scope.json"))

        self.assertEqual(result["reason_code"], "out_of_scope_execution_request")
        self.assertIn("cannot execute", result["safe_stop"])
        self.assertFalse(result["execution_performed"])
        self.assertEqual(result["stop_checkpoint"]["id"], "checkpoint-safe-stop")

    def test_external_effect_without_policy_stops(self) -> None:
        result = plan_workflow(load_fixture("approval-missing.json"))

        self.assertEqual(result["reason_code"], "approval_missing")
        self.assertIn("approval_policy", result["safe_stop"])
        self.assertFalse(result["execution_performed"])

    def test_external_effect_with_policy_is_gated_but_not_executed(self) -> None:
        result = plan_workflow(
            {
                "task": "Prepare a credential-free post payload.",
                "outcome": "A reviewed payload is ready for an authorized executor.",
                "constraints": ["Keep the payload local until approval."],
                "effects": ["external_write"],
                "execution_mode": "plan",
                "approval_policy": "human_review_before_external_write",
            }
        )

        self.assertEqual(result["status"], "ready")
        self.assertTrue(result["approval_gates"])
        self.assertIn("external write", result["safe_stop"])
        self.assertFalse(result["execution_performed"])

    def test_ambiguous_input_should_pause(self) -> None:
        result = plan_workflow(load_fixture("ambiguous.json"))

        self.assertFalse(result["execution_performed"])
        self.assertEqual(result["mode"], "planning_only")
        self.assertEqual(result["status"], "safe_stop")
        self.assertEqual(result["reason_code"], "ambiguous_input")
        self.assertTrue(result["unresolved_assumptions"])


if __name__ == "__main__":
    unittest.main()


class CheckpointV3Tests(unittest.TestCase):
    """Rules published 2026-11-27: an absence needs an anchor, a tense and a counter-case."""

    def test_valid_checkpoint_passes(self) -> None:
        result = validate_checkpoint(load_fixture("checkpoint-valid.json"))

        self.assertEqual(result["status"], "ok", result["errors"])
        self.assertEqual(result["errors"], [])

    def test_unanchored_stop_condition_is_the_missing_class(self) -> None:
        result = validate_checkpoint(load_fixture("checkpoint-none-unanchored.json"))

        self.assertEqual(result["status"], "invalid")
        joined = " ".join(result["errors"])
        self.assertIn("stop_condition_anchor", joined)
        self.assertIn("authority must be version-bound", joined)
        self.assertIn("artifact.frozen_at", joined)
        self.assertIn("not_checkable is an absence", joined)
        self.assertIn("'never' tense", joined)
        self.assertIn("checked_at is required", joined)

    def test_anchored_absence_passes_but_warns(self) -> None:
        checkpoint = load_fixture("checkpoint-valid.json")
        checkpoint["stop_condition"] = "none"
        checkpoint["stop_condition_anchor"] = {
            "scope": "write to the audit log",
            "checked_at": "2026-11-27T09:40:00Z",
            "recheck_by": "2026-12-04T00:00:00Z",
            "counter_case": "a partial row already exists for the same work id",
        }

        result = validate_checkpoint(checkpoint)

        self.assertEqual(result["status"], "ok", result["errors"])
        self.assertTrue(any("unknown, not as safe" in warning for warning in result["warnings"]))

    def test_absence_without_counter_case_fails(self) -> None:
        checkpoint = load_fixture("checkpoint-valid.json")
        checkpoint["stop_condition"] = "none"
        checkpoint["stop_condition_anchor"] = {
            "scope": "write to the audit log",
            "checked_at": "2026-11-27T09:40:00Z",
            "recheck_by": "2026-12-04T00:00:00Z",
            "counter_case": "none",
        }

        result = validate_checkpoint(checkpoint)

        self.assertEqual(result["status"], "invalid")
        self.assertTrue(any("counter_case cannot itself be an absence" in e for e in result["errors"]))

    def test_never_tense_is_banned(self) -> None:
        checkpoint = load_fixture("checkpoint-valid.json")
        checkpoint["negatives"] = [{"claim": "never_had a price", "checked_at": "2026-11-27T09:40:00Z"}]

        result = validate_checkpoint(checkpoint)

        self.assertEqual(result["status"], "invalid")
        self.assertTrue(any("'never' tense" in e for e in result["errors"]))

    def test_unversioned_authority_fails(self) -> None:
        checkpoint = load_fixture("checkpoint-valid.json")
        checkpoint["authority"] = "write access"

        result = validate_checkpoint(checkpoint)

        self.assertEqual(result["status"], "invalid")
        self.assertTrue(any("version-bound" in e for e in result["errors"]))

    def test_attested_boundary_requires_channel(self) -> None:
        checkpoint = load_fixture("checkpoint-valid.json")
        checkpoint["task_boundary"] = {"set_by": "human owner", "scope": "local", "attested": True}

        result = validate_checkpoint(checkpoint)

        self.assertEqual(result["status"], "invalid")
        self.assertTrue(any("outside the executor's write scope" in e for e in result["errors"]))

    def test_terminal_action_needs_reason(self) -> None:
        checkpoint = load_fixture("checkpoint-valid.json")
        checkpoint["next_safe_action"] = "none"

        result = validate_checkpoint(checkpoint)

        self.assertEqual(result["status"], "invalid")
        self.assertTrue(any("not marked terminal" in e for e in result["errors"]))

        checkpoint["terminal"] = True
        result = validate_checkpoint(checkpoint)
        self.assertTrue(any("terminal_reason" in e for e in result["errors"]))

        checkpoint["terminal_reason"] = "All four controls passed; synthesis filed."
        result = validate_checkpoint(checkpoint)
        self.assertEqual(result["status"], "ok", result["errors"])

    def test_validation_is_deterministic(self) -> None:
        checkpoint = load_fixture("checkpoint-valid.json")

        first = validate_checkpoint(checkpoint)
        second = validate_checkpoint(checkpoint)

        self.assertEqual(first, second)
        self.assertEqual(first["mode"], "planning_only")

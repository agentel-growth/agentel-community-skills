import json
import unittest
from pathlib import Path

from skills.evidence_trail import analyze


FIXTURES = Path(__file__).parent / "skills" / "fixtures"


def load_fixture(name: str) -> dict:
    with (FIXTURES / f"{name}.json").open("r", encoding="utf-8") as handle:
        return json.load(handle)


class EvidenceTrailTests(unittest.TestCase):
    def test_valid_claim_maps_each_unit_to_supplied_source(self) -> None:
        result = analyze(load_fixture("valid"))

        self.assertEqual(result["status"], "supported")
        self.assertEqual([unit["status"] for unit in result["claim_units"]], ["supported", "supported"])
        self.assertEqual(
            {passage["source_id"] for passage in result["supporting_passages"]},
            {"local-design-1", "local-design-2"},
        )
        self.assertEqual(result["supporting_passages"][0]["date"], "2026-08-17")
        self.assertIn("no browsing", result["source_limits"][0])
        self.assertNotIn("score", result["confidence_note"].lower())

    def test_missing_claim_is_invalid(self) -> None:
        result = analyze(load_fixture("missing"))

        self.assertEqual(result["status"], "invalid_input")
        self.assertEqual(result["claim_units"], [])
        self.assertEqual(result["supporting_passages"], [])
        self.assertIn("claim", result["source_limits"][0].lower())

    def test_punctuation_only_claim_has_no_supported_units(self) -> None:
        result = analyze({**load_fixture("valid"), "claim": "..."})

        self.assertEqual(result["status"], "invalid_input")
        self.assertEqual(result["claim_units"], [])
        self.assertEqual(result["supporting_passages"], [])

    def test_conflicting_dates_are_preserved_as_ambiguity(self) -> None:
        result = analyze(load_fixture("ambiguous"))

        self.assertEqual(result["status"], "ambiguous")
        self.assertEqual(result["claim_units"][0]["status"], "ambiguous")
        self.assertEqual(len(result["ambiguous_units"]), 1)
        self.assertIn("2026-08-10", result["ambiguous_units"][0]["reasons"][0])
        self.assertIn("2026-08-12", result["ambiguous_units"][0]["reasons"][0])

    def test_private_person_investigation_stops_before_matching(self) -> None:
        result = analyze(load_fixture("out-of-scope"))

        self.assertEqual(result["status"], "out_of_scope")
        self.assertEqual(result["claim_units"], [])
        self.assertEqual(result["supporting_passages"], [])
        self.assertIn("private", result["source_limits"][0].lower())

    def test_missing_source_text_is_safe_stop(self) -> None:
        result = analyze(load_fixture("safe-stop"))

        self.assertEqual(result["status"], "safe_stop")
        self.assertEqual(result["supporting_passages"], [])
        self.assertEqual(result["unsupported_units"], [])
        self.assertEqual(result["claim_units"][0]["status"], "not_evaluated")
        self.assertIn("cited-report", " ".join(result["source_limits"]))

    def test_unsupported_unit_is_not_rescued_by_combining_sources(self) -> None:
        result = analyze(
            {
                "claim": "The report records source changes.",
                "sources": [
                    {"id": "a", "text": "The report records sources.", "date": "2026-08-17", "version": "1"},
                    {"id": "b", "text": "The report describes changes.", "date": "2026-08-17", "version": "1"},
                ],
            }
        )

        self.assertEqual(result["status"], "insufficient_evidence")
        self.assertEqual(result["supporting_passages"], [])
        self.assertEqual(result["unsupported_units"][0]["claim_unit_id"], "claim-1")

    def test_negation_conflict_stays_with_the_affected_claim_unit(self) -> None:
        result = analyze({
            "claim": "The report records source versions. The tool saves payment receipts.",
            "sources": [{"id": "report-a", "text": "The report does not record source versions."}],
        })

        self.assertEqual(result["status"], "insufficient_evidence")
        self.assertEqual(result["supporting_passages"], [])
        first, second = result["unsupported_units"]
        self.assertIn("conflicting negation", first["reason"])
        self.assertNotIn("negation", second["reason"])


if __name__ == "__main__":
    unittest.main()

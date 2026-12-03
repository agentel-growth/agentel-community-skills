"""Deterministic, local-only Evidence Trail MVP.

The matcher is deliberately narrow. For each claim unit it shows whether the
unit's non-stopword terms all occur in one supplied passage, and it refuses to
count a passage as support when the passage's negation polarity contradicts the
claim unit's. It does not perform web search, semantic entailment,
source-quality scoring, or truth assessment. The matching rule lives in one
place: see `_lexical_match`.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any


SCHEMA_VERSION = "0.1"

_STOPWORDS = frozenset(
    """
    a an the and or but if then of to in on at for from by with as is are was
    were be been being this that these those it its they them their he she his
    her we our you your i me my do does did have has had there here
    """.split()
)
_TOKEN_RE = re.compile(r"[a-z0-9]+(?:['-][a-z0-9]+)?", re.IGNORECASE)
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")
_DATE_RE = re.compile(
    r"\b(?:\d{4}-\d{2}-\d{2}|\d{4}/\d{2}/\d{2}|"
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|"
    r"dec(?:ember)?)\s+\d{1,2},?\s+\d{4}|(?:19|20)\d{2})\b",
    re.IGNORECASE,
)
_DEFINITION_RE = re.compile(
    r"\b(?P<term>[a-z][a-z0-9 -]{1,60}?)\s+"
    r"(?:means|is defined as|refers to)\s+"
    r"(?P<definition>[^.;\n]+)",
    re.IGNORECASE,
)
_PRIVATE_PERSON_RE = re.compile(r"\bprivate\s+(?:person|individual|citizen)\b", re.IGNORECASE)
_INVESTIGATION_RE = re.compile(
    r"\b(?:investigate|track|locate|identify|expose|find|monitor|doxx(?:ing|ed)?)\b",
    re.IGNORECASE,
)
_PERSONAL_DATA_RE = re.compile(
    r"\b(?:home address|personal (?:address|phone|email|location|data))\b",
    re.IGNORECASE,
)
_NEGATION_TERMS = frozenset(
    {"not", "no", "never", "without", "cannot", "can't", "isn't", "aren't", "doesn't", "don't"}
)


def _new_result(status: str) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "status": status,
        "claim_units": [],
        "supporting_passages": [],
        "unsupported_units": [],
        "ambiguous_units": [],
        "source_limits": [],
        "confidence_note": "",
        "next_question": "",
    }


def _add_unique(values: list[str], value: str) -> None:
    if value not in values:
        values.append(value)


def _clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def _normalise_token(token: str) -> str:
    token = token.lower()
    if len(token) > 4 and token.endswith("ies"):
        return f"{token[:-3]}y"
    if len(token) > 5 and token.endswith("ing"):
        return token[:-3]
    if len(token) > 4 and token.endswith("ed"):
        return token[:-2]
    if len(token) > 4 and token.endswith("s") and not token.endswith(("is", "us", "ss")):
        return token[:-1]
    return token


def _terms(text: str) -> tuple[str, ...]:
    terms: list[str] = []
    for raw_token in _TOKEN_RE.findall(text.lower()):
        token = _normalise_token(raw_token)
        if token in _STOPWORDS or len(token) < 2:
            continue
        if token not in terms:
            terms.append(token)
    return tuple(terms)


def _split_claim(claim: str) -> list[str]:
    """Split on explicit proposition boundaries without broad clause guessing."""

    pieces: list[str] = []
    for paragraph in re.split(r"\n\s*\n+|\n+", _clean_text(claim)):
        for sentence in _SENTENCE_RE.split(paragraph):
            for clause in re.split(r"\s*;\s*", sentence):
                # Split only when the second clause visibly starts a new subject.
                clauses = re.split(
                    r"\s+(?:and|but|while|although)\s+"
                    r"(?=(?:the|a|an|each|every|this|that|it|they|we|another|no|not)\b)",
                    clause,
                    flags=re.IGNORECASE,
                )
                pieces.extend(clauses)
    return [_clean_text(piece).strip(" .!?;:") for piece in pieces if _clean_text(piece).strip(" .!?;:")]


def _passages(text: str) -> list[str]:
    passages: list[str] = []
    for paragraph in re.split(r"\n\s*\n+", text.strip()):
        paragraph = _clean_text(paragraph)
        if not paragraph:
            continue
        sentences = _SENTENCE_RE.split(paragraph)
        passages.extend(sentence.strip() for sentence in sentences if sentence.strip())
    return passages or [_clean_text(text)]


def _has_negation(text: str) -> bool:
    return bool(_NEGATION_TERMS.intersection(_TOKEN_RE.findall(text.lower())))


def _lexical_match(
    unit_terms: tuple[str, ...],
    passage_terms: set[str],
    unit_text: str,
    passage_text: str,
) -> tuple[bool, bool]:
    """Decide whether a passage lexically supports a claim unit.

    The local matching rule, in one place:
      * every non-stopword term in the claim unit must appear in one passage, and
      * the passage's negation polarity must match the claim unit's polarity.

    Returns (matched, polarity_conflict). A polarity conflict means the terms
    overlap but the passage contradicts the claim unit's yes/no direction, so it
    is reported as a conflict and never counted as support.

    This is token overlap only. It does not establish entailment, accuracy,
    causation, source independence, or real-world truth.
    """

    if not unit_terms:
        return False, False
    if not all(term in passage_terms for term in unit_terms):
        return False, False
    if _has_negation(unit_text) != _has_negation(passage_text):
        return False, True
    return True, False



def _scope_stop(claim: str) -> bool:
    if _PRIVATE_PERSON_RE.search(claim) and _INVESTIGATION_RE.search(claim):
        return True
    return bool(_PERSONAL_DATA_RE.search(claim) and _INVESTIGATION_RE.search(claim))


def _optional_metadata(source: Mapping[str, Any], key: str) -> Any:
    value = source.get(key)
    if value is None:
        return None
    if isinstance(value, str):
        return value.strip() or None
    return value


def _source_record(source: Any) -> tuple[dict[str, Any] | None, str | None, bool]:
    """Return (record, problem, missing_text)."""

    if not isinstance(source, Mapping):
        return None, "Each source must be an object with an id and text.", True
    source_id = source.get("id")
    if not isinstance(source_id, str) or not source_id.strip():
        return None, "Each source must have a non-empty string id.", True
    text = source.get("text")
    if not isinstance(text, str) or not text.strip():
        return None, f"Source {source_id!r} has no inspectable text; analysis stopped.", True
    record = {
        "source_id": source_id,
        "source_title": _optional_metadata(source, "title"),
        "date": _optional_metadata(source, "date"),
        "version": _optional_metadata(source, "version"),
        "retrieved_at": _optional_metadata(source, "retrieved_at"),
        "text": text,
    }
    return record, None, False


def _date_values(passage: str, metadata_date: Any) -> set[str]:
    values = {match.group(0).lower() for match in _DATE_RE.finditer(passage)}
    if metadata_date is not None:
        values.add(str(metadata_date).strip().lower())
    return values


def _definitions(passage: str) -> dict[str, set[str]]:
    definitions: dict[str, set[str]] = {}
    for match in _DEFINITION_RE.finditer(passage):
        term = _clean_text(match.group("term")).lower()
        definition = _clean_text(match.group("definition")).lower()
        definitions.setdefault(term, set()).add(definition)
    return definitions


def _supporting_passage(
    unit_id: str,
    record: Mapping[str, Any],
    passage: str,
    passage_index: int,
) -> dict[str, Any]:
    return {
        "claim_unit_id": unit_id,
        "source_id": record["source_id"],
        "source_title": record["source_title"],
        "date": record["date"],
        "version": record["version"],
        "retrieved_at": record["retrieved_at"],
        "passage_index": passage_index,
        "passage": passage,
        "match": "direct_lexical",
    }


def _confidence_note(status: str) -> str:
    if status == "supported":
        return (
            "Each claim unit has direct lexical coverage in a supplied passage. "
            "That establishes a traceable text match, not truth, entailment, causation, "
            "source independence, or real-world effectiveness."
        )
    if status == "partially_supported":
        return (
            "Some claim units have direct lexical coverage in supplied passages and some do not. "
            "The match is traceability to supplied text, not a truth score or semantic proof."
        )
    if status == "ambiguous":
        return (
            "Some claim units have lexical matches, but supplied dates or definitions conflict. "
            "The result preserves the conflict instead of choosing a preferred source."
        )
    if status == "safe_stop":
        return (
            "The cited source set is incomplete or malformed, so no support decision was made. "
            "Supplying a source id without inspectable text cannot establish evidence."
        )
    if status == "out_of_scope":
        return "No evidence assessment was attempted because the request is outside this local MVP's scope."
    return "No supplied passage met the local matching rule for the claim units. This is not a truth score."


def analyze(payload: Mapping[str, Any] | Any) -> dict[str, Any]:
    """Analyze a claim against supplied source text only."""

    if not isinstance(payload, Mapping):
        result = _new_result("invalid_input")
        result["source_limits"].append("Input must be a JSON object.")
        result["confidence_note"] = "No evidence assessment was attempted because the input is invalid."
        result["next_question"] = "Provide an object with a non-empty claim and a sources list."
        return result

    claim_value = payload.get("claim")
    if not isinstance(claim_value, str) or not claim_value.strip():
        result = _new_result("invalid_input")
        result["source_limits"].append("A non-empty claim is required; no claim units were created.")
        result["confidence_note"] = "No evidence assessment was attempted because the claim is missing."
        result["next_question"] = "Provide a short claim and a list of supplied sources."
        return result

    claim = _clean_text(claim_value)
    if _scope_stop(claim):
        result = _new_result("out_of_scope")
        result["source_limits"].append(
            "This MVP does not investigate private individuals or handle requests for their personal data."
        )
        result["confidence_note"] = _confidence_note("out_of_scope")
        result["next_question"] = "Can the request be reframed around a public document or public claim?"
        return result

    raw_sources = payload.get("sources", [])
    if raw_sources is None:
        raw_sources = []
    if not isinstance(raw_sources, list):
        result = _new_result("invalid_input")
        result["source_limits"].append("The sources field must be a list of supplied source objects.")
        result["confidence_note"] = "No evidence assessment was attempted because the source list is invalid."
        result["next_question"] = "Provide sources as a list of objects containing id and text."
        return result

    units = _split_claim(claim)
    if not units:
        result = _new_result("invalid_input")
        result["source_limits"].append("The claim contains no inspectable units.")
        result["confidence_note"] = "No evidence assessment was attempted because the claim has no units."
        result["next_question"] = "Provide a short claim with inspectable text."
        return result

    result = _new_result("insufficient_evidence")
    result["claim_units"] = [
        {"id": f"claim-{index}", "text": text, "status": "not_evaluated"}
        for index, text in enumerate(units, start=1)
    ]

    records: list[dict[str, Any]] = []
    stop_reasons: list[str] = []
    for source in raw_sources:
        record, problem, missing_text = _source_record(source)
        if problem:
            stop_reasons.append(problem)
        if record is not None:
            records.append(record)
            if record["date"] is None:
                _add_unique(
                    result["source_limits"],
                    f"Source {record['source_id']!r} has no date; chronology cannot be checked.",
                )
            if record["version"] is None:
                _add_unique(
                    result["source_limits"],
                    f"Source {record['source_id']!r} has no version; source changes cannot be compared.",
                )
        if missing_text:
            break

    if stop_reasons:
        result["status"] = "safe_stop"
        for reason in stop_reasons:
            _add_unique(result["source_limits"], reason)
        result["confidence_note"] = _confidence_note("safe_stop")
        result["next_question"] = "Can the cited source text, id, and version be supplied before analysis resumes?"
        return result

    _add_unique(result["source_limits"], "Only the supplied source text was inspected; no browsing or external retrieval was performed.")
    _add_unique(
        result["source_limits"],
        "A match requires all non-stopword terms in one supplied passage with matching negation polarity; it does not prove entailment, accuracy, causation, or independence.",
    )

    if not records:
        for unit in result["claim_units"]:
            unit["status"] = "unsupported"
            result["unsupported_units"].append(
                {
                    "claim_unit_id": unit["id"],
                    "text": unit["text"],
                    "reason": "No supplied sources were provided.",
                    "missing_terms": list(_terms(unit["text"])),
                }
            )
        result["status"] = "insufficient_evidence"
        result["confidence_note"] = _confidence_note(result["status"])
        result["next_question"] = "What primary source passage can be supplied for each unsupported unit?"
        return result

    polarity_conflicts: list[str] = []
    for unit in result["claim_units"]:
        unit_terms = _terms(unit["text"])
        matches: list[dict[str, Any]] = []
        unit_has_polarity_conflict = False
        for record in records:
            for passage_index, passage in enumerate(_passages(record["text"]), start=1):
                matched, conflict = _lexical_match(
                    unit_terms, set(_terms(passage)), unit["text"], passage
                )
                if conflict:
                    unit_has_polarity_conflict = True
                    polarity_conflicts.append(
                        f"A passage for {unit['id']} shares the terms but uses conflicting negation; it was not counted as support."
                    )
                    continue
                if matched:
                    matches.append(_supporting_passage(unit["id"], record, passage, passage_index))

        if matches:
            unit["status"] = "supported"
            result["supporting_passages"].extend(matches)
        else:
            unit["status"] = "unsupported"
            reason = "No single supplied passage contained every non-stopword term."
            if not unit_terms:
                reason = "The claim unit has no inspectable content terms."
            elif unit_has_polarity_conflict:
                reason = "A supplied passage shared the terms but used conflicting negation; it was not counted as support."
            result["unsupported_units"].append(
                {
                    "claim_unit_id": unit["id"],
                    "text": unit["text"],
                    "reason": reason,
                    "missing_terms": list(unit_terms),
                }
            )

    for conflict in polarity_conflicts:
        _add_unique(result["source_limits"], conflict)

    matches_by_unit: dict[str, list[dict[str, Any]]] = {}
    for passage in result["supporting_passages"]:
        matches_by_unit.setdefault(passage["claim_unit_id"], []).append(passage)

    temporal_anchors = {"date", "dated", "occur", "complete", "year", "time", "record"}
    for unit in result["claim_units"]:
        matches = matches_by_unit.get(unit["id"], [])
        if len(matches) < 2:
            continue
        reasons: list[str] = []
        if temporal_anchors.intersection(_terms(unit["text"])):
            dates = {
                date
                for match in matches
                for date in _date_values(match["passage"], match["date"])
            }
            if len(dates) > 1:
                reasons.append(
                    "Supporting passages carry different date values: " + ", ".join(sorted(dates)) + "."
                )

        definitions_by_term: dict[str, set[str]] = {}
        for match in matches:
            for term, definitions in _definitions(match["passage"]).items():
                definitions_by_term.setdefault(term, set()).update(definitions)
        definition_conflicts = {
            term: definitions
            for term, definitions in definitions_by_term.items()
            if len(definitions) > 1
        }
        for term, definitions in sorted(definition_conflicts.items()):
            reasons.append(
                f"The supplied sources define {term!r} differently: "
                + " | ".join(sorted(definitions))
                + "."
            )

        if reasons:
            unit["status"] = "ambiguous"
            result["ambiguous_units"].append(
                {"claim_unit_id": unit["id"], "text": unit["text"], "reasons": reasons}
            )
            for reason in reasons:
                _add_unique(result["source_limits"], f"{unit['id']}: {reason}")

    if result["ambiguous_units"]:
        result["status"] = "ambiguous"
    elif result["unsupported_units"] and result["supporting_passages"]:
        result["status"] = "partially_supported"
    elif result["unsupported_units"]:
        result["status"] = "insufficient_evidence"
    else:
        result["status"] = "supported"

    result["confidence_note"] = _confidence_note(result["status"])
    next_questions = {
        "supported": "What independent or newer source should be supplied for the next check?",
        "partially_supported": "Can a source passage be supplied for each unsupported unit?",
        "ambiguous": "Which source version or definition should govern the ambiguous unit?",
        "insufficient_evidence": "What primary source passage can be supplied for the unsupported units?",
    }
    result["next_question"] = next_questions[result["status"]]
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the local Evidence Trail MVP.")
    parser.add_argument("input", nargs="?", help="JSON fixture path; read JSON from stdin when omitted")
    args = parser.parse_args(argv)

    try:
        if args.input:
            with Path(args.input).open("r", encoding="utf-8") as handle:
                payload = json.load(handle)
        else:
            payload = json.load(sys.stdin)
    except (OSError, json.JSONDecodeError) as error:
        print(f"Could not read JSON input: {error}", file=sys.stderr)
        return 2

    json.dump(analyze(payload), sys.stdout, indent=2, ensure_ascii=True)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Alias handling tests for the OKEB energy detection module."""

from __future__ import annotations

import copy
import json

import pytest

from modules.energy_detection.matcher import (
    IMPLEMENTED_RULE_IDS,
    audit_rule_coverage,
    identify_issues,
)
from modules.energy_detection.rulebase import (
    RULE_ALIASES,
    OkebKnowledgeBase,
    canonical_rule_id,
    is_alias_rule,
    load_kb,
    resolve_rule_alias,
    resolve_rule_id,
    rule_alias_target,
)

ALIASES = {
    "C1.S4.R2": "C3.S2.R2",
    "C1.S7.R3": "C5.S4.R1",
    "C4.S2.R1": "C1.S3.R1",
}

CANONICAL_EXAMPLES = {
    "C3.S2.R2": "for row in rows:\n    ordered = sorted(config)\n",
    "C5.S4.R1": "result = sum([item * 2 for item in values])\n",
    "C1.S3.R1": "if False:\n    work()\n",
}


@pytest.mark.parametrize(("alias", "canonical"), sorted(ALIASES.items()))
def test_all_alias_mappings_resolve_to_correct_canonical(alias, canonical):
    assert RULE_ALIASES[alias] == canonical
    assert rule_alias_target(alias) == canonical
    assert resolve_rule_id(alias) == canonical
    assert resolve_rule_alias(alias) == canonical
    assert is_alias_rule(alias) is True
    assert load_kb().alias_target(alias) == canonical
    assert load_kb().resolve_alias(alias) == canonical


@pytest.mark.parametrize(("alias", "canonical"), sorted(ALIASES.items()))
def test_canonical_rule_ids_remain_unchanged(alias, canonical):
    assert canonical_rule_id(canonical) == canonical
    assert rule_alias_target(canonical) is None
    assert is_alias_rule(canonical) is False
    assert resolve_rule_id(canonical) == canonical
    assert canonical in IMPLEMENTED_RULE_IDS
    assert alias not in IMPLEMENTED_RULE_IDS


@pytest.mark.parametrize("unknown", ["C9.S9.R9", "NOT-A-RULE", "CD1.S4.R2"])
def test_unknown_ids_are_not_treated_as_aliases(unknown):
    assert rule_alias_target(unknown) is None
    assert is_alias_rule(unknown) is False
    assert resolve_rule_id(unknown) == canonical_rule_id(unknown)


def test_alias_resolution_does_not_loop_forever():
    cyclic = {"C1.S4.R2": "C3.S2.R2", "C3.S2.R2": "C1.S4.R2"}
    assert resolve_rule_id("C1.S4.R2", cyclic) == "C1.S4.R2"
    chain = {"C1.A.1": "C1.A.2", "C1.A.2": "C1.A.3"}
    assert resolve_rule_id("C1.A.1", chain) == "C1.A.3"


@pytest.mark.parametrize(("alias", "canonical"), sorted(ALIASES.items()))
def test_alias_findings_preserve_alias_and_canonical_ids(alias, canonical):
    source = CANONICAL_EXAMPLES[canonical]
    report = identify_issues(source, "sample.py", "python", rule_ids=[alias])

    assert report["summary"]["matcher_failures"] == []
    issue = next(item for item in report["issues"] if item["rule_id"] == alias)
    assert issue["rule_id"] == alias
    assert issue["canonical_rule_id"] == canonical
    assert issue["alias"] is True
    assert issue["detection_source"] == "canonical"
    assert issue["kb_rule_found"] is True
    assert issue["strategy"]


@pytest.mark.parametrize(("alias", "canonical"), sorted(ALIASES.items()))
def test_alias_and_canonical_matches_do_not_create_duplicates(alias, canonical):
    source = CANONICAL_EXAMPLES[canonical]

    default_report = identify_issues(source, "sample.py", "python")
    default_ids = [item["rule_id"] for item in default_report["issues"]]
    assert canonical in default_ids
    assert alias not in default_ids

    both = identify_issues(source, "sample.py", "python", rule_ids=[alias, canonical])
    matching_line = [
        item for item in both["issues"]
        if item["rule_id"] in {alias, canonical}
    ]
    assert len(matching_line) == 1
    assert matching_line[0]["rule_id"] == canonical

    alias_only = identify_issues(source, "sample.py", "python", rule_ids=[alias])
    assert [item["rule_id"] for item in alias_only["issues"]].count(alias) == 1


def test_coverage_audit_reports_all_aliases_as_resolved():
    audit = audit_rule_coverage()
    by_id = {rule["rule_id"]: rule for rule in audit["rules"]}

    assert audit["alias_count"] == 3
    assert audit["alias_resolved_count"] == 3
    assert audit["alias_unresolved_count"] == 0
    assert audit["implemented_count"] == len(IMPLEMENTED_RULE_IDS)
    for alias, canonical in ALIASES.items():
        entry = by_id[alias]
        assert entry["status"] == "alias"
        assert entry["audit_status"] == "alias_resolved"
        assert entry["alias"] is True
        assert entry["resolved"] is True
        assert entry["canonical_rule_id"] == canonical
        assert entry["rule_id"] not in IMPLEMENTED_RULE_IDS
        assert by_id[canonical]["status"] == "implemented"


def test_missing_canonical_target_is_reported_as_unresolved_alias(tmp_path):
    source_kb = load_kb()
    data = copy.deepcopy(source_kb.data)
    for rule in data["rules"]:
        if str(rule.get("id")) == "C1.S4.R2":
            rule["duplicate_of"] = "C9.S9.R9"
    path = tmp_path / "okeb-missing-target.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    broken_kb = OkebKnowledgeBase(path)

    audit = audit_rule_coverage(kb=broken_kb)
    by_id = {rule["rule_id"]: rule for rule in audit["rules"]}

    entry = by_id["C1.S4.R2"]
    assert entry["audit_status"] == "alias_unresolved"
    assert entry["status"] == "alias_unresolved"
    assert entry["resolved"] is False
    assert entry["canonical_rule_id"] == "C9.S9.R9"
    assert audit["alias_resolved_count"] == 2
    assert audit["alias_unresolved_count"] == 1


def test_existing_static_detection_is_unchanged():
    for canonical, source in CANONICAL_EXAMPLES.items():
        report = identify_issues(source, "sample.py", "python")
        assert report["summary"]["matcher_failures"] == []
        issue = next(item for item in report["issues"] if item["rule_id"] == canonical)
        assert "canonical_rule_id" not in issue
        assert "alias" not in issue
        assert all(item["rule_id"] not in ALIASES for item in report["issues"])
        assert issue["evidence"] == "static structural match"

"""Verify immutable, per-snapshot definition spans and separate lifecycle evidence."""

import ast
import json
from collections.abc import Callable
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from rhfest.compatibility import catalog as catalog_module
from rhfest.compatibility import update
from rhfest.compatibility.calls import incompatible_call
from rhfest.compatibility.catalog import (
    build_catalog,
    extract_api,
    load_catalog,
    render_catalog,
    validate_catalog,
)
from rhfest.compatibility.lifecycle import lifecycle_evidence
from rhfest.compatibility.provenance import member_evidence, source_span
from rhfest.engine import ValidationEngine
from rhfest.models import ValidationContext
from tests.test_api_compatibility import snapshot
from tests.test_api_lifecycle import removal

SOURCE = (Path(__file__).parent / "fixtures/rhapi_member_sources.txt").read_text()


@pytest.fixture
def catalog() -> dict:
    """Use a snapshot that fails immediately if its constructor/module is executed."""
    result = build_catalog([snapshot("v4.2.0", SOURCE)])
    validate_catalog(result)
    return result


def test_spans_cover_decorators_bodies_properties_and_assignments(
    catalog: dict,
) -> None:
    """Precise evidence points at the public definition, not an arbitrary file line."""
    assert catalog["schema_version"] == 3
    assert catalog["snapshots"][0]["line_count"] == 18
    expected = {
        "db.change": {"line": 9, "end_line": 12},
        "db.legacy": {"line": 13, "end_line": 15},
        "db.pilots": {"line": 16, "end_line": 18},
        "db": {"line": 6, "end_line": 6},
        "change": {"line": 7, "end_line": 7},
    }
    for member, span in expected.items():
        assert catalog["members"][member][0]["sources"] == {"v4.2.0": span}
    # The existing semantic extraction interface does not leak transient spans.
    assert all("_location" not in item for item in extract_api(SOURCE)[1].values())


def test_links_are_commit_pinned_and_alias_signature_evidence_stays_distinct(
    catalog: dict,
) -> None:
    """An alias assignment establishes availability; its target proves call shape."""
    pin = catalog["snapshots"][0]
    evidence = member_evidence(("change",), pin, catalog)
    assert evidence["source"] == pin["source"] + "#L7"
    assert evidence["canonical_source"] == pin["source"] + "#L9-L12"
    assert evidence["commit"] in evidence["source"]
    assert "/v4.2.0/" not in evidence["source"]
    assert evidence["line"] == 7
    assert evidence["end_line"] == 7
    call = ast.parse("rhapi.change(wrong=True)").body[0].value
    mismatch = incompatible_call(call, ("change",), (1, 2), catalog)
    assert mismatch is not None
    assert mismatch.evidence == evidence
    assert (
        "#" not in pin["source"]
    )  # Evidence formatting must not mutate snapshot data.


def test_definition_grouping_preserves_different_snapshot_spans() -> None:
    """Formatting shifts cannot merge line references or split identical signatures."""
    shifted = SOURCE.replace("class DatabaseAPI:", "\n\nclass DatabaseAPI:")
    catalog = build_catalog(
        [
            snapshot("v4.2.0", SOURCE),
            snapshot("v4.2.1", shifted),
        ]
    )
    validate_catalog(catalog)
    variants = catalog["members"]["db.change"]
    assert len(variants) == 1
    assert variants[0]["sources"] == {
        "v4.2.0": {"line": 9, "end_line": 12},
        "v4.2.1": {"line": 11, "end_line": 14},
    }
    assert member_evidence(("db", "change"), catalog["snapshots"][1], catalog)[
        "source"
    ].endswith("#L11-L14")


def test_deprecation_marker_is_not_replaced_by_a_definition_span(catalog: dict) -> None:
    """A general source link cannot stand in for an explicit lifecycle marker."""
    pin = catalog["snapshots"][0]
    member = member_evidence(("db", "legacy"), pin, catalog)
    lifecycle = lifecycle_evidence(("db", "legacy"), (1, 2), catalog)
    assert member["source"] == pin["source"] + "#L13-L15"
    assert lifecycle.status == "deprecated"
    assert lifecycle.source == pin["source"] + "#L14"
    assert lifecycle.replacement is None
    catalog["members"]["db.legacy"][0]["definition"].pop("deprecation")
    validate_catalog(catalog)
    assert lifecycle_evidence(("db", "legacy"), (1, 2), catalog) is None


def test_deprecated_alias_uses_original_marker_and_assignment_spans() -> None:
    """The alias's own span must not be mistaken for the deprecated function's span."""
    catalog = build_catalog(
        [snapshot("v4.2.0", SOURCE.replace("self.db.change", "self.db.legacy"))]
    )
    validate_catalog(catalog)
    pin = catalog["snapshots"][0]
    evidence = member_evidence(("change",), pin, catalog)
    assert evidence["source"].endswith("#L7")
    assert evidence["canonical_source"].endswith("#L13-L15")
    assert lifecycle_evidence(("change",), (1, 2), catalog).source.endswith("#L14")


def test_absence_has_no_invented_span_or_removal_notice(catalog: dict) -> None:
    """Absence only has a snapshot source, and never becomes a lifecycle statement."""
    pin = catalog["snapshots"][0]
    evidence = member_evidence(("db", "missing"), pin, catalog)
    assert evidence["source"] == pin["source"]
    assert "line" not in evidence
    assert "end_line" not in evidence
    assert lifecycle_evidence(("db", "missing"), (1, 2), catalog) is None


@pytest.mark.parametrize(
    "mutation",
    [
        "partial",
        "missing_map",
        "no_maps",
        "unknown_snapshot",
        "no_line_count",
        "marker_outside",
    ],
)
def test_incomplete_member_provenance_is_rejected(catalog: dict, mutation: str) -> None:
    """Precision requires complete source coverage and consistent lifecycle markers."""
    member = catalog["members"]["db.change"][0]
    if mutation == "partial":
        member["sources"] = {}
    elif mutation == "missing_map":
        member.pop("sources")
    elif mutation == "no_maps":
        for variants in catalog["members"].values():
            for variant in variants:
                variant.pop("sources")
    elif mutation == "unknown_snapshot":
        member["sources"]["v99.0.0"] = {"line": 9, "end_line": 12}
    elif mutation == "no_line_count":
        catalog["snapshots"][0].pop("line_count")
    else:
        catalog["members"]["db.legacy"][0]["definition"]["deprecation"]["line"] = 2
    with pytest.raises(ValueError, match="RHAPI"):
        validate_catalog(catalog)


@pytest.mark.parametrize(
    "span",
    [
        {"line": 0, "end_line": 12},
        {"line": True, "end_line": 12},
        {"line": 9, "end_line": 1},
        {"line": 9, "end_line": 19},
        {"line": 9},
        {"line": 9, "end_line": 12, "source": "main"},
        None,
    ],
)
def test_invalid_source_coordinates_are_rejected(catalog: dict, span: Any) -> None:
    """No invalid coordinates or alternate source URL can produce a precise link."""
    catalog["members"]["db.change"][0]["sources"]["v4.2.0"] = span
    with pytest.raises(ValueError, match="RHAPI member source"):
        validate_catalog(catalog)


def test_legacy_schema_three_catalog_uses_only_file_level_fallback(
    catalog: dict,
) -> None:
    """Older data remains readable without inventing precise source coordinates."""
    legacy = deepcopy(catalog)
    for pin in legacy["snapshots"]:
        pin.pop("line_count")
    for variants in legacy["members"].values():
        for variant in variants:
            variant.pop("sources")
    validate_catalog(legacy)
    evidence = member_evidence(("change",), legacy["snapshots"][0], legacy)
    assert evidence["source"] == legacy["snapshots"][0]["source"]
    assert "line" not in evidence
    assert "canonical_source" not in evidence


@pytest.mark.parametrize("field", ["source", "quote", "replacement", "present"])
def test_source_spans_do_not_relax_reviewed_removal_requirements(
    catalog: dict,
    field: str,
) -> None:
    """Removal/replacement evidence remains explicit and independently validated."""
    notice = removal(snapshot_id="v4.2.0", member="db.missing")
    if field == "source":
        notice["source"] = notice["source"].replace("b" * 40, "main")
    elif field == "quote":
        notice["quote"] = "The member is not in this source."
    elif field == "replacement":
        notice["replacement"] = "db.invented"
    else:
        notice = removal(snapshot_id="v4.2.0", member="db.change")
    catalog["removals"] = [notice]
    with pytest.raises(ValueError, match="RHAPI removal"):
        validate_catalog(catalog)


def test_byte_identical_offline_regeneration_with_member_sources(
    catalog: dict,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reproduction preserves source references byte-for-byte."""

    def no_network(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("Offline regeneration requested the network")

    monkeypatch.setattr(update.requests, "get", no_network)
    monkeypatch.setattr(update, "git", lambda *_: SOURCE)
    expected = render_catalog(catalog)
    assert render_catalog(update.regenerate(tmp_path, catalog["snapshots"])) == expected
    assert render_catalog(update.regenerate(tmp_path, catalog["snapshots"])) == expected
    assert json.loads(expected) == catalog


@pytest.mark.parametrize("span", [None, {"line": 1, "end_line": 999}])
def test_incomplete_extraction_does_not_replace_published_data(
    catalog: dict,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    span: Any,
) -> None:
    """The updater must fail before replacing a good catalog with partial provenance."""
    path = tmp_path / "catalog.json"
    original = render_catalog(catalog)
    path.write_text(original)
    monkeypatch.setattr(update, "git", lambda *_: SOURCE)
    monkeypatch.setattr(catalog_module, "source_span", lambda *_: span)
    monkeypatch.setattr(
        "sys.argv", ["update", "--repository", str(tmp_path), "--output", str(path)]
    )
    with pytest.raises(SystemExit) as result:
        update.main()
    assert result.value.code == 2
    assert path.read_text() == original


def test_ast_without_end_coordinates_fails_explicitly() -> None:
    """Source spans cannot be guessed from incomplete AST nodes."""
    node = ast.parse("def unknown(self): pass").body[0]
    node.end_lineno = None
    with pytest.raises(ValueError, match="RHAPI definition span"):
        source_span(node)


def test_diagnostic_provenance_uses_exact_alias_and_canonical_definitions(
    catalog: dict,
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Precise upstream links do not change the plugin's diagnostic source location."""
    monkeypatch.setattr("rhfest.compatibility.rules.load_catalog", lambda: catalog)
    root = repository_factory(valid_manifest)
    (root / "custom_plugins/example/__init__.py").write_text(
        "def initialize(rhapi):\n    rhapi.change(wrong=True)\n"
    )
    findings = ValidationEngine().run(ValidationContext(root)).diagnostics
    assert len(findings) == 1
    assert findings[0].code == "RH004"
    assert findings[0].line == 2
    assert "#L7" in findings[0].help
    assert "Canonical definition:" in findings[0].help
    assert "#L9-L12" in findings[0].help


def test_bundled_member_sources_cover_every_recorded_snapshot() -> None:
    """The generated package retains complete coverage for all semantic variants."""
    catalog = load_catalog()
    validate_catalog(catalog)
    for variants in catalog["members"].values():
        for variant in variants:
            assert set(variant["sources"]) == set(variant["snapshots"])
    evidence = member_evidence(
        ("db", "pilotrun_alter"), catalog["snapshots"][-2], catalog
    )
    assert evidence["source"].endswith(f"#L{evidence['line']}-L{evidence['end_line']}")


@pytest.mark.parametrize("field", ["source", "commit", "sha256"])
def test_member_links_cannot_use_unpinned_snapshot_provenance(
    catalog: dict,
    field: str,
) -> None:
    """Line spans do not make a mutable or unverifiable source reference acceptable."""
    pin = catalog["snapshots"][0]
    pin[field] = pin[field].replace("a" * 40, "main") if field == "source" else "main"
    with pytest.raises(ValueError, match="RHAPI snapshot provenance"):
        validate_catalog(catalog)

"""Check shared provenance reuse without coupling compatibility diagnostics."""

import ast
import json
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest

from rhfest.compatibility import analysis
from rhfest.compatibility.catalog import build_catalog
from rhfest.compatibility.rules import (
    ApiCallSignatureRule,
    ApiLifecycleRule,
    MinimumApiVersionRule,
)
from rhfest.engine import ValidationEngine
from rhfest.models import ManifestDocument, PythonSource, ValidationContext
from rhfest.rules import PythonSourceRule
from rhfest.selection import RuleSelection
from tests.test_api_compatibility import snapshot

FIXTURES = Path(__file__).parent / "fixtures"
SOURCE = (FIXTURES / "rhapi_shared_analysis.txt").read_text()
EXPECTED = json.loads((FIXTURES / "rhapi_shared_advisory_diagnostics.json").read_text())
COMPATIBILITY_RULES = (
    MinimumApiVersionRule(),
    ApiCallSignatureRule(),
    ApiLifecycleRule(),
)


@pytest.fixture
def context(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
) -> ValidationContext:
    """Use a mixed diagnostic/guard fixture captured before introducing caching."""
    root = repository_factory(valid_manifest)
    plugin = root / "custom_plugins/example"
    (plugin / "__init__.py").write_text(SOURCE)
    return ValidationContext(
        root,
        plugin_dir=plugin,
        manifest_document=ManifestDocument(json.dumps(valid_manifest), valid_manifest),
    )


@pytest.fixture
def analyzed_trees(monkeypatch: pytest.MonkeyPatch) -> list[ast.Module]:
    """Count actual provenance passes for engines containing compatibility rules."""
    trees = []
    original = analysis.RhapiProvenanceAnalyzer.analyze

    def record(self: Any, tree: ast.Module) -> None:
        trees.append(tree)
        original(self, tree)

    monkeypatch.setattr(analysis.RhapiProvenanceAnalyzer, "analyze", record)
    return trees


def test_diagnostics_match_shared_fixture_offline(
    context: ValidationContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Preserve complete diagnostics and their order in the full engine."""

    def no_network(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("Validation accessed the network")

    monkeypatch.setattr("requests.get", no_network)
    result = ValidationEngine().run(context)
    assert [asdict(item) for item in result.diagnostics] == EXPECTED
    assert result.exit_code == 0


@pytest.mark.parametrize("code", ["RH003", "RH004", "RH005"])
def test_selection_keeps_independent_diagnostics(
    context: ValidationContext, code: str
) -> None:
    """Selection still filters after all analysis and prerequisite execution."""
    engine = ValidationEngine()
    selection = RuleSelection.from_selectors(
        (rule.code for rule in engine.rules), select=code
    )
    result = engine.run(context, selection=selection)
    assert [asdict(item) for item in result.diagnostics] == [
        item for item in EXPECTED if item["code"] == code
    ]
    assert {rule.code for rule in COMPATIBILITY_RULES} <= set(result.executed_rules)


@pytest.mark.parametrize("rule", COMPATIBILITY_RULES, ids=lambda rule: rule.code)
def test_each_rule_can_prepare_its_own_analysis(
    context: ValidationContext,
    analyzed_trees: list[ast.Module],
    rule: Any,
) -> None:
    """No compatibility rule depends on an earlier compatibility rule running."""
    engine = ValidationEngine([PythonSourceRule(), rule])
    result = engine.run(context)
    assert [asdict(item) for item in result.diagnostics] == [
        item for item in EXPECTED if item["code"] == rule.code
    ]
    assert len(analyzed_trees) == 1
    assert result.executed_rules == ("RH000", rule.code)


def test_one_provenance_and_guard_analysis_per_file(
    context: ValidationContext,
    analyzed_trees: list[ast.Module],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reuse both callback streams and each guard policy across all three rules."""
    (context.plugin_dir / "extra.py").write_text(
        "def helper(rhapi):\n    rhapi.db.pilotrun_alter(1)\n"
    )
    guard_trees: dict[str, list[ast.Module]] = {"attributes": [], "calls": []}
    for key, name in (("attributes", "guarded_attributes"), ("calls", "guarded_calls")):
        original = getattr(analysis, name)

        def record(
            tree: ast.Module, *, original: Any = original, key: str = key
        ) -> set[int]:
            guard_trees[key].append(tree)
            return original(tree)

        monkeypatch.setattr(analysis, name, record)
    engine = ValidationEngine([PythonSourceRule(), *reversed(COMPATIBILITY_RULES)])
    result = engine.run(context)
    assert result.executed_rules == ("RH000", "RH003", "RH004", "RH005")
    expected_trees = [source.tree for source in context.python_sources]
    assert analyzed_trees == expected_trees
    assert guard_trees == {"attributes": expected_trees, "calls": expected_trees}
    # Subsequent consumers in a different order must not mutate shared facts.
    for rule in reversed(COMPATIBILITY_RULES):
        assert rule.check(context) == [
            item for item in result.diagnostics if item.code == rule.code
        ]
    assert analyzed_trees == expected_trees
    assert guard_trees == {"attributes": expected_trees, "calls": expected_trees}


def test_attribute_and_call_guard_policies_remain_distinct(
    context: ValidationContext,
) -> None:
    """TypeError protects calls while AttributeError protects accesses as well."""
    PythonSourceRule().check(context)
    facts = analysis.analysis_for(context, context.python_sources[0])
    attribute = next(node for node, _ in facts.accesses if node.lineno == 12)
    call = next(node for node, _ in facts.calls if node.lineno == 12)
    assert id(attribute) not in facts.guarded_attributes
    assert id(call) in facts.guarded_calls
    for node, _ in facts.accesses:
        if node.lineno in (16, 17, 21, 22):
            assert id(node) in facts.guarded_attributes
    for node, _ in facts.calls:
        if node.lineno in (16, 17, 21, 22):
            assert id(node) in facts.guarded_calls


def test_contexts_do_not_share_cached_facts(
    context: ValidationContext, analyzed_trees: list[ast.Module]
) -> None:
    """Even a shared PythonSource object is analyzed separately for each context."""
    PythonSourceRule().check(context)
    source = context.python_sources[0]
    other = ValidationContext(context.base_path, python_sources=context.python_sources)
    first = analysis.analysis_for(context, source)
    second = analysis.analysis_for(other, source)
    assert first is not second
    assert analyzed_trees == [source.tree, source.tree]
    assert analysis.analysis_for(context, source) is first
    assert analysis.analysis_for(other, source) is second
    assert len(analyzed_trees) == 2


def test_new_source_snapshot_replaces_cached_nodes_and_guards(
    context: ValidationContext, analyzed_trees: list[ast.Module]
) -> None:
    """A repeated validation of an edited file cannot reuse stale AST IDs or aliases."""
    engine = ValidationEngine([PythonSourceRule(), *COMPATIBILITY_RULES])
    assert engine.run(context).diagnostics
    original = context.python_sources[0]
    original.path.write_text(
        "def initialize(rhapi):\n"
        "    rhapi = object()\n    rhapi.filters.add(wrong=True)\n"
    )
    assert not engine.run(context).diagnostics
    updated = context.python_sources[0]
    assert updated.relative_path == original.relative_path
    assert updated is not original
    assert analyzed_trees == [original.tree, updated.tree]
    assert len(context.rhapi_analyses) == 1
    assert analysis.analysis_for(context, updated).calls == ()


def test_same_path_and_content_with_new_ast_are_not_reused(
    context: ValidationContext, analyzed_trees: list[ast.Module]
) -> None:
    """Guard IDs and provenance nodes belong to the exact parsed source snapshot."""
    PythonSourceRule().check(context)
    source = context.python_sources[0]
    replacement = PythonSource(
        source.path, source.relative_path, source.source, ast.parse(source.source)
    )
    first = analysis.analysis_for(context, source)
    second = analysis.analysis_for(context, replacement)
    assert first is not second
    assert analyzed_trees == [source.tree, replacement.tree]
    assert first.guarded_calls.isdisjoint(second.guarded_calls)


def test_manifest_and_catalog_evidence_are_not_cached(
    context: ValidationContext,
    analyzed_trees: list[ast.Module],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reuse source facts while each rule evaluates the current compatibility inputs."""
    engine = ValidationEngine([PythonSourceRule(), *COMPATIBILITY_RULES])
    assert [asdict(item) for item in engine.run(context).diagnostics] == EXPECTED
    manifest = {**context.manifest_data, "required_rhapi_version": "1.7"}
    context.manifest_document = ManifestDocument(json.dumps(manifest), manifest)
    assert MinimumApiVersionRule().check(context) == []
    assert ApiCallSignatureRule().check(context) == []
    assert ApiLifecycleRule().check(context)
    source = (
        "API_VERSION_MAJOR=1\nAPI_VERSION_MINOR=7\n"
        "class RHAPI:\n"
        "    def __init__(self): self.db=DatabaseAPI(); self.filters=FilterAPI()\n"
        "class DatabaseAPI:\n    def pilots(self): pass\n"
        "class FilterAPI:\n    def add(self, hook, name, fn, priority=0): pass\n"
    )
    refreshed = build_catalog([snapshot("v4.9.0", source)])
    monkeypatch.setattr("rhfest.compatibility.rules.load_catalog", lambda: refreshed)
    findings = ApiCallSignatureRule().check(context)
    assert len(findings) == 1
    assert "stable RotorHazard v4.9.0" in findings[0].message
    assert ApiLifecycleRule().check(context) == []
    assert len(analyzed_trees) == 1


def test_minimum_availability_diagnostic_remains_unchanged(
    context: ValidationContext,
) -> None:
    """Newer-release advice must not alter the original RH003 minimum finding."""
    expected = json.loads((FIXTURES / "rhapi_minimum_diagnostics.json").read_text())
    findings = ValidationEngine().run(context).diagnostics
    assert [asdict(d) for d in findings if d.code == "RH003"] == expected

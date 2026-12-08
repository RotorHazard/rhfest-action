"""RHFest rules for evidence-backed RHAPI compatibility warnings."""

from typing import TYPE_CHECKING

from rhfest.compatibility.catalog import load_catalog, parse_api_version, required_api
from rhfest.compatibility.guards import guarded_attributes
from rhfest.models import (
    Capability,
    Diagnostic,
    RuleFamily,
    RulePhase,
    Severity,
    ValidationContext,
)
from rhfest.rule import Rule
from rhfest.source import RhapiProvenance, RhapiProvenanceAnalyzer, locate_attribute

if TYPE_CHECKING:
    import ast


class MinimumApiVersionRule(Rule):
    """RH003: warn about proven public API access newer than the manifest."""

    code = "RH003"
    family = RuleFamily.ROTORHAZARD
    phase = RulePhase.SOURCE
    order = 30
    severity = Severity.WARNING
    requires = frozenset({Capability.PYTHON_SOURCES, Capability.MANIFEST_DATA})

    def check(self, context: ValidationContext) -> list[Diagnostic]:
        """Compare unguarded member accesses with covered upstream snapshots."""
        manifest = context.manifest_data
        declared = (
            parse_api_version(manifest.get("required_rhapi_version"))
            if isinstance(manifest, dict)
            else None
        )
        if declared is None:
            return []
        catalog = load_catalog()
        diagnostics = []
        for source in context.python_sources or ():
            guarded = guarded_attributes(source.tree)
            accesses: list[tuple[ast.Attribute, RhapiProvenance]] = []
            analyzer = RhapiProvenanceAnalyzer(
                lambda *_: None,
                on_public_access=lambda node, provenance, found=accesses: found.append(
                    (node, provenance)
                ),
            )
            analyzer.analyze(source.tree)
            # Keep only the longest chain at each expression's root location.
            terminal: dict[tuple[int, int], tuple[ast.Attribute, RhapiProvenance]] = {}
            for node, provenance in accesses:
                if id(node) not in guarded:
                    key = (node.lineno, node.col_offset)
                    previous = terminal.get(key)
                    if previous is None or len(provenance.path) > len(previous[1].path):
                        terminal[key] = (node, provenance)
            for _, (node, provenance) in sorted(terminal.items()):
                evidence = required_api(provenance.path, declared, catalog)
                if evidence is not None:
                    name = ".".join(provenance.path)
                    diagnostics.append(
                        self.diagnostic(
                            (
                                f"Public RHAPI member 'rhapi.{name}' requires "
                                f"RHAPI {evidence['api_version']}; "
                                f"the manifest declares {declared[0]}.{declared[1]}."
                                if evidence["channel"] == "stable"
                                else f"Public RHAPI member 'rhapi.{name}' "
                                "was first observed "
                                f"with RHAPI {evidence['api_version']} in a "
                                f"{evidence['channel']} snapshot ({evidence['ref']}); "
                                f"the manifest declares {declared[0]}.{declared[1]}."
                            ),
                            path=source.relative_path,
                            **locate_attribute(source.source, node),
                            help_text=(
                                "Review required_rhapi_version or provide an older-API "
                                f"fallback. Source: {evidence['source']}"
                            ),
                        )
                    )
        return diagnostics

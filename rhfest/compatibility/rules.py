"""RHFest rules for evidence-backed RHAPI compatibility warnings."""

import ast

from rhfest.compatibility.calls import incompatible_call
from rhfest.compatibility.catalog import (
    api_snapshots,
    load_catalog,
    parse_api_version,
    required_api,
)
from rhfest.compatibility.guards import guarded_attributes, guarded_calls
from rhfest.compatibility.lifecycle import lifecycle_evidence
from rhfest.compatibility.resolver import member_coverage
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


class MinimumApiVersionRule(Rule):
    """RH003: warn about API minima and observed release availability differences."""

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
        snapshots = api_snapshots(declared, catalog)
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
                coverage = member_coverage(provenance.path, snapshots, catalog)
                if {item.status for item in coverage} == {"present", "absent"}:
                    absent = [
                        item.snapshot for item in coverage if item.status == "absent"
                    ]
                    present = [
                        item.snapshot["id"]
                        for item in coverage
                        if item.status == "present"
                    ]
                    diagnostics.append(
                        self.diagnostic(
                            f"Public RHAPI member 'rhapi.{'.'.join(provenance.path)}' "
                            "varies between "
                            f"{coverage[0].snapshot['channel']} snapshots of RHAPI "
                            f"{declared[0]}.{declared[1]}; "
                            "absent in "
                            + ", ".join(item["id"] for item in absent)
                            + ".",
                            path=source.relative_path,
                            **locate_attribute(source.source, node),
                            help_text=(
                                "Present in "
                                + ", ".join(present)
                                + ". No higher API minimum can express this "
                                "difference. Provide a feature fallback. Absence "
                                "does not establish deprecation or documented "
                                "removal. Sources: "
                                + ", ".join(item["source"] for item in absent)
                            ),
                        )
                    )
                    continue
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


class ApiCallSignatureRule(Rule):
    """RH004: warn about proven incompatible calls at the declared API."""

    code = "RH004"
    family = RuleFamily.ROTORHAZARD
    phase = RulePhase.SOURCE
    order = 40
    severity = Severity.WARNING
    requires = frozenset({Capability.PYTHON_SOURCES, Capability.MANIFEST_DATA})

    def check(self, context: ValidationContext) -> list[Diagnostic]:
        """Compare resolved, unguarded calls with the declared API's signatures."""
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
            guarded = guarded_calls(source.tree)
            calls: list[tuple[ast.Call, RhapiProvenance]] = []
            RhapiProvenanceAnalyzer(
                lambda *_: None,
                on_public_call=lambda node, provenance, found=calls: found.append(
                    (node, provenance)
                ),
            ).analyze(source.tree)
            for call, provenance in calls:
                if id(call) in guarded:
                    continue
                mismatch = incompatible_call(call, provenance.path, declared, catalog)
                if mismatch is None:
                    continue
                node = mismatch.node
                line = node.lineno
                source_line = source.source.splitlines()[line - 1]
                column = (
                    len(source_line.encode("utf-8")[: node.col_offset].decode("utf-8"))
                    + 1
                )
                location = {"line": line, "column": column}
                if isinstance(node, ast.Attribute):
                    location = locate_attribute(source.source, node)
                elif isinstance(node, ast.keyword) and node.arg is not None:
                    location["end_line"] = line
                    location["end_column"] = column + len(node.arg)
                elif isinstance(node, ast.Name):
                    location["end_line"] = line
                    location["end_column"] = column + len(node.id)
                diagnostics.append(
                    self.diagnostic(
                        f"Call to 'rhapi.{'.'.join(provenance.path)}' is incompatible "
                        f"with RHAPI {declared[0]}.{declared[1]}: {mismatch.reason}.",
                        path=source.relative_path,
                        **location,
                        help_text=(
                            "Known bound signature(s): "
                            + "; ".join(mismatch.signatures)
                            + f". Source ({mismatch.evidence['channel']}, "
                            + f"{mismatch.evidence['ref']}): "
                            + mismatch.evidence["source"]
                            + ". Check arguments, the declared API, or a fallback."
                        ),
                    )
                )
        return diagnostics


class ApiLifecycleRule(Rule):
    """RH005: report explicit public API deprecations and reviewed removals."""

    code = "RH005"
    family = RuleFamily.ROTORHAZARD
    phase = RulePhase.SOURCE
    order = 50
    severity = Severity.WARNING
    requires = frozenset({Capability.PYTHON_SOURCES, Capability.MANIFEST_DATA})

    def check(self, context: ValidationContext) -> list[Diagnostic]:
        """Use declared API snapshots unless a runtime snapshot was selected."""
        manifest = context.manifest_data
        declared = (
            parse_api_version(manifest.get("required_rhapi_version"))
            if isinstance(manifest, dict)
            else None
        )
        catalog = load_catalog()
        diagnostics = []
        for source in context.python_sources or ():
            guarded = guarded_attributes(source.tree)
            accesses: list[tuple[ast.Attribute, RhapiProvenance]] = []
            RhapiProvenanceAnalyzer(
                lambda *_: None,
                on_public_access=lambda node, provenance, found=accesses: found.append(
                    (node, provenance)
                ),
            ).analyze(source.tree)
            for node, provenance in accesses:
                if id(node) in guarded:
                    continue
                evidence = lifecycle_evidence(
                    provenance.path, declared, catalog, context.target_snapshot
                )
                if evidence is None:
                    continue
                target = (
                    f"RotorHazard {evidence.snapshot['ref']} "
                    f"({evidence.snapshot['channel']})"
                    if context.target_snapshot
                    else f"declared RHAPI {declared[0]}.{declared[1]}"
                )
                availability = (
                    "is available but deprecated"
                    if evidence.status == "deprecated"
                    else "is documented as removed"
                )
                replacement = (
                    f" Official replacement: rhapi.{evidence.replacement}."
                    if evidence.replacement
                    else ""
                )
                diagnostics.append(
                    self.diagnostic(
                        f"Public RHAPI member 'rhapi.{'.'.join(provenance.path)}' "
                        f"{availability} for {target}.",
                        path=source.relative_path,
                        **locate_attribute(source.source, node),
                        help_text=f"{evidence.message}{replacement} "
                        f"Source: {evidence.source}",
                    )
                )
        return diagnostics

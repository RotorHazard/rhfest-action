"""RHFest rules for evidence-backed RHAPI compatibility warnings."""

import ast

from rhfest.compatibility.analysis import analysis_for
from rhfest.compatibility.calls import CallMismatch, incompatible_call
from rhfest.compatibility.catalog import (
    api_snapshots,
    load_catalog,
    parse_api_version,
    required_api,
)
from rhfest.compatibility.lifecycle import lifecycle_evidence
from rhfest.compatibility.resolver import member_coverage
from rhfest.models import (
    Capability,
    Diagnostic,
    PythonSource,
    RuleFamily,
    RulePhase,
    Severity,
    ValidationContext,
)
from rhfest.rule import Rule
from rhfest.source import RhapiProvenance, locate_attribute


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
            analysis = analysis_for(context, source)
            # Keep only the longest chain at each expression's root location.
            terminal: dict[tuple[int, int], tuple[ast.Attribute, RhapiProvenance]] = {}
            for node, provenance in analysis.accesses:
                if id(node) not in analysis.guarded_attributes:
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
    """RH004: check the minimum API and an optional explicit target snapshot."""

    code = "RH004"
    family = RuleFamily.ROTORHAZARD
    phase = RulePhase.SOURCE
    order = 40
    severity = Severity.WARNING
    requires = frozenset({Capability.PYTHON_SOURCES, Capability.MANIFEST_DATA})

    def check(self, context: ValidationContext) -> list[Diagnostic]:
        """Check minimum and target contracts, merging equivalent failures."""
        manifest = context.manifest_data
        declared = (
            parse_api_version(manifest.get("required_rhapi_version"))
            if isinstance(manifest, dict)
            else None
        )
        if declared is None and context.target_snapshot is None:
            return []
        catalog = load_catalog()
        diagnostics = []
        for source in context.python_sources or ():
            analysis = analysis_for(context, source)
            for call, provenance in analysis.calls:
                if id(call) in analysis.guarded_calls:
                    continue
                checks: list[tuple[str, CallMismatch]] = []
                minimum = incompatible_call(call, provenance.path, declared, catalog)
                if minimum is not None:
                    checks.append((f"RHAPI {declared[0]}.{declared[1]}", minimum))
                if context.target_snapshot is not None:
                    target = incompatible_call(
                        call,
                        provenance.path,
                        declared,
                        catalog,
                        target=context.target_snapshot,
                    )
                    if target is not None:
                        evidence = target.evidence
                        checks.append(
                            (
                                (
                                    f"target RotorHazard {evidence['id']} "
                                    f"({evidence['channel']}; "
                                    f"RHAPI {evidence['api_version']})"
                                ),
                                target,
                            )
                        )
                if len(checks) == 2 and (
                    checks[0][1].reason == checks[1][1].reason
                    and checks[0][1].node is checks[1][1].node
                ):
                    diagnostics.append(
                        self._call_diagnostic(source, provenance.path, checks)
                    )
                else:
                    diagnostics.extend(
                        self._call_diagnostic(source, provenance.path, [check])
                        for check in checks
                    )
        return diagnostics

    def _call_diagnostic(
        self,
        source: PythonSource,
        path: tuple[str, ...],
        checks: list[tuple[str, CallMismatch]],
    ) -> Diagnostic:
        """Keep the original source location and evidence for each rejected scope."""
        mismatch = checks[0][1]
        node = mismatch.node
        line = node.lineno
        source_line = source.source.splitlines()[line - 1]
        column = len(source_line.encode("utf-8")[: node.col_offset].decode("utf-8")) + 1
        location = {"line": line, "column": column}
        if isinstance(node, ast.Attribute):
            location = locate_attribute(source.source, node)
        elif isinstance(node, ast.keyword) and node.arg is not None:
            location["end_line"] = line
            location["end_column"] = column + len(node.arg)
        elif isinstance(node, ast.Name):
            location["end_line"] = line
            location["end_column"] = column + len(node.id)
        details = []
        for label, rejected in checks:
            evidence = rejected.evidence
            detail = (
                "Known bound signature(s): "
                + "; ".join(rejected.signatures)
                + f". Source ({evidence['channel']}, {evidence['ref']}): "
                + evidence["source"]
            )
            details.append(f"{label}: {detail}" if len(checks) > 1 else detail)
        return self.diagnostic(
            f"Call to 'rhapi.{'.'.join(path)}' is incompatible with "
            + " and ".join(label for label, _ in checks)
            + f": {mismatch.reason}.",
            path=source.relative_path,
            **location,
            help_text=". ".join(details)
            + (
                ". Check arguments, the declared API, or a fallback."
                if len(checks) == 1 and not checks[0][0].startswith("target ")
                else ". Check arguments against the reported signatures "
                "or provide a fallback."
            ),
        )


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
            analysis = analysis_for(context, source)
            for node, provenance in analysis.accesses:
                if id(node) in analysis.guarded_attributes:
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

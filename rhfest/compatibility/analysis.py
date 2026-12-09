"""Context-local RHAPI provenance and guard facts shared by compatibility rules."""

import ast
from dataclasses import dataclass

from rhfest.compatibility.guards import guarded_attributes, guarded_calls
from rhfest.models import PythonSource, ValidationContext
from rhfest.source import RhapiProvenance, RhapiProvenanceAnalyzer


@dataclass(frozen=True, slots=True)
class RhapiAnalysis:
    """Immutable observations tied to one parsed source snapshot and its AST nodes."""

    source: PythonSource
    accesses: tuple[tuple[ast.Attribute, RhapiProvenance], ...]
    calls: tuple[tuple[ast.Call, RhapiProvenance], ...]
    guarded_attributes: frozenset[int]
    guarded_calls: frozenset[int]


def analyze_source(source: PythonSource) -> RhapiAnalysis:
    """Collect accesses and calls in one provenance pass without executing code."""
    accesses: list[tuple[ast.Attribute, RhapiProvenance]] = []
    calls: list[tuple[ast.Call, RhapiProvenance]] = []
    RhapiProvenanceAnalyzer(
        lambda *_: None,
        on_public_access=lambda node, provenance: accesses.append((node, provenance)),
        on_public_call=lambda node, provenance: calls.append((node, provenance)),
    ).analyze(source.tree)
    return RhapiAnalysis(
        source,
        tuple(accesses),
        tuple(calls),
        frozenset(guarded_attributes(source.tree)),
        frozenset(guarded_calls(source.tree)),
    )


def analysis_for(context: ValidationContext, source: PythonSource) -> RhapiAnalysis:
    """Reuse facts only within this context and for this exact source snapshot."""
    cached = context.rhapi_analyses.get(source.relative_path)
    if cached is None or cached.source is not source:
        cached = analyze_source(source)
        context.rhapi_analyses[source.relative_path] = cached
    return cached

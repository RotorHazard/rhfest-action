"""Bind statically known RHAPI calls to covered, immutable API signatures."""

import ast
import inspect
from dataclasses import dataclass

from rhfest.compatibility.catalog import api_snapshots
from rhfest.compatibility.provenance import member_evidence
from rhfest.compatibility.resolver import member_coverage


@dataclass(frozen=True, slots=True)
class CallMismatch:
    """One call rejected by every signature of the selected covered snapshots."""

    reason: str
    node: ast.AST
    evidence: dict
    signatures: tuple[str, ...]


def bound_signature(definition: dict) -> inspect.Signature | None:
    """Reconstruct argument binding only; defaults' values and types are unknown."""
    shape = definition.get("signature")
    if definition.get("kind") != "method" or shape is None:
        return None
    parameters = []
    for key, kind in (
        ("positional_only", inspect.Parameter.POSITIONAL_ONLY),
        ("positional", inspect.Parameter.POSITIONAL_OR_KEYWORD),
        ("vararg", inspect.Parameter.VAR_POSITIONAL),
        ("keyword_only", inspect.Parameter.KEYWORD_ONLY),
        ("kwarg", inspect.Parameter.VAR_KEYWORD),
    ):
        names = shape[key] if key not in {"vararg", "kwarg"} else [shape[key]]
        for name in names:
            if name is None:
                continue
            default = (
                inspect.Parameter.empty
                if name in shape["required"]
                or kind
                in {inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD}
                else Ellipsis
            )
            parameters.append(inspect.Parameter(name, kind, default=default))
    return inspect.Signature(parameters)


def binding_error(
    call: ast.Call, signature: inspect.Signature
) -> tuple[str, ast.AST] | None:
    """Use Python's binding semantics without evaluating argument expressions."""
    keywords = {}
    for keyword in call.keywords:
        if keyword.arg in keywords:
            return f"keyword argument '{keyword.arg}' is repeated", keyword
        keywords[keyword.arg] = keyword.value
    try:
        signature.bind(*call.args, **keywords)
    except TypeError as error:
        # Prefer an explicit incompatible keyword over a possibly earlier
        # missing argument in inspect's binding error.
        for keyword in call.keywords:
            parameter = signature.parameters.get(keyword.arg)
            accepts_keywords = any(
                item.kind is inspect.Parameter.VAR_KEYWORD
                for item in signature.parameters.values()
            )
            if parameter is None and not accepts_keywords:
                return f"unexpected keyword argument '{keyword.arg}'", keyword
            if (
                parameter is not None
                and parameter.kind is inspect.Parameter.POSITIONAL_ONLY
                and not accepts_keywords
            ):
                return f"parameter '{keyword.arg}' is positional-only", keyword
        return str(error), call.func
    return None


def incompatible_call(
    call: ast.Call,
    path: tuple[str, ...],
    declared: tuple[int, int],
    catalog: dict,
) -> CallMismatch | None:
    """Preserve the conservative minimum check across all selected API snapshots."""
    return incompatible_snapshots(call, path, api_snapshots(declared, catalog), catalog)


def incompatible_snapshots(
    call: ast.Call,
    path: tuple[str, ...],
    snapshots: tuple[dict, ...],
    catalog: dict,
) -> CallMismatch | None:
    """Prove binding failures only for the supplied covered snapshot definitions."""
    if any(isinstance(argument, ast.Starred) for argument in call.args) or any(
        keyword.arg is None for keyword in call.keywords
    ):
        return None
    coverage = member_coverage(path, snapshots, catalog)
    if not coverage or any(item.status != "present" for item in coverage):
        # Absence is not a signature, and unknown coverage is not proof.
        return None
    rejected = []
    for item in coverage:
        signature = bound_signature(item.definition)
        if signature is None:
            return None
        error = binding_error(call, signature)
        if error is None:
            return None
        rejected.append((error, item.snapshot, signature))
    (reason, node), evidence, _ = rejected[0]
    return CallMismatch(
        reason,
        node,
        member_evidence(path, evidence, catalog),
        tuple(
            dict.fromkeys(
                str(signature).replace("=Ellipsis", "=...")
                for _, _, signature in rejected
            )
        ),
    )

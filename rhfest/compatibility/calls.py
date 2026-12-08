"""Bind statically known RHAPI calls to covered, immutable API signatures."""

import ast
import inspect
from dataclasses import dataclass

from rhfest.compatibility.catalog import (
    CHANNEL_PRIORITY,
    SUPPORTED_API_MAJORS,
    parse_api_version,
)


@dataclass(frozen=True, slots=True)
class CallMismatch:
    """One call rejected by every known signature of the declared API."""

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
    """Warn only if all known signatures at the declared API reject this call."""
    if (
        declared[0] not in SUPPORTED_API_MAJORS
        or any(isinstance(argument, ast.Starred) for argument in call.args)
        or any(keyword.arg is None for keyword in call.keywords)
    ):
        return None
    snapshots = {
        item["id"]: item
        for item in catalog["snapshots"]
        if parse_api_version(item["api_version"]) == declared
    }
    if not snapshots:
        return None
    priority = min(CHANNEL_PRIORITY[item["channel"]] for item in snapshots.values())
    targets = {
        identity: item
        for identity, item in snapshots.items()
        if CHANNEL_PRIORITY[item["channel"]] == priority
    }
    rejected = []
    for variant in catalog["members"].get(".".join(path), []):
        identities = [
            identity for identity in variant["snapshots"] if identity in targets
        ]
        if not identities:
            continue
        signature = bound_signature(variant["definition"])
        if signature is None:
            return None
        error = binding_error(call, signature)
        if error is None:
            return None
        rejected.append((error, targets[identities[0]], signature))
    if not rejected:
        # Member introductions are RH003's responsibility.
        return None
    (reason, node), evidence, _ = rejected[0]
    return CallMismatch(
        reason,
        node,
        evidence,
        tuple(
            str(signature).replace("=Ellipsis", "=...") for _, _, signature in rejected
        ),
    )

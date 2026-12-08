"""Resolve explicit bound-method aliases without following dynamic objects."""

import ast


def public_self_path(node: ast.expr) -> tuple[str, ...] | None:
    """Accept only literal public attribute chains rooted at constructor self."""
    parts = []
    while isinstance(node, ast.Attribute):
        if node.attr.startswith("_") and node.attr != "__":
            return None
        parts.append(node.attr)
        node = node.value
    if not parts or not isinstance(node, ast.Name) or node.id != "self":
        return None
    return tuple(reversed(parts))


def method_alias(
    value: ast.expr, known: dict[str, dict], blocked: set[str]
) -> dict | None:
    """Copy an already bound method once, flattening previously resolved aliases."""
    path = public_self_path(value)
    if path is None or path[0] in blocked:
        return None
    target = ".".join(path)
    definition = known.get(target)
    if definition is None or definition["kind"] != "method":
        return None
    canonical = definition.get("alias_of", target)
    if canonical.split(".")[0] in blocked:
        return None
    return {**definition, "alias_of": canonical}


def dynamic_alias_value(value: ast.expr) -> bool:
    """Keep lookup and method-call results unknown, not namespace constructors."""
    return isinstance(value, ast.Call) and (
        public_self_path(value.func) is not None
        or (isinstance(value.func, ast.Name) and value.func.id == "getattr")
    )


def validate_aliases(catalog: dict) -> None:
    """Require optional alias metadata to agree with each snapshot's direct target."""
    for member, variants in catalog["members"].items():
        for variant in variants:
            definition = variant["definition"]
            if "alias_of" not in definition:
                continue
            canonical = definition["alias_of"]
            if (
                not isinstance(canonical, str)
                or canonical == member
                or not all(
                    part.isidentifier() and (not part.startswith("_") or part == "__")
                    for part in canonical.split(".")
                )
                or definition["kind"] != "method"
            ):
                raise ValueError("Invalid RHAPI alias target")
            covered = {
                identity
                for target in catalog["members"].get(canonical, [])
                if "alias_of" not in target["definition"]
                and all(
                    definition.get(key) == target["definition"].get(key)
                    for key in ("kind", "signature", "deprecation")
                )
                for identity in target["snapshots"]
            }
            if not set(variant["snapshots"]) <= covered:
                raise ValueError("Invalid RHAPI alias snapshot or signature evidence")

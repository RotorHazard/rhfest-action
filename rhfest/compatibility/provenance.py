"""Definition spans linked to immutable snapshot sources, separate from lifecycle."""

import ast


def source_span(node: ast.AST) -> dict[str, int]:
    """Cover decorators through the definition body, or an explicit assignment."""
    start = getattr(node, "lineno", None)
    end = getattr(node, "end_lineno", None)
    if type(start) is not int or type(end) is not int or start < 1 or end < start:
        raise ValueError(
            "Missing or invalid RHAPI definition span; extraction needs review"
        )
    decorators = getattr(node, "decorator_list", [])
    for decorator in decorators:
        line = getattr(decorator, "lineno", None)
        if type(line) is not int or not 1 <= line <= end:
            raise ValueError("Invalid RHAPI decorator source span")
        start = min(start, line)
    return {"line": start, "end_line": end}


def validate_member_sources(catalog: dict) -> None:
    """Accept legacy catalogs, but reject partial or contradictory span coverage."""
    variants = [item for items in catalog["members"].values() for item in items]
    if not any("sources" in item for item in variants) and not any(
        "line_count" in item for item in catalog["snapshots"]
    ):
        return
    snapshots = {item["id"]: item for item in catalog["snapshots"]}
    for variant in variants:
        sources = variant.get("sources")
        if not isinstance(sources, dict) or set(sources) != set(variant["snapshots"]):
            raise ValueError("Incomplete RHAPI member source coverage")
        for identity, span in sources.items():
            count = snapshots[identity].get("line_count")
            if (
                not isinstance(span, dict)
                or set(span) != {"line", "end_line"}
                or type(count) is not int
                or type(span.get("line")) is not int
                or type(span.get("end_line")) is not int
                or not 1 <= span["line"] <= span["end_line"] <= count
            ):
                raise ValueError("Invalid RHAPI member source span")
            marker = variant["definition"].get("deprecation")
            if (
                marker is not None
                and "alias_of" not in variant["definition"]
                and not (span["line"] <= marker["line"] <= span["end_line"])
            ):
                raise ValueError("RHAPI deprecation marker lies outside its definition")


def _source_evidence(variant: dict | None, snapshot: dict) -> dict:
    """Resolve one normalized source reference without following alias chains."""
    span = variant.get("sources", {}).get(snapshot["id"]) if variant else None
    evidence = {**snapshot}
    if span is not None:
        start, end = span["line"], span["end_line"]
        fragment = f"#L{start}" + (f"-L{end}" if end != start else "")
        evidence.update(span, source=snapshot["source"] + fragment)
    return evidence


def _variant(path: tuple[str, ...], identity: str, catalog: dict) -> dict | None:
    """Find the public member's recorded definition in one snapshot."""
    return next(
        (
            item
            for item in catalog["members"].get(".".join(path), [])
            if identity in item["snapshots"]
        ),
        None,
    )


def member_evidence(path: tuple[str, ...], snapshot: dict, catalog: dict) -> dict:
    """Use exact recorded lines, falling back only to a pinned file for legacy data."""
    variant = _variant(path, snapshot["id"], catalog)
    evidence = _source_evidence(variant, snapshot)
    canonical = variant["definition"].get("alias_of") if variant else None
    if canonical is not None:
        canonical_variant = _variant(
            tuple(canonical.split(".")), snapshot["id"], catalog
        )
        canonical_evidence = _source_evidence(canonical_variant, snapshot)
        if canonical_evidence["source"] != evidence["source"]:
            evidence.update(
                alias_of=canonical, canonical_source=canonical_evidence["source"]
            )
    return evidence

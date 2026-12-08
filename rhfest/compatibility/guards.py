"""Conservative exclusions for optional feature and version compatibility paths."""

import ast


def has_compatibility_guard(node: ast.AST) -> bool:
    """Recognize feature/version checks without pretending to evaluate Python."""
    return any(
        (
            isinstance(item, ast.Call)
            and isinstance(item.func, ast.Name)
            and item.func.id in {"hasattr", "getattr"}
        )
        or (
            isinstance(item, ast.Attribute)
            and item.attr in {"API_VERSION_MAJOR", "API_VERSION_MINOR"}
        )
        for item in ast.walk(node)
    )


def guarded_attributes(tree: ast.Module) -> set[int]:
    """Exclude member accesses protected by recognized compatibility fallbacks."""
    return guarded_nodes(tree, (ast.Attribute,), frozenset({"AttributeError"}))


def guarded_calls(tree: ast.Module) -> set[int]:
    """Exclude optional calls, including signature-related TypeError fallbacks."""
    return guarded_nodes(tree, (ast.Call,), frozenset({"AttributeError", "TypeError"}))


def guarded_nodes(
    tree: ast.Module,
    node_types: tuple[type[ast.AST], ...],
    exceptions: frozenset[str],
) -> set[int]:
    """Exclude uncertain conditional features and supported early-return guards.

    Both branches are excluded deliberately: proving compound predicates and
    fallback semantics is outside the initial rule. Unknown calls are never
    executed to establish coverage.
    """
    guarded = set()

    def protect(node: ast.AST) -> None:
        guarded.update(
            id(item) for item in ast.walk(node) if isinstance(item, node_types)
        )

    for node in ast.walk(tree):
        if (
            (
                isinstance(node, (ast.If, ast.IfExp))
                and has_compatibility_guard(node.test)
            )
            or (isinstance(node, ast.BoolOp) and has_compatibility_guard(node))
            or (
                isinstance(node, (ast.Try, ast.TryStar))
                and any(
                    handler.type is not None
                    and any(
                        isinstance(item, ast.Name) and item.id in exceptions
                        for item in ast.walk(handler.type)
                    )
                    for handler in node.handlers
                )
            )
        ):
            protect(node)
        for _, statements in ast.iter_fields(node):
            if not isinstance(statements, list):
                continue
            for index, statement in enumerate(statements):
                if (
                    isinstance(statement, ast.If)
                    and has_compatibility_guard(statement.test)
                    and any(
                        isinstance(item, (ast.Return, ast.Raise))
                        for item in ast.walk(statement)
                    )
                ):
                    for following in statements[index + 1 :]:
                        if isinstance(following, ast.stmt):
                            protect(following)
    return guarded

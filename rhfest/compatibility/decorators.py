"""Recognize only a reviewed, argument-forwarding upstream database wrapper."""

import ast

# Reviewed in RHAPI.py at immutable release commits, including
# ba713ed2994912184836862bebc24621dd600b5c (v4.2.0) and
# d7f650928903517cfdb41fdc5fa861db183eca0f (v4.5.2).
# Match the entire AST, not the name or functools.wraps alone. Formatting and
# comments are immaterial; any implementation change requires another review.
DATABASE_WRAPPER = "callWithDatabaseWrapper"
REVIEWED_WRAPPER = ast.dump(
    ast.parse(
        """
def callWithDatabaseWrapper(func):
    @functools.wraps(func)
    def wrapper(self, *args, **kwargs):
        with self._racecontext.rhdata.get_db_session_handle():
            return func(self, *args, **kwargs)
    return wrapper
"""
    ).body[0]
)


def verified_forwarders(tree: ast.Module) -> frozenset[str]:
    """Require the reviewed definition and unambiguous decorator/import bindings."""
    candidates = [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == DATABASE_WRAPPER
    ]
    if len(candidates) != 1 or ast.dump(candidates[0]) != REVIEWED_WRAPPER:
        return frozenset()
    bindings: dict[str, list[ast.AST]] = {
        DATABASE_WRAPPER: [],
        "functools": [],
        "classmethod": [],
    }
    for node in ast.walk(tree):
        for name in binding_names(node):
            if name in bindings:
                bindings[name].append(node)
        if mutates_wrapper(node):
            return frozenset()
        if isinstance(node, ast.ImportFrom) and any(
            alias.name == "*" for alias in node.names
        ):
            return frozenset()
    imports = bindings["functools"]
    if (
        bindings[DATABASE_WRAPPER] != candidates
        or len(imports) != 1
        or bindings["classmethod"]
    ):
        return frozenset()
    imported = imports[0]
    if not (
        isinstance(imported, ast.Import)
        and imported in tree.body
        and any(
            alias.name == "functools" and alias.asname in {None, "functools"}
            for alias in imported.names
        )
    ):
        return frozenset()
    return frozenset({DATABASE_WRAPPER})


def binding_names(node: ast.AST) -> tuple[str, ...]:
    """Include shadowing in nested scopes conservatively, without executing code."""
    if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
        return (node.id,)
    if isinstance(
        node,
        (
            ast.FunctionDef,
            ast.AsyncFunctionDef,
            ast.ClassDef,
            ast.ExceptHandler,
            ast.MatchAs,
            ast.MatchStar,
        ),
    ):
        return (node.name,) if node.name else ()
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return tuple(alias.asname or alias.name.split(".")[0] for alias in node.names)
    if isinstance(node, ast.arg):
        return (node.arg,)
    if isinstance(node, ast.MatchMapping) and node.rest:
        return (node.rest,)
    return ()


def mutates_wrapper(node: ast.AST) -> bool:
    """Reject explicit mutation of the reviewed wrapper or functools helpers."""
    if not isinstance(node, ast.Attribute) or not isinstance(
        node.ctx, (ast.Store, ast.Del)
    ):
        return False
    root = node.value
    while isinstance(root, ast.Attribute):
        root = root.value
    return isinstance(root, ast.Name) and root.id in {DATABASE_WRAPPER, "functools"}


def supported_decorators(
    node: ast.FunctionDef | ast.AsyncFunctionDef, forwarders: frozenset[str]
) -> bool:
    """Only bound instance/class receivers satisfy the wrapper's first argument."""
    names = [
        item.id if isinstance(item, ast.Name) else None for item in node.decorator_list
    ]
    if not names:
        return True
    if names in (["staticmethod"], ["classmethod"]):
        return True
    # The reviewed wrapper requires a positional receiver, even when the
    # underlying static function accepts no arguments or a keyword-only call.
    # A wrapper outside classmethod would try to call a non-callable descriptor.
    return names in ([DATABASE_WRAPPER], ["classmethod", DATABASE_WRAPPER]) and (
        DATABASE_WRAPPER in forwarders
    )

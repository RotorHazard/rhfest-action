"""Read explicit, unconditional lifecycle annotations without executing source."""

import ast
import re


def deprecation_marker(
    node: ast.FunctionDef | ast.AsyncFunctionDef, lines: list[str]
) -> dict | None:
    """Read an unconditional leading 'Deprecated.' comment, never body text."""
    # Statements preceding a comment (including conditional blocks) prevent
    # treating that comment as a deprecation of the entire public member.
    if not node.body:
        return None
    for number in range(node.body[0].lineno - 1, node.lineno, -1):
        line = lines[number - 1]
        if not line.strip():
            continue
        indentation = len(line) - len(line.lstrip())
        if not line.lstrip().startswith("#") or indentation != node.body[0].col_offset:
            break
        match = re.fullmatch(r"\s*#\s*(Deprecated\..*)", line)
        if match:
            return {"message": match[1], "line": number}
    return None

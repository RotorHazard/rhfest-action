"""Warning rules for registered RotorHazard LED effect handlers."""

import ast

from rhfest.led.analysis import LedAnalysis
from rhfest.models import (
    Capability,
    Diagnostic,
    RuleFamily,
    RulePhase,
    Severity,
    ValidationContext,
)
from rhfest.rule import Rule
from rhfest.source import locate_attribute

LED_GUIDANCE = "https://github.com/RotorHazard/RotorHazard/blob/f4faed29c847ead57a7d36c0692f5dda0a152791/doc/Plugins.md#led-effects"


class LedEffectDelayRule(Rule):
    """RH006: warn about proven time/gevent sleeps in registered LED handlers."""

    code = "RH006"
    family = RuleFamily.ROTORHAZARD
    phase = RulePhase.SOURCE
    order = 60
    severity = Severity.WARNING
    requires = frozenset({Capability.PYTHON_SOURCES})

    def check(self, context: ValidationContext) -> list[Diagnostic]:
        """Use cached ASTs; never import plugin modules or execute their handlers."""
        diagnostics = []
        for source in context.python_sources or ():
            for call, handler, imported in LedAnalysis(source).analyze():
                node = call.func
                if isinstance(node, ast.Attribute):
                    location = locate_attribute(source.source, node)
                else:
                    line = source.source.splitlines()[node.lineno - 1]
                    column = (
                        len(line.encode("utf-8")[: node.col_offset].decode("utf-8")) + 1
                    )
                    location = {
                        "line": node.lineno,
                        "column": column,
                        "end_line": node.lineno,
                        "end_column": column + len(node.id),
                    }
                diagnostics.append(
                    self.diagnostic(
                        f"Use effect_delay instead of '{'.'.join(imported.path)}' "
                        f"in registered LED effect handler '{handler.name}'.",
                        path=source.relative_path,
                        **location,
                        help_text="effect_delay(milliseconds, args) supports "
                        "effect termination. Check time units and pass the handler "
                        "arguments explicitly; "
                        f"there is no automatic rewrite. See {LED_GUIDANCE}",
                    )
                )
        return diagnostics

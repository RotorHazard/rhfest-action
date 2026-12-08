"""Common contract for RHFest validation rules."""

from abc import ABC, abstractmethod
from typing import ClassVar

from rhfest.models import (
    Capability,
    Diagnostic,
    RuleFamily,
    RulePhase,
    Severity,
    ValidationContext,
)


class Rule(ABC):
    """Common contract for a validation rule."""

    code: ClassVar[str]
    family: ClassVar[RuleFamily]
    phase: ClassVar[RulePhase]
    order: ClassVar[int]
    severity: ClassVar[Severity] = Severity.ERROR
    requires: ClassVar[frozenset[Capability]] = frozenset()

    def is_applicable(self, context: ValidationContext) -> bool:
        """Return whether all explicitly declared context is available."""
        return all(context.has(capability) for capability in self.requires)

    def diagnostic(  # noqa: PLR0913
        self,
        message: str,
        *,
        path: str | None = None,
        line: int | None = None,
        column: int | None = None,
        end_line: int | None = None,
        end_column: int | None = None,
        help_text: str | None = None,
    ) -> Diagnostic:
        """Create a diagnostic carrying this rule's stable metadata."""
        return Diagnostic(
            code=self.code,
            severity=self.severity,
            message=message,
            family=self.family,
            path=path,
            line=line,
            column=column,
            end_line=end_line,
            end_column=end_column,
            help=help_text,
        )

    @abstractmethod
    def check(self, context: ValidationContext) -> list[Diagnostic]:
        """Run this rule and return findings without reporting side effects."""

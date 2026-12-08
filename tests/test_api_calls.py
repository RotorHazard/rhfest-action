"""Exercise offline RH004 argument binding, aliases, and conservative limits."""

import ast
import hashlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from rhfest.compatibility.calls import incompatible_call
from rhfest.compatibility.catalog import build_catalog, load_catalog
from rhfest.engine import ValidationEngine
from rhfest.models import Severity, ValidationContext
from rhfest.selection import RuleSelection


def catalog_snapshot(
    tag: str, methods: str, *, channel: str = "stable"
) -> tuple[dict, str]:
    """Make an AST-only source snapshot with a reviewed API version."""
    source = (
        "raise RuntimeError('must never execute')\n"
        "API_VERSION_MAJOR=1\nAPI_VERSION_MINOR=2\n"
        "class RHAPI:\n    def __init__(self): self.db=DatabaseAPI()\n"
        "class DatabaseAPI:\n" + methods
    )
    return {
        "id": tag,
        "ref": tag,
        "channel": channel,
        "commit": "a" * 40,
        "sha256": hashlib.sha256(source.encode()).hexdigest(),
        "source": "https://github.com/RotorHazard/RotorHazard/blob/"
        + "a" * 40
        + "/src/server/RHAPI.py",
    }, source


@pytest.fixture
def catalog() -> dict:
    """Cover regular, positional-only, variadic, and unknown call shapes."""
    return build_catalog(
        [
            catalog_snapshot(
                "v4.2.0",
                """
    def update(self, pilot, /, value=None, *, enabled=True): pass
    def required(self, pilot, *, option): pass
    def extra(self, pilot, /, *args, enabled=True, **kwargs): pass
    def normal(self, pilot, value=None): pass
    @wrapper
    def wrapped(self, pilot): pass
    @property
    def factory(self): pass
""",
            )
        ]
    )


def mismatch(expression: str, catalog: dict, declared: tuple[int, int] = (1, 2)) -> Any:
    """Check one direct call while ignoring runtime values entirely."""
    call = ast.parse(expression).body[0].value
    return incompatible_call(call, ("db", call.func.attr), declared, catalog)


@pytest.mark.parametrize(
    ("expression", "reason"),
    [
        ("rhapi.db.update(1, color=True)", "unexpected keyword argument 'color'"),
        ("rhapi.db.update(1, 2, 3)", "too many positional arguments"),
        ("rhapi.db.update(pilot=1)", "positional"),
        ("rhapi.db.required(1)", "option"),
        ("rhapi.db.normal(1, pilot=2)", "multiple values"),
        ("rhapi.db.normal()", "pilot"),
        ("rhapi.db.normal(1, value=2, value=3)", "repeated"),
    ],
)
def test_known_incompatible_argument_shapes(
    catalog: dict, expression: str, reason: str
) -> None:
    """Bind supplied arguments using Python's positional and keyword rules."""
    result = mismatch(expression, catalog)
    assert result is not None
    assert reason in result.reason
    assert result.evidence["ref"] == "v4.2.0"
    assert result.signatures


@pytest.mark.parametrize(
    "expression",
    [
        "rhapi.db.update(1)",
        "rhapi.db.update(1, value=2, enabled=True)",
        "rhapi.db.required(1, option=True)",
        "rhapi.db.normal(pilot=1)",
        "rhapi.db.extra(1, 2, 3, enabled=False, unknown=True)",
        "rhapi.db.extra(1, pilot=2)",
        "rhapi.db.update(*args, color=True)",
        "rhapi.db.update(1, **kwargs)",
        "rhapi.db.wrapped(color=True)",
        "rhapi.db.factory(color=True)",
        "rhapi.db.unknown(color=True)",
    ],
)
def test_valid_or_unresolved_calls_are_not_findings(
    catalog: dict, expression: str
) -> None:
    """Unknown argument expansion, wrappers, and property values are not proof."""
    assert mismatch(expression, catalog) is None


@pytest.mark.parametrize("version", [(1, 1), (1, 99), (2, 0)])
def test_uncovered_versions_are_not_extrapolated(
    catalog: dict, version: tuple[int, int]
) -> None:
    """Only compare known API versions within a reviewed API major."""
    assert mismatch("rhapi.db.normal(wrong=True)", catalog, version) is None


def test_multiple_signatures_of_one_api_are_conservative() -> None:
    """Accept any known shape; unknown decorators block certainty too."""
    old = catalog_snapshot("v4.2.0", "    def normal(self): pass\n")
    new = catalog_snapshot("v4.2.1", "    def normal(self, option=None): pass\n")
    unknown = catalog_snapshot("v4.2.2", "    @wrapper\n    def normal(self): pass\n")
    assert mismatch("rhapi.db.normal(option=True)", build_catalog([old, new])) is None
    assert (
        mismatch("rhapi.db.normal(wrong=True)", build_catalog([old, unknown])) is None
    )


def test_published_contract_precedes_development_changes() -> None:
    """Development additions at the same API number cannot weaken stable checks."""
    stable = catalog_snapshot("v4.2.0", "    def normal(self): pass\n")
    development = catalog_snapshot(
        "development:" + "a" * 40,
        "    def normal(self, option=None): pass\n",
        channel="development",
    )
    assert (
        mismatch("rhapi.db.normal(option=True)", build_catalog([stable, development]))
        is not None
    )
    assert (
        mismatch("rhapi.db.normal(option=True)", build_catalog([development])) is None
    )


@pytest.mark.parametrize(
    "body",
    [
        "rhapi.filters.add('hook', 'example', fn, with_context=True)",
        "api = rhapi\n    api.filters.add('hook', 'example', fn, with_context=True)",
        (
            "filters = rhapi.filters\n"
            "    filters.add('hook', 'example', fn, with_context=True)"
        ),
        "add = rhapi.filters.add\n    add('hook', 'example', fn, with_context=True)",
        (
            "[rhapi.filters.add('hook', 'example', fn, with_context=True) "
            "for item in items]"
        ),
    ],
)
def test_real_signature_change_warns_without_failing(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    body: str,
) -> None:
    """An existing method's newer keyword is independently diagnosed as RH004."""
    root = repository_factory(valid_manifest)
    (root / "custom_plugins/example/__init__.py").write_text(
        f"def initialize(rhapi):\n    {body}\n"
    )
    result = ValidationEngine().run(ValidationContext(root))
    assert result.exit_code == 0
    assert len(result.diagnostics) == 1
    diagnostic = result.diagnostics[0]
    assert diagnostic.code == "RH004"
    assert diagnostic.severity is Severity.WARNING
    assert "with_context" in diagnostic.message
    assert "1.2" in diagnostic.message
    assert "v4.2.0" in diagnostic.help
    assert "Known bound signature" in diagnostic.help
    assert "https://github.com/RotorHazard/RotorHazard/blob/" in diagnostic.help
    assert diagnostic.line in (2, 3)
    assert diagnostic.column >= 1
    selection = RuleSelection.from_selectors(
        (r.code for r in ValidationEngine().rules), ignore="RH004"
    )
    assert (
        not ValidationEngine()
        .run(ValidationContext(root), selection=selection)
        .diagnostics
    )


@pytest.mark.parametrize(
    "body",
    [
        "rhapi.filters.add('hook', 'example', fn)",
        "rhapi.filters.add(*args, with_context=True)",
        "rhapi.filters.add('hook', 'example', fn, **kwargs)",
        "api = rhapi\n    api = object()\n    api.filters.add(wrong=True)",
        "if hasattr(rhapi.filters, 'add'):\n        rhapi.filters.add(wrong=True)",
        "if rhapi.API_VERSION_MINOR >= 4:\n        rhapi.filters.add(wrong=True)",
        (
            "add = rhapi.filters.add\n"
            "    if hasattr(rhapi, 'filters'):\n        add(wrong=True)"
        ),
        (
            "try:\n        rhapi.filters.add(wrong=True)\n"
            "    except TypeError:\n        pass"
        ),
        (
            "try:\n        rhapi.filters.add(wrong=True)\n"
            "    except AttributeError:\n        pass"
        ),
        "[rhapi.filters.add(wrong=True) for rhapi in objects]",
        "helper().filters.add(wrong=True)",
    ],
)
def test_optional_and_dynamic_paths_do_not_warn(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    body: str,
) -> None:
    """Respect shared scope/guard analysis, including signature fallback paths."""
    root = repository_factory(valid_manifest)
    (root / "custom_plugins/example/__init__.py").write_text(
        f"def initialize(rhapi):\n    {body}\n"
    )
    assert not ValidationEngine().run(ValidationContext(root)).diagnostics


def test_real_catalog_keyword_added_between_releases() -> None:
    """Exercise an actual parameter introduction with the bundled data offline."""
    call = (
        ast.parse("rhapi.filters.add('hook', 'example', fn, with_context=True)")
        .body[0]
        .value
    )
    assert (
        incompatible_call(call, ("filters", "add"), (1, 2), load_catalog()) is not None
    )
    assert incompatible_call(call, ("filters", "add"), (1, 4), load_catalog()) is None


def test_static_and_class_methods_are_bound_correctly() -> None:
    """Only instance/class receivers are stripped; static parameters stay."""
    methods = """
    @staticmethod
    def static(pilot): pass
    @classmethod
    def class_method(cls, pilot): pass
"""
    catalog = build_catalog([catalog_snapshot("v4.2.0", methods)])
    for name in ("static", "class_method"):
        assert mismatch(f"rhapi.db.{name}(1)", catalog) is None
        assert mismatch(f"rhapi.db.{name}()", catalog) is not None


def test_keyword_location_respects_unicode_source(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
) -> None:
    """Diagnostic columns use characters rather than AST UTF-8 byte offsets."""
    root = repository_factory(valid_manifest)
    line = (
        "    label = 'é'; rhapi.filters.add('hook', 'example', fn, with_context=True)"
    )
    (root / "custom_plugins/example/__init__.py").write_text(
        f"def initialize(rhapi):\n{line}\n"
    )
    diagnostic = ValidationEngine().run(ValidationContext(root)).diagnostics[0]
    assert diagnostic.code == "RH004"
    assert diagnostic.column == line.index("with_context") + 1

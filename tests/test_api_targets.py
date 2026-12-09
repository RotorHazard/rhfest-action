"""Keep minimum API and opt-in target signature contracts independent."""

import ast
from collections.abc import Callable
from copy import deepcopy
from io import StringIO
from pathlib import Path
from typing import Any

import pytest

from rhfest.compatibility.calls import incompatible_call
from rhfest.compatibility.catalog import build_catalog, validate_catalog
from rhfest.compatibility.lifecycle import CompatibilityTargetError
from rhfest.core import main
from rhfest.engine import ValidationEngine
from rhfest.models import ValidationContext
from rhfest.report import Reporter
from rhfest.selection import RuleSelection
from tests.test_api_lifecycle import snapshot

OLD = "    def change(self, pilot, *, old=None): pass\n"
NEW = "    def change(self, pilot, *, new=None): pass\n"
DEVELOPMENT = "development:" + "a" * 40


@pytest.fixture
def catalog() -> dict:
    """Use immutable sources with an argument change between API versions."""
    result = build_catalog(
        [
            snapshot("v4.2.0", 2, OLD),
            snapshot("v4.3.0", 3, NEW),
            snapshot(
                "v4.3.0-beta.1",
                3,
                "    def change(self, pilot, *, preview=None): pass\n",
                channel="prerelease",
            ),
            snapshot(
                DEVELOPMENT,
                3,
                "    def change(self, pilot, *, development=None): pass\n",
                channel="development",
            ),
        ]
    )
    validate_catalog(result)
    return result


def check(
    expression: str,
    catalog: dict,
    target: str | None = None,
    declared: tuple[int, int] | None = (1, 2),
) -> Any:
    """Bind only signatures; argument values and upstream source never execute."""
    call = ast.parse(expression).body[0].value
    return incompatible_call(call, ("db", "change"), declared, catalog, target=target)


@pytest.mark.parametrize(
    ("expression", "target", "minimum", "runtime"),
    [
        ("rhapi.db.change(1, old=True)", "v4.3.0", False, True),
        ("rhapi.db.change(1, new=True)", "v4.3.0", True, False),
        ("rhapi.db.change(1, wrong=True)", "v4.3.0", True, True),
        ("rhapi.db.change(1)", "v4.3.0", False, False),
    ],
)
def test_minimum_and_target_contracts_are_independent(
    catalog: dict, expression: str, target: str, *, minimum: bool, runtime: bool
) -> None:
    """A compatible contract cannot suppress a mismatch against the other scope."""
    assert (check(expression, catalog) is not None) is minimum
    mismatch = check(expression, catalog, target)
    assert (mismatch is not None) is runtime
    if mismatch:
        assert mismatch.evidence["id"] == target


@pytest.mark.parametrize(
    ("target", "channel"),
    [("4.3.0-beta.1", "prerelease"), (DEVELOPMENT, "development")],
)
def test_explicit_nonstable_snapshot_is_not_replaced_by_stable(
    catalog: dict, target: str, channel: str
) -> None:
    """Select the exact prerelease/development snapshot despite a stable peer."""
    result = check("rhapi.db.change(1, new=True)", catalog, target)
    assert result is not None
    assert result.evidence["channel"] == channel
    keyword = "preview" if channel == "prerelease" else "development"
    assert check(f"rhapi.db.change(1, {keyword}=True)", catalog, target) is None


@pytest.mark.parametrize(
    "methods",
    [
        "",
        "    @wrapper\n    def change(self, pilot): pass\n",
        "    @property\n    def change(self): pass\n",
    ],
)
def test_missing_or_unknown_target_signature_is_not_a_finding(methods: str) -> None:
    """Absence is neither a callable signature nor documented removal evidence."""
    catalog = build_catalog(
        [snapshot("v4.2.0", 2, OLD), snapshot("v4.3.0", 3, methods)]
    )
    assert check("rhapi.db.change(1, old=True)", catalog, "v4.3.0") is None
    assert check("rhapi.db.change(1, new=True)", catalog) is not None


def test_unknown_minimum_does_not_hide_known_target_signature() -> None:
    """Target evidence does not require guessing a missing minimum call shape."""
    catalog = build_catalog(
        [
            snapshot("v4.2.0", 2, "    @wrapper\n    def change(self): pass\n"),
            snapshot("v4.3.0", 3, NEW),
        ]
    )
    assert check("rhapi.db.change(1, old=True)", catalog) is None
    assert check("rhapi.db.change(1, old=True)", catalog, "v4.3.0") is not None


def test_target_is_one_release_even_when_api_versions_match() -> None:
    """The minimum accepts either stable shape; the target uses its exact shape."""
    catalog = build_catalog([snapshot("v4.2.0", 2, OLD), snapshot("v4.2.1", 2, NEW)])
    assert check("rhapi.db.change(1, old=True)", catalog) is None
    assert check("rhapi.db.change(1, old=True)", catalog, "4.2.1") is not None


@pytest.mark.parametrize("declared", [None, (1, 99)])
def test_target_can_supply_known_signature_for_uncovered_minimum(
    catalog: dict,
    declared: tuple[int, int] | None,
) -> None:
    """An explicit reviewed target is independent of minimum-version coverage."""
    assert check("rhapi.db.change(1, old=True)", catalog, declared=declared) is None
    assert (
        check("rhapi.db.change(1, old=True)", catalog, "v4.3.0", declared) is not None
    )


def test_target_major_boundaries_and_unknown_ids(catalog: dict) -> None:
    """Reuse lifecycle target resolution without inferring cross-major contracts."""
    with pytest.raises(CompatibilityTargetError, match="Unknown RotorHazard target"):
        check("rhapi.db.change(1)", catalog, "latest")
    assert check("rhapi.db.change(wrong=True)", catalog, "v4.3.0", (2, 0)) is None
    unreviewed = deepcopy(catalog)
    unreviewed["snapshots"][1]["api_version"] = "2.0"
    assert check("rhapi.db.change(wrong=True)", unreviewed, "v4.3.0") is None


@pytest.mark.parametrize(
    "case",
    [
        ("rhapi.db.change(1, old=True)", None, ()),
        ("rhapi.db.change(1, old=True)", "v4.3.0", ("target RotorHazard v4.3.0",)),
        ("rhapi.db.change(1, new=True)", "v4.3.0", ("RHAPI 1.2",)),
        (
            "rhapi.db.change(1, wrong=True)",
            "v4.3.0",
            ("RHAPI 1.2", "target RotorHazard v4.3.0"),
        ),
        (
            "rhapi.db.change(1, wrong=True)",
            "v4.2.0",
            ("RHAPI 1.2", "target RotorHazard v4.2.0"),
        ),
    ],
)
def test_rule_reports_scopes_and_deduplicates_equivalent_failures(
    catalog: dict,
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    case: tuple[str, str | None, tuple[str, ...]],
) -> None:
    """Emit one located warning for an equivalent minimum/target binding error."""
    expression, target, scopes = case
    monkeypatch.setattr("rhfest.compatibility.rules.load_catalog", lambda: catalog)
    root = repository_factory(valid_manifest)
    line = "    label = 'é'; " + expression
    (root / "custom_plugins/example/__init__.py").write_text(
        "def initialize(rhapi):\n" + line + "\n"
    )
    result = ValidationEngine().run(ValidationContext(root, target_snapshot=target))
    assert result.exit_code == 0
    assert len(result.diagnostics) == bool(scopes)
    if not scopes:
        return
    diagnostic = result.diagnostics[0]
    assert diagnostic.code == "RH004"
    for scope in scopes:
        assert scope in diagnostic.message
    if len(scopes) == 1:
        assert ("target RotorHazard" in diagnostic.message) == scopes[0].startswith(
            "target"
        )
        assert ("RHAPI 1.2" in diagnostic.message) == (scopes[0] == "RHAPI 1.2")
    assert diagnostic.line == 2
    keyword = (
        "wrong"
        if "wrong=True" in expression
        else "old"
        if "old=True" in expression
        else "new"
    )
    assert diagnostic.column == line.index(keyword + "=") + 1
    assert "Known bound signature(s)" in diagnostic.help
    if len(scopes) == 2 and target == "v4.3.0":
        assert "v4.2.0" in diagnostic.help
        assert "v4.3.0" in diagnostic.help
        assert "old=..." in diagnostic.help
        assert "new=..." in diagnostic.help
    selection = RuleSelection.from_selectors(
        (rule.code for rule in ValidationEngine().rules), ignore="RH004"
    )
    assert (
        not ValidationEngine()
        .run(ValidationContext(root, target_snapshot=target), selection=selection)
        .diagnostics
    )


def test_distinct_binding_failures_remain_separate(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Do not collapse different required-argument errors into one claim."""
    catalog = build_catalog(
        [
            snapshot("v4.2.0", 2, "    def change(self, pilot): pass\n"),
            snapshot("v4.3.0", 3, "    def change(self, heat): pass\n"),
        ]
    )
    monkeypatch.setattr("rhfest.compatibility.rules.load_catalog", lambda: catalog)
    root = repository_factory(valid_manifest)
    (root / "custom_plugins/example/__init__.py").write_text(
        "def initialize(rhapi):\n    rhapi.db.change()\n"
    )
    findings = (
        ValidationEngine()
        .run(ValidationContext(root, target_snapshot="v4.3.0"))
        .diagnostics
    )
    assert len(findings) == 2
    assert "pilot" in findings[0].message
    assert "RHAPI 1.2" in findings[0].message
    assert "heat" in findings[1].message
    assert "target RotorHazard v4.3.0" in findings[1].message


@pytest.mark.parametrize("flag", [True, False])
def test_target_cli_and_environment_are_opt_in_and_offline(
    catalog: dict,
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    *,
    flag: bool,
) -> None:
    """The existing target flag/environment enables RH004 with clear configuration."""
    monkeypatch.setattr("rhfest.core.load_catalog", lambda: catalog)
    monkeypatch.setattr("rhfest.compatibility.rules.load_catalog", lambda: catalog)

    def no_network(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("Validation accessed the network")

    monkeypatch.setattr("requests.get", no_network)
    root = repository_factory(valid_manifest)
    (root / "custom_plugins/example/__init__.py").write_text(
        "def initialize(rhapi):\n    rhapi.db.change(1, old=True)\n"
    )
    monkeypatch.setenv("GITHUB_WORKSPACE", str(root))
    monkeypatch.delenv("RHFEST_TARGET", raising=False)
    monkeypatch.delenv("INPUT_TARGET", raising=False)
    stream = StringIO()
    monkeypatch.setattr("rhfest.core.Reporter", lambda: Reporter(stream, color=False))
    with pytest.raises(SystemExit) as result:
        main(["--select", "RH004"])
    assert result.value.code == 0
    assert "target RotorHazard" not in stream.getvalue()
    stream.seek(0)
    stream.truncate()
    args = ["--select", "RH004"]
    if flag:
        args += ["--target", "4.3.0"]
    else:
        monkeypatch.setenv("RHFEST_TARGET", "4.3.0")
    with pytest.raises(SystemExit) as result:
        main(args)
    assert result.value.code == 0
    assert "target=v4.3.0 (RH004, RH005)" in stream.getvalue()
    assert "target RotorHazard v4.3.0" in stream.getvalue()


@pytest.mark.parametrize(
    "body",
    [
        "if hasattr(rhapi.db, 'change'):\n        rhapi.db.change(1, old=True)",
        (
            "try:\n        rhapi.db.change(1, old=True)\n"
            "    except TypeError:\n        pass"
        ),
        (
            "try:\n        rhapi.db.change(1, old=True)\n"
            "    except AttributeError:\n        pass"
        ),
        "rhapi.db.change(*args, old=True)",
        "rhapi.db.change(1, **kwargs)",
    ],
)
def test_guards_and_unknown_arguments_apply_to_both_scopes(
    catalog: dict,
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    body: str,
) -> None:
    """The additional target check respects the existing fallback exclusions."""
    monkeypatch.setattr("rhfest.compatibility.rules.load_catalog", lambda: catalog)
    root = repository_factory(valid_manifest)
    (root / "custom_plugins/example/__init__.py").write_text(
        f"def initialize(rhapi):\n    {body}\n"
    )
    assert (
        not ValidationEngine()
        .run(ValidationContext(root, target_snapshot="v4.3.0"))
        .diagnostics
    )


def test_target_absence_is_not_a_removal_diagnostic(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A minimum-compatible member missing in the target needs removal evidence."""
    catalog = build_catalog([snapshot("v4.2.0", 2, OLD), snapshot("v4.3.0", 3, "")])
    monkeypatch.setattr("rhfest.compatibility.rules.load_catalog", lambda: catalog)
    root = repository_factory(valid_manifest)
    (root / "custom_plugins/example/__init__.py").write_text(
        "def initialize(rhapi):\n    rhapi.db.change(1, old=True)\n"
    )
    assert (
        not ValidationEngine()
        .run(ValidationContext(root, target_snapshot="v4.3.0"))
        .diagnostics
    )


@pytest.mark.parametrize("target", ["v4.3.0-beta.1", DEVELOPMENT])
def test_nonstable_target_diagnostic_names_immutable_snapshot(
    catalog: dict,
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    target: str,
) -> None:
    """Retained development observations must be distinguishable from a branch name."""
    monkeypatch.setattr("rhfest.compatibility.rules.load_catalog", lambda: catalog)
    root = repository_factory(valid_manifest)
    (root / "custom_plugins/example/__init__.py").write_text(
        "def initialize(rhapi):\n    rhapi.db.change(1, old=True)\n"
    )
    result = ValidationEngine().run(ValidationContext(root, target_snapshot=target))
    assert len(result.diagnostics) == 1
    assert f"target RotorHazard {target}" in result.diagnostics[0].message


@pytest.mark.parametrize("declared", ["bad", None, "1.99"])
def test_explicit_target_rule_handles_missing_or_uncovered_minimum(
    catalog: dict,
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    declared: Any,
) -> None:
    """Known target signatures do not depend on guessing a minimum API contract."""
    monkeypatch.setattr("rhfest.compatibility.rules.load_catalog", lambda: catalog)
    valid_manifest["required_rhapi_version"] = declared
    root = repository_factory(valid_manifest)
    (root / "custom_plugins/example/__init__.py").write_text(
        "def initialize(rhapi):\n    rhapi.db.change(1, old=True)\n"
    )
    engine = ValidationEngine()
    selected = RuleSelection.from_selectors(
        (r.code for r in engine.rules), select="RH004"
    )
    result = engine.run(
        ValidationContext(root, target_snapshot="v4.3.0"), selection=selected
    )
    assert len(result.diagnostics) == 1
    assert "target RotorHazard v4.3.0" in result.diagnostics[0].message
    assert "RHAPI 1.2" not in result.diagnostics[0].message


def test_target_signature_checks_preserve_public_root_alias(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
) -> None:
    """The bundled translation alias works with target checks and deduplication."""
    root = repository_factory(valid_manifest)
    (root / "custom_plugins/example/__init__.py").write_text(
        "def initialize(rhapi):\n"
        "    translate = rhapi.__\n    translate('text', wrong=True)\n"
    )
    result = ValidationEngine().run(ValidationContext(root, target_snapshot="v4.5.2"))
    assert len(result.diagnostics) == 1
    diagnostic = result.diagnostics[0]
    assert diagnostic.code == "RH004"
    assert "rhapi.__" in diagnostic.message
    assert "target RotorHazard v4.5.2" in diagnostic.message
    assert "RHAPI 1.2" in diagnostic.message
    assert diagnostic.line == 3

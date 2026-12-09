"""Exercise stable release advice independently of declared minimum compatibility."""

import ast
import json
from collections.abc import Callable
from io import StringIO
from pathlib import Path
from typing import Any

import pytest

from rhfest.compatibility.calls import incompatible_call, incompatible_snapshots
from rhfest.compatibility.catalog import (
    build_catalog,
    stable_snapshots,
    validate_catalog,
)
from rhfest.compatibility.lifecycle import lifecycle_evidence
from rhfest.core import main
from rhfest.engine import ValidationEngine
from rhfest.models import ValidationContext, ValidationResult
from rhfest.report import Reporter
from rhfest.selection import RuleSelection
from tests.test_api_lifecycle import removal, snapshot

OLD = "    def change(self, pilot, *, old=None): pass\n"
NEW = "    def change(self, pilot, *, new=None): pass\n"
DEPRECATED = (
    "    def change(self, pilot):\n"
    "        # Deprecated. Retained for old plugins.\n        pass\n"
)


@pytest.fixture
def catalog() -> dict:
    """Store two stable contracts plus unpublished signatures that must not advise."""
    result = build_catalog(
        [
            snapshot("v4.2.0", 2, OLD),
            snapshot("v4.3.0", 3, NEW),
            snapshot(
                "v4.4.0-beta.1",
                4,
                "    def change(self, pilot, *, preview): pass\n",
                channel="prerelease",
            ),
            snapshot(
                "development:" + "a" * 40,
                4,
                "    def change(self, pilot, *, development): pass\n",
                channel="development",
            ),
        ]
    )
    validate_catalog(result)
    return result


@pytest.fixture
def advise(
    catalog: dict,
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[..., ValidationResult]:
    """Validate offline and verify that analysis never rewrites the manifest minimum."""
    monkeypatch.setattr("rhfest.compatibility.rules.load_catalog", lambda: catalog)

    def no_network(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("Validation accessed the network")

    monkeypatch.setattr("requests.get", no_network)
    root = repository_factory(valid_manifest)
    plugin = root / "custom_plugins/example"

    def run(
        body: str, *, minimum: Any = "1.2", ignore: str | None = None
    ) -> ValidationResult:
        manifest = {**valid_manifest, "required_rhapi_version": minimum}
        original = json.dumps(manifest)
        (plugin / "manifest.json").write_text(original)
        (plugin / "__init__.py").write_text(f"def initialize(rhapi):\n    {body}\n")
        engine = ValidationEngine()
        selection = RuleSelection.from_selectors(
            (r.code for r in engine.rules), ignore=ignore
        )
        context = ValidationContext(root)
        result = engine.run(context, selection=selection)
        assert context.manifest_data["required_rhapi_version"] == minimum
        assert (plugin / "manifest.json").read_text() == original
        return result

    return run


@pytest.mark.parametrize(
    "case",
    [
        ("old", False, ("v4.3.0",)),
        ("new", True, ("v4.2.0",)),
        ("wrong", True, ("v4.2.0", "v4.3.0")),
    ],
)
def test_minimum_and_stable_advice_are_independent(
    advise: Callable[..., ValidationResult],
    catalog: dict,
    case: tuple[str, bool, tuple[str, ...]],
) -> None:
    """A compatible newer release does not cancel the minimum finding or vice versa."""
    keyword, minimum_bad, rejected = case
    expression = f"rhapi.db.change(1, {keyword}=True)"
    call = ast.parse(expression).body[0].value
    assert (
        incompatible_call(call, ("db", "change"), (1, 2), catalog) is not None
    ) == minimum_bad
    result = advise(expression)
    assert result.exit_code == 0
    assert len(result.diagnostics) == 1
    diagnostic = result.diagnostics[0]
    assert diagnostic.code == "RH004"
    assert ("declared minimum RHAPI 1.2" in diagnostic.message) == minimum_bad
    for release in ("v4.2.0", "v4.3.0"):
        assert (f"stable RotorHazard {release}" in diagnostic.message) == (
            release in rejected
        )
    assert "beta" not in diagnostic.message
    assert "development" not in diagnostic.message
    assert "raising the manifest minimum" in diagnostic.help
    assert not advise(expression, ignore="RH004").diagnostics


def test_compatible_stable_calls_do_not_get_unpublished_advice(
    advise: Callable[..., ValidationResult],
) -> None:
    """Prerelease/development required keywords cannot create default warnings."""
    assert not advise("rhapi.db.change(1)").diagnostics


def test_mixed_same_api_signatures_name_only_incompatible_releases(
    advise: Callable[..., ValidationResult],
    catalog: dict,
) -> None:
    """Partial release incompatibility is not a claim that the whole API rejects it."""
    catalog.update(
        build_catalog(
            [
                snapshot("v4.2.0", 2, OLD),
                snapshot("v4.2.1", 2, NEW),
                snapshot("v4.2.2", 2, NEW),
            ]
        )
    )
    result = advise("rhapi.db.change(1, old=True)")
    assert len(result.diagnostics) == 1
    message = result.diagnostics[0].message
    assert "declared minimum" not in message
    assert "stable RotorHazard v4.2.0" not in message
    assert "stable RotorHazard v4.2.1" in message
    assert "stable RotorHazard v4.2.2" in message


@pytest.mark.parametrize(
    "unknown",
    [
        "",
        "    @wrapper\n    def change(self): pass\n",
        "    @property\n    def change(self): pass\n",
    ],
)
def test_unknown_or_absent_definitions_are_not_signature_evidence(
    advise: Callable[..., ValidationResult],
    catalog: dict,
    unknown: str,
) -> None:
    """Known failures remain scoped to their releases; unknown coverage adds none."""
    catalog.update(
        build_catalog(
            [
                snapshot("v4.2.0", 2, OLD),
                snapshot("v4.3.0", 3, unknown),
                snapshot("v4.4.0", 4, NEW),
            ]
        )
    )
    diagnostic = advise("rhapi.db.change(1, old=True)").diagnostics[0]
    assert "v4.4.0" in diagnostic.message
    assert "v4.3.0" not in diagnostic.message
    assert "removed" not in diagnostic.message
    call = ast.parse("rhapi.db.change(wrong=True)").body[0].value
    assert (
        incompatible_snapshots(call, ("db", "change"), ({"id": "missing"},), catalog)
        is None
    )


def test_absence_without_notice_does_not_infer_removal(
    advise: Callable[..., ValidationResult],
    catalog: dict,
) -> None:
    """A member missing from the latest source does not establish lifecycle intent."""
    catalog.update(
        build_catalog([snapshot("v4.2.0", 2, OLD), snapshot("v4.3.0", 3, "")])
    )
    assert not advise("rhapi.db.change(1, old=True)").diagnostics


@pytest.mark.parametrize("minimum", [None, "bad", "1.99", "2.0"])
def test_unknown_applicable_release_coverage_does_not_invent_advice(
    advise: Callable[..., ValidationResult],
    minimum: Any,
) -> None:
    """Invalid minima, future coverage and unreviewed majors give no API claims."""
    result = advise("rhapi.db.change(wrong=True)", minimum=minimum)
    assert not [d for d in result.diagnostics if d.code in {"RH003", "RH004", "RH005"}]


def test_gap_does_not_invent_a_minimum_contract(
    advise: Callable[..., ValidationResult],
) -> None:
    """An uncovered minimum allows only named, independently observed release advice."""
    result = advise("rhapi.db.change(wrong=True)", minimum="1.1")
    assert len(result.diagnostics) == 1
    assert "declared minimum" not in result.diagnostics[0].message
    assert "stable RotorHazard v4.2.0" in result.diagnostics[0].message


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
        "if rhapi.API_VERSION_MINOR >= 3:\n        rhapi.db.change(1, old=True)",
        "rhapi.db.change(*args, old=True)",
        "rhapi.db.change(1, **kwargs)",
        "rhapi = object()\n    rhapi.db.change(1, old=True)",
    ],
)
def test_existing_guards_and_unresolved_calls_remain_conservative(
    advise: Callable[..., ValidationResult],
    body: str,
) -> None:
    """Stable release analysis does not bypass fallbacks or guess argument expansion."""
    assert not advise(body).diagnostics


def test_bound_alias_and_unicode_location_are_preserved(
    advise: Callable[..., ValidationResult],
) -> None:
    """Advice reports the original keyword token rather than an alias definition."""
    line = "    label = 'é'; change(1, old=True)"
    result = advise("change = rhapi.db.change\n" + line)
    assert len(result.diagnostics) == 1
    diagnostic = result.diagnostics[0]
    assert diagnostic.line == 3
    assert diagnostic.column == line.index("old=") + 1
    assert "rhapi.db.change" in diagnostic.message


def test_different_reasons_remain_separate(
    advise: Callable[..., ValidationResult],
    catalog: dict,
) -> None:
    """Group equivalent reasons without hiding different binding failures."""
    catalog.update(
        build_catalog(
            [
                snapshot("v4.2.0", 2, "    def change(self, pilot): pass\n"),
                snapshot("v4.3.0", 3, "    def change(self, heat): pass\n"),
            ]
        )
    )
    result = advise("rhapi.db.change()")
    assert len(result.diagnostics) == 2
    assert "pilot" in result.diagnostics[0].message
    assert "heat" in result.diagnostics[1].message


def test_release_selection_is_numeric_and_stable_only() -> None:
    """Release numbers, API floors and reviewed majors bound advice explicitly."""
    catalog = build_catalog(
        [
            snapshot("v4.10.0", 3, DEPRECATED),
            snapshot("v4.9.0", 2, OLD),
            snapshot("v4.11.0-beta.1", 4, DEPRECATED, channel="prerelease"),
        ]
    )
    assert [s["id"] for s in stable_snapshots((1, 2), catalog)] == ["v4.9.0", "v4.10.0"]
    assert [s["id"] for s in stable_snapshots((1, 3), catalog)] == ["v4.10.0"]
    assert stable_snapshots((2, 0), catalog) == ()
    assert (
        lifecycle_evidence(("db", "change"), (1, 2), catalog).snapshot["id"]
        == "v4.10.0"
    )


def test_latest_lifecycle_evidence_does_not_extrapolate_or_cross_majors() -> None:
    """Earlier and unpublished evidence cannot stand in for latest stable evidence."""
    catalog = build_catalog(
        [
            snapshot("v4.2.0", 2, OLD),
            snapshot("v4.3.0", 3, DEPRECATED),
            snapshot("v4.4.0", 4, ""),
            snapshot("v4.5.0-beta.1", 5, DEPRECATED, channel="prerelease"),
        ]
    )
    assert lifecycle_evidence(("db", "change"), (1, 2), catalog) is None
    catalog["snapshots"][2]["api_version"] = "2.0"
    evidence = lifecycle_evidence(("db", "change"), (1, 2), catalog)
    assert evidence.status == "deprecated"
    assert evidence.snapshot["id"] == "v4.3.0"
    assert lifecycle_evidence(("db", "change"), (2, 0), catalog) is None
    assert lifecycle_evidence(("db", "change"), (1, 99), catalog) is None


def test_removal_notice_must_cover_the_latest_snapshot() -> None:
    """An older removal notice is not automatically extended to later absent sources."""
    catalog = build_catalog(
        [
            snapshot("v4.2.0", 2, "    def legacy(self): pass\n"),
            snapshot("v4.4.0", 4, ""),
            snapshot("v4.5.0", 5, ""),
        ],
        removals=[removal()],
    )
    validate_catalog(catalog)
    assert lifecycle_evidence(("db", "legacy"), (1, 2), catalog) is None


def test_target_configuration_is_removed(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Reject the obsolete flag and ignore old runtime-selection environment values."""
    root = repository_factory(valid_manifest)
    (root / "custom_plugins/example/__init__.py").write_text(
        "def initialize(rhapi):\n    rhapi.config.get_item('section', 'name')\n"
    )
    monkeypatch.setenv("GITHUB_WORKSPACE", str(root))
    with pytest.raises(SystemExit) as result:
        main(["--target", "v4.2.0"])
    assert result.value.code == 2
    assert "unrecognized arguments" in capsys.readouterr().err
    stream = StringIO()
    monkeypatch.setattr("rhfest.core.Reporter", lambda: Reporter(stream, color=False))
    with pytest.raises(SystemExit) as result:
        main(["--select", "RH005"])
    assert result.value.code == 0
    baseline = stream.getvalue()
    stream.seek(0)
    stream.truncate()
    monkeypatch.setenv("RHFEST_TARGET", "unknown")
    monkeypatch.setenv("INPUT_TARGET", "v4.2.0")
    with pytest.raises(SystemExit) as result:
        main(["--select", "RH005"])
    assert result.value.code == 0
    assert stream.getvalue() == baseline
    assert "latest bundled stable RotorHazard v4.5.2" in baseline
    assert "target=" not in baseline


@pytest.mark.parametrize("unknown", ["", "    @wrapper\n    def change(self): pass\n"])
def test_unknown_peer_does_not_make_an_entire_api_incompatible(
    advise: Callable[..., ValidationResult],
    catalog: dict,
    unknown: str,
) -> None:
    """Unknown peers supply no minimum proof; a known failing release stays named."""
    catalog.update(
        build_catalog(
            [
                snapshot("v4.2.0", 2, unknown),
                snapshot("v4.2.1", 2, NEW),
            ]
        )
    )
    result = advise("rhapi.db.change(1, old=True)")
    signature_findings = [d for d in result.diagnostics if d.code == "RH004"]
    assert len(signature_findings) == 1
    message = signature_findings[0].message
    assert "declared minimum" not in message
    assert "stable RotorHazard v4.2.0" not in message
    assert "stable RotorHazard v4.2.1" in message


def test_latest_stable_below_minimum_does_not_fall_back() -> None:
    """An older qualifying API cannot be presented as the latest stable release."""
    catalog = build_catalog(
        [
            snapshot("v4.9.0", 3, DEPRECATED),
            snapshot("v4.10.0", 2, DEPRECATED),
        ]
    )
    assert lifecycle_evidence(("db", "change"), (1, 3), catalog) is None
    assert (
        lifecycle_evidence(("db", "change"), (1, 2), catalog).snapshot["id"]
        == "v4.10.0"
    )

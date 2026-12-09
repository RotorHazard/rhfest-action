"""Regress release-specific coverage without changing the catalog schema."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from rhfest.compatibility.catalog import (
    api_snapshots,
    build_catalog,
    required_api,
    validate_catalog,
)
from rhfest.compatibility.lifecycle import lifecycle_evidence
from rhfest.compatibility.resolver import member_coverage
from rhfest.engine import ValidationEngine
from rhfest.models import ValidationContext
from tests.test_api_calls import mismatch
from tests.test_api_lifecycle import snapshot


@pytest.fixture
def release_catalog() -> dict:
    """Add, drop and reintroduce a method without changing the API constant."""
    return build_catalog(
        [
            snapshot("v4.2.0", 2, ""),
            snapshot("v4.2.1", 2, "    def feature(self): pass\n"),
            snapshot("v4.2.2", 2, ""),
            snapshot("v4.2.3", 2, "    def feature(self, option=None): pass\n"),
        ]
    )


def test_presence_absence_and_unknown_are_distinct(release_catalog: dict) -> None:
    """Do not turn an uncovered path/version into a known absence."""
    validate_catalog(release_catalog)
    selected = api_snapshots((1, 2), release_catalog)
    coverage = member_coverage(("db", "feature"), selected, release_catalog)
    assert [item.status for item in coverage] == [
        "absent",
        "present",
        "absent",
        "present",
    ]
    assert all(
        item.status == "unknown"
        for item in member_coverage(("db", "dynamic"), selected, release_catalog)
    )
    uncovered = member_coverage(("db", "feature"), ({"id": "v9.9.9"},), release_catalog)
    assert uncovered[0].status == "unknown"
    assert api_snapshots((1, 99), release_catalog) == ()
    assert api_snapshots((2, 0), release_catalog) == ()
    assert required_api(("db", "feature"), (1, 2), release_catalog) is None
    assert lifecycle_evidence(("db", "feature"), (1, 2), release_catalog) is None
    assert mismatch("rhapi.db.feature(wrong=True)", release_catalog) is None


@pytest.mark.parametrize("reverse", [False, True])
def test_signature_changes_use_every_stable_snapshot(*, reverse: bool) -> None:
    """No representative release can decide compatibility for a whole API."""
    pins = [
        snapshot("v4.2.0", 2, "    def feature(self): pass\n"),
        snapshot("v4.2.1", 2, "    def feature(self, option=None): pass\n"),
        snapshot("v4.2.2", 2, "    def feature(self): pass\n"),
    ]
    catalog = build_catalog(list(reversed(pins)) if reverse else pins)
    assert mismatch("rhapi.db.feature(option=True)", catalog) is None
    result = mismatch("rhapi.db.feature(wrong=True)", catalog)
    assert result is not None
    assert result.evidence["id"] == "v4.2.0"
    assert result.signatures == ("()", "(option=...)")


@pytest.mark.parametrize("channel", ["prerelease", "development"])
def test_unknown_shape_and_channel_selection(channel: str) -> None:
    """Unknown stable signatures suppress findings; other channels stay separate."""
    stable = snapshot("v4.2.0", 2, "    def feature(self): pass\n")
    identity = "v4.3.0-beta.1" if channel == "prerelease" else "development:" + "a" * 40
    other = snapshot(
        identity, 2, "    @wrapper\n    def feature(self): pass\n", channel=channel
    )
    catalog = build_catalog([other, stable])
    assert [item["id"] for item in api_snapshots((1, 2), catalog)] == ["v4.2.0"]
    assert mismatch("rhapi.db.feature(wrong=True)", catalog) is not None
    assert mismatch("rhapi.db.feature(wrong=True)", build_catalog([other])) is None
    unknown = snapshot("v4.2.1", 2, "    @wrapper\n    def feature(self): pass\n")
    assert (
        mismatch("rhapi.db.feature(wrong=True)", build_catalog([stable, unknown]))
        is None
    )


def test_release_availability_diagnostic_does_not_invent_minimum(
    release_catalog: dict,
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Locate affected releases and keep absence distinct from lifecycle claims."""
    monkeypatch.setattr(
        "rhfest.compatibility.rules.load_catalog", lambda: release_catalog
    )
    root = repository_factory(valid_manifest)
    path = root / "custom_plugins/example/__init__.py"
    path.write_text("def initialize(rhapi):\n    rhapi.db.feature(wrong=True)\n")
    result = ValidationEngine().run(ValidationContext(root))
    assert result.exit_code == 0
    minimum_findings = [item for item in result.diagnostics if item.code == "RH003"]
    assert len(minimum_findings) == 1
    diagnostic = minimum_findings[0]
    assert diagnostic.code == "RH003"
    assert diagnostic.line == 2
    assert "absent in v4.2.0, v4.2.2" in diagnostic.message
    assert "requires RHAPI" not in diagnostic.message
    assert "Present in v4.2.1, v4.2.3" in diagnostic.help
    assert "No higher API minimum" in diagnostic.help
    assert "https://github.com/RotorHazard/RotorHazard/blob/" in diagnostic.help
    path.write_text(
        "def initialize(rhapi):\n"
        "    if hasattr(rhapi.db, 'feature'):\n"
        "        rhapi.db.feature(wrong=True)\n"
        "    rhapi.db.dynamic(wrong=True)\n"
    )
    assert not ValidationEngine().run(ValidationContext(root)).diagnostics

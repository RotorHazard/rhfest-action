"""Check explicit lifecycle evidence, legacy support, and offline target semantics."""

import hashlib
from collections.abc import Callable
from copy import deepcopy
from io import StringIO
from pathlib import Path
from typing import Any

import pytest

from rhfest.compatibility import update
from rhfest.compatibility.catalog import (
    build_catalog,
    extract_api,
    load_catalog,
    validate_catalog,
)
from rhfest.compatibility.lifecycle import (
    CompatibilityTargetError,
    lifecycle_evidence,
    resolve_target,
)
from rhfest.core import main, run_rhfest
from rhfest.engine import ValidationEngine
from rhfest.models import Severity, ValidationContext
from rhfest.report import Reporter
from rhfest.selection import RuleSelection


def snapshot(
    tag: str, minor: int, method: str, *, channel: str = "stable"
) -> tuple[dict, str]:
    """Use fixture source that would fail immediately if imported or executed."""
    source = (
        "raise RuntimeError('must never execute')\n"
        f"API_VERSION_MAJOR=1\nAPI_VERSION_MINOR={minor}\n"
        "class RHAPI:\n    def __init__(self): self.db=DatabaseAPI()\n"
        "class DatabaseAPI:\n    def pilots(self): pass\n" + method
    )
    return {
        "id": tag,
        "ref": tag,
        "channel": channel,
        "commit": "a" * 40,
        "source": "https://github.com/RotorHazard/RotorHazard/blob/"
        + "a" * 40
        + "/src/server/RHAPI.py",
        "sha256": hashlib.sha256(source.encode()).hexdigest(),
    }, source


def removal(*, target: str = "v4.4.0", member: str = "db.legacy") -> dict:
    """Represent an explicitly reviewed official notice, not inferred absence."""
    quote = f"Removed rhapi.{member}; use rhapi.db.pilots."
    return {
        "member": member,
        "snapshots": [target],
        "replacement": "db.pilots",
        "commit": "b" * 40,
        "path": "doc/notice.md",
        "line": 1,
        "quote": quote,
        "sha256": hashlib.sha256((quote + "\n").encode()).hexdigest(),
        "source": "https://github.com/RotorHazard/RotorHazard/blob/"
        + "b" * 40
        + "/doc/notice.md#L1",
    }


@pytest.fixture
def catalog() -> dict:
    """Represent availability, deprecation, and an explicitly documented removal."""
    return build_catalog(
        [
            snapshot("v4.2.0", 2, "    def legacy(self): pass\n"),
            snapshot(
                "v4.3.0",
                3,
                (
                    "    def legacy(self):\n"
                    "        # Deprecated. Retained for compatibility.\n"
                    "        pass\n"
                ),
            ),
            snapshot("v4.4.0", 4, ""),
        ],
        removals=[removal()],
    )


def test_legacy_deprecated_removed_and_unknown_are_distinct(catalog: dict) -> None:
    """A later removal must not invalidate an older declared minimum."""
    validate_catalog(catalog)
    assert lifecycle_evidence(("db", "legacy"), (1, 2), catalog) is None
    assert lifecycle_evidence(("db", "legacy"), (1, 3), catalog).status == "deprecated"
    removed = lifecycle_evidence(("db", "legacy"), (1, 4), catalog)
    assert removed.status == "removed"
    assert removed.replacement == "db.pilots"
    assert lifecycle_evidence(("db", "unknown"), (1, 4), catalog) is None
    assert lifecycle_evidence(("db", "legacy"), (1, 99), catalog) is None
    assert lifecycle_evidence(("db", "legacy"), (2, 0), catalog, "v4.4.0") is None
    assert lifecycle_evidence(("db", "legacy"), None, catalog) is None


def test_absence_alone_is_not_removal_evidence(catalog: dict) -> None:
    """Even complete-looking snapshots cannot establish official removal intent."""
    catalog["removals"] = []
    assert lifecycle_evidence(("db", "legacy"), (1, 4), catalog) is None


def test_explicit_target_overrides_default_minimum_for_lifecycle_only(
    catalog: dict,
) -> None:
    """An explicit later runtime can diagnose removal for a valid old plugin."""
    assert (
        lifecycle_evidence(("db", "legacy"), (1, 2), catalog, "4.4.0").status
        == "removed"
    )
    assert (
        lifecycle_evidence(("db", "legacy"), (1, 2), catalog, "v4.3.0").status
        == "deprecated"
    )
    assert lifecycle_evidence(("db", "legacy"), (1, 4), catalog, "v4.2.0") is None
    assert (
        lifecycle_evidence(("db", "legacy"), None, catalog, "v4.4.0").status
        == "removed"
    )
    with pytest.raises(CompatibilityTargetError, match="Unknown RotorHazard target"):
        resolve_target("latest", catalog)


def test_ambiguous_same_api_snapshots_and_channels_are_conservative() -> None:
    """A later patch or dev comment must not retroactively deprecate older code."""
    current = "    def legacy(self): pass\n"
    deprecated = (
        "    def legacy(self):\n"
        "        # Deprecated. Keep for compatibility.\n"
        "        pass\n"
    )
    catalog = build_catalog(
        [snapshot("v4.2.0", 2, current), snapshot("v4.2.1", 2, deprecated)]
    )
    assert lifecycle_evidence(("db", "legacy"), (1, 2), catalog) is None
    assert (
        lifecycle_evidence(("db", "legacy"), (1, 2), catalog, "v4.2.1").status
        == "deprecated"
    )
    catalog = build_catalog(
        [
            snapshot("v4.2.0", 2, current),
            snapshot("v4.3.0-beta.1", 2, deprecated, channel="prerelease"),
        ]
    )
    assert lifecycle_evidence(("db", "legacy"), (1, 2), catalog) is None


@pytest.mark.parametrize(
    "method",
    [
        (
            "    def legacy(self):\n"
            "        if condition:\n"
            "            # Deprecated. Only a conditional operation.\n"
            "            pass\n"
        ),
        (
            "    def legacy(self):\n"
            "        value = 'Deprecated. This is data'\n"
            "        return value\n"
        ),
        (
            "    def legacy(self):\n"
            "        # Convert values with leading zeroes removed\n"
            "        pass\n"
        ),
        (
            "    def legacy(self,\n"
            "        # Deprecated. This argument only.\n"
            "        old=None,\n"
            "    ):\n"
            "        pass\n"
        ),
    ],
)
def test_conditional_comments_strings_and_parameter_notes_are_not_deprecations(
    method: str,
) -> None:
    """Only a supported unconditional member-level marker is evidence."""
    _, source = snapshot("v4.2.0", 2, method)
    _, definitions = extract_api(source)
    assert "deprecation" not in definitions["db.legacy"]


@pytest.mark.parametrize(
    "mutation",
    [
        "source",
        "hash",
        "target",
        "present",
        "replacement",
        "partial_replacement",
        "duplicate",
        "quote",
    ],
)
def test_removal_metadata_requires_valid_provenance(
    catalog: dict, mutation: str
) -> None:
    """Reject mutable sources, invented replacements, contradictions, and bad refs."""
    notice = catalog["removals"][0]
    if mutation == "source":
        notice["source"] = "https://example.com/notice"
    elif mutation == "hash":
        notice["sha256"] = "invalid"
    elif mutation == "target":
        notice["snapshots"] = ["v9.0.0"]
    elif mutation == "present":
        notice["snapshots"] = ["v4.2.0"]
    elif mutation == "replacement":
        notice["replacement"] = "db.invented"
    elif mutation == "partial_replacement":
        notice["replacement"] = "db.pilot"
    elif mutation == "duplicate":
        catalog["removals"].append(deepcopy(notice))
    else:
        notice["quote"] = "This member might change."
    with pytest.raises(ValueError, match="RHAPI"):
        validate_catalog(catalog)


def test_regenerator_verifies_reviewed_notice_against_pinned_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A changed upstream quote/hash fails generation before publication."""
    pin, source = snapshot("v4.4.0", 4, "")
    notice = removal()

    def git(_repository: Path, _command: str, object_path: str) -> str:
        return (
            notice["quote"] + "\n" if object_path.endswith(":doc/notice.md") else source
        )

    monkeypatch.setattr(update, "git", git)
    result = update.regenerate(tmp_path, [pin], removals=[notice])
    assert result["removals"] == [notice]
    broken = deepcopy(notice)
    broken["sha256"] = "c" * 64
    with pytest.raises(ValueError, match="source changed"):
        update.regenerate(tmp_path, [pin], removals=[broken])


@pytest.mark.parametrize(
    "body",
    [
        "rhapi.config.get_item('section', 'name')",
        "config = rhapi.config\n    config.get_item('section', 'name')",
        "get = rhapi.config.get_item\n    get('section', 'name')",
    ],
)
def test_real_deprecations_are_nonblocking_and_located(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    body: str,
) -> None:
    """Verified official comments yield warnings through existing controls."""
    valid_manifest["required_rhapi_version"] = "1.3"
    root = repository_factory(valid_manifest)
    (root / "custom_plugins/example/__init__.py").write_text(
        f"def initialize(rhapi):\n    {body}\n"
    )
    result = ValidationEngine().run(ValidationContext(root))
    assert result.exit_code == 0
    assert len(result.diagnostics) == 1
    diagnostic = result.diagnostics[0]
    assert diagnostic.code == "RH005"
    assert diagnostic.severity is Severity.WARNING
    assert "available but deprecated" in diagnostic.message
    assert "declared RHAPI 1.3" in diagnostic.message
    assert "#L" in diagnostic.help
    assert "Official replacement" not in diagnostic.help
    assert diagnostic.line in (2, 3)
    selection = RuleSelection.from_selectors(
        (r.code for r in ValidationEngine().rules), ignore="RH005"
    )
    assert (
        not ValidationEngine()
        .run(ValidationContext(root), selection=selection)
        .diagnostics
    )


@pytest.mark.parametrize(
    "body",
    [
        "rhapi.config.get('section', 'name')",
        "rhapi.db.option('custom_plugin_option')",
        (
            "if hasattr(rhapi.config, 'get_item'):\n"
            "        rhapi.config.get_item('section', 'name')"
        ),
        (
            "try:\n"
            "        rhapi.config.get_item('section', 'name')\n"
            "    except AttributeError:\n"
            "        pass"
        ),
        "config = object()\n    config.get_item('section', 'name')",
    ],
)
def test_valid_dynamic_and_guarded_usage_does_not_warn(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    body: str,
) -> None:
    """Conditional deprecation of some option names does not deprecate all calls."""
    valid_manifest["required_rhapi_version"] = "1.3"
    root = repository_factory(valid_manifest)
    (root / "custom_plugins/example/__init__.py").write_text(
        f"def initialize(rhapi):\n    {body}\n"
    )
    assert not ValidationEngine().run(ValidationContext(root)).diagnostics


def test_target_cli_env_precedence_and_unknown_target_exit(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """CLI, local env, and Action input share explicit offline configuration."""
    root = repository_factory(valid_manifest)
    (root / "custom_plugins/example/__init__.py").write_text(
        "def initialize(rhapi):\n    rhapi.config.get_item('section', 'name')\n"
    )
    monkeypatch.setenv("GITHUB_WORKSPACE", str(root))
    stream = StringIO()
    monkeypatch.setattr("rhfest.core.Reporter", lambda: Reporter(stream, color=False))
    monkeypatch.setenv("INPUT_TARGET", "v4.3.0")
    with pytest.raises(SystemExit) as result:
        main(["--select", "RH005"])
    assert result.value.code == 0
    assert "available but deprecated" in stream.getvalue()
    stream.seek(0)
    stream.truncate()
    monkeypatch.setenv("RHFEST_TARGET", "v4.2.0")
    with pytest.raises(SystemExit) as result:
        main(["--select", "RH005"])
    assert result.value.code == 0
    assert "RH005 Public RHAPI" not in stream.getvalue()
    with pytest.raises(SystemExit) as result:
        main(["--select", "RH005", "--target", "4.3.0"])
    assert result.value.code == 0
    assert "available but deprecated" in stream.getvalue()
    with pytest.raises(SystemExit) as result:
        main(["--target", "latest"])
    assert result.value.code == 2
    assert "Unknown RotorHazard target" in capsys.readouterr().err


def test_removal_rule_uses_explicit_target_and_reports_replacement(
    catalog: dict,
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An old minimum is legitimate until a removed runtime is explicitly selected."""
    monkeypatch.setattr("rhfest.compatibility.rules.load_catalog", lambda: catalog)
    root = repository_factory(valid_manifest)
    (root / "custom_plugins/example/__init__.py").write_text(
        "def initialize(rhapi):\n    rhapi.db.legacy()\n"
    )
    assert not ValidationEngine().run(ValidationContext(root)).diagnostics
    result = ValidationEngine().run(ValidationContext(root, target_snapshot="v4.4.0"))
    diagnostic = result.diagnostics[0]
    assert result.exit_code == 0
    assert diagnostic.code == "RH005"
    assert "documented as removed" in diagnostic.message
    assert "RotorHazard v4.4.0" in diagnostic.message
    assert "Official replacement: rhapi.db.pilots" in diagnostic.help


def test_bundled_notice_coverage_and_real_target_smoke(tmp_path: Path) -> None:
    """Verify three deprecated config aliases and no invented removal records."""
    catalog = load_catalog()
    validate_catalog(catalog)
    deprecated = {
        name
        for name, variants in catalog["members"].items()
        if any("deprecation" in v["definition"] for v in variants)
    }
    assert {"config.config", "config.get_item", "config.set_item"} <= deprecated
    stream = StringIO()
    with pytest.raises(CompatibilityTargetError):
        run_rhfest(tmp_path, Reporter(stream), target="latest")


def test_exact_notice_quote_is_verified_independently_of_digest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unchanged file hash cannot validate a quote pointing to the wrong line."""
    pin, source = snapshot("v4.4.0", 4, "")
    notice = removal()
    document = "Release notes\n" + notice["quote"] + "\n"
    notice["sha256"] = hashlib.sha256(document.encode()).hexdigest()
    monkeypatch.setattr(
        update,
        "git",
        lambda _root, _command, path: (
            document if path.endswith(":doc/notice.md") else source
        ),
    )
    with pytest.raises(ValueError, match="source changed"):
        update.regenerate(tmp_path, [pin], removals=[notice])
    notice["line"] = 2
    notice["source"] = notice["source"].replace("#L1", "#L2")
    assert update.regenerate(tmp_path, [pin], removals=[notice])["removals"] == [notice]


def test_target_major_requires_explicit_review(
    catalog: dict,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Never extrapolate a removal notice or enable a new API major automatically."""
    catalog["snapshots"][-1]["api_version"] = "2.0"
    assert lifecycle_evidence(("db", "legacy"), (1, 2), catalog, "v4.4.0") is None
    monkeypatch.setattr("rhfest.core.load_catalog", lambda: catalog)
    with pytest.raises(CompatibilityTargetError, match="major requires review"):
        run_rhfest(tmp_path, Reporter(StringIO()), target="v4.4.0")

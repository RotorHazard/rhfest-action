"""Check real API history and conservative, nonblocking minimum-version rules."""

import ast
import hashlib
import json
import sys
from collections.abc import Callable
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from rhfest.compatibility import update
from rhfest.compatibility.catalog import (
    build_catalog,
    extract_api,
    load_catalog,
    method_signature,
    parse_api_version,
    render_catalog,
    required_api,
    validate_catalog,
)
from rhfest.compatibility.update import regenerate
from rhfest.engine import ValidationEngine
from rhfest.models import RuleFamily, Severity, ValidationContext
from rhfest.selection import RuleSelection


def upstream(minor: int, method: str = "") -> str:
    """Use a minimal upstream module that must never be executed."""
    return (
        "raise RuntimeError('upstream must not execute')\n"
        f"API_VERSION_MAJOR = 1\nAPI_VERSION_MINOR = {minor}\n"
        "class RHAPI:\n"
        "    def __init__(self):\n        self.db = DatabaseAPI()\n"
        "class DatabaseAPI:\n"
        "    @property\n    def pilots(self): return []\n" + method
    )


def snapshot(tag: str, source: str) -> tuple[dict, str]:
    """Pin a deterministic fixture without referring to a real local checkout."""
    return (
        {
            "tag": tag,
            "commit": "a" * 40,
            "sha256": hashlib.sha256(source.encode()).hexdigest(),
            "source": "https://github.com/RotorHazard/RotorHazard/blob/"
            + "a" * 40
            + "/src/server/RHAPI.py",
        },
        source,
    )


def test_extract_and_render_without_execution() -> None:
    """Retain availability changes and signatures with stable serialized output."""
    old = upstream(2)
    new = upstream(
        4,
        "    def new(self, pilot, /, optional=None, *, enabled=True, "
        "required, **kwargs): pass\n",
    )
    catalog = build_catalog([snapshot("v4.2.0", old), snapshot("v4.4.0", new)])
    assert extract_api(new)[0] == "1.4"
    assert catalog["members"]["db.pilots"][0]["definition"]["kind"] == "property"
    definition = catalog["members"]["db.new"][0]["definition"]
    assert definition["signature"] == {
        "positional_only": ["pilot"],
        "positional": ["optional"],
        "keyword_only": ["enabled", "required"],
        "required": ["pilot", "required"],
        "vararg": None,
        "kwarg": "kwargs",
    }
    assert required_api(("db", "new"), (1, 2), catalog)["api_version"] == "1.4"
    assert required_api(("db", "pilots"), (1, 2), catalog) is None
    assert json.loads(render_catalog(catalog)) == catalog
    assert render_catalog(catalog) == render_catalog(
        build_catalog([snapshot("v4.2.0", old), snapshot("v4.4.0", new)])
    )


@pytest.mark.parametrize("value", [None, "1", "1.2.3", 1.2, "bad", "\u0661.\u0662"])
def test_invalid_api_versions(value: object) -> None:
    """Do not coerce malformed manifest versions into a comparison."""
    assert parse_api_version(value) is None


def test_numeric_versions_and_unknown_coverage() -> None:
    """Do not compare lexically, infer across majors, or extrapolate coverage."""
    catalog = build_catalog(
        [
            snapshot("v4.9.0", upstream(9)),
            snapshot("v4.10.0", upstream(10, "    def new(self): pass\n")),
        ]
    )
    assert required_api(("db", "new"), (1, 9), catalog)["api_version"] == "1.10"
    for version in ((1, 10), (1, 8), (1, 11), (2, 0)):
        assert required_api(("db", "new"), version, catalog) is None
    assert required_api(("unknown",), (1, 9), catalog) is None


@pytest.mark.parametrize(
    "source",
    [
        "API_VERSION_MAJOR = 1\nAPI_VERSION_MINOR = compute()",
        "API_VERSION_MAJOR = True\nAPI_VERSION_MINOR = 0",
        upstream(2) + "\nAPI_VERSION_MINOR = compute()\n",
        upstream(2).replace("class DatabaseAPI:", "class DatabaseAPI(ImportedBase):"),
        upstream(2).replace("DatabaseAPI()", "ImportedNamespace()"),
        upstream(2).replace(
            "self.db = DatabaseAPI()", "if True:\n            self.db = DatabaseAPI()"
        ),
    ],
)
def test_changed_upstream_structure_requires_review(source: str) -> None:
    """Changed source formats fail updates instead of silently losing coverage."""
    with pytest.raises(ValueError, match=r"RHAPI|namespace|inheritance"):
        extract_api(source)


def test_decorated_signatures_are_unknown() -> None:
    """Do not pretend arbitrary wrappers preserve the wrapped call signature."""
    node = ast.parse("@wrapper\ndef method(self, pilot): pass").body[0]
    assert method_signature(node) is None


def test_bundled_real_api_history() -> None:
    """Exercise verified upstream data offline, including an API minor jump."""
    catalog = load_catalog()
    evidence = required_api(("db", "pilotrun_alter"), (1, 2), catalog)
    assert evidence["api_version"] == "1.7"
    assert evidence["ref"] == "v4.5.1"
    assert evidence["commit"] in evidence["source"]
    assert required_api(("db", "pilotrun_alter"), (1, 7), catalog) is None
    assert required_api(("db", "pilotrun_alter"), (1, 6), catalog) is None
    assert len({release["id"] for release in catalog["snapshots"]}) == len(
        catalog["snapshots"]
    )


def test_regeneration_rejects_mutable_refs(tmp_path: Path) -> None:
    """Reproduction must use pinned commits, not whatever main points at today."""
    with pytest.raises(ValueError, match="immutable"):
        regenerate(tmp_path, [{"tag": "v4.4.0", "commit": "main"}])


@pytest.mark.parametrize("mutation", ["schema", "source", "release", "member"])
def test_catalog_schema_and_provenance_validation(mutation: str) -> None:
    """Unknown schemas and invalid references cannot yield compatibility claims."""
    catalog = deepcopy(load_catalog())
    if mutation == "schema":
        catalog["schema_version"] += 1
    elif mutation == "source":
        catalog["source_path"] = "different.py"
    elif mutation == "release":
        catalog["snapshots"][0]["commit"] = "main"
    else:
        catalog["members"]["db.pilots"][0]["snapshots"] = ["v99.0.0"]
    with pytest.raises(ValueError, match="RHAPI"):
        validate_catalog(catalog)


def test_offline_regeneration_and_failed_update_preserve_data(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Offline reproduction never requests the network or publishes partial data."""
    source = upstream(2)
    path = tmp_path / "catalog.json"
    catalog = build_catalog([snapshot("v4.2.0", source)])
    original = render_catalog(catalog)
    path.write_text(original)
    monkeypatch.setattr(update, "git", lambda *_: source)

    def network_forbidden(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("Offline catalog reproduction accessed the network")

    monkeypatch.setattr(update.requests, "get", network_forbidden)
    monkeypatch.setattr(
        sys,
        "argv",
        ["update", "--repository", str(tmp_path), "--output", str(path), "--check"],
    )
    assert update.main() == 0
    monkeypatch.setattr(update, "git", lambda *_: "API_VERSION_MAJOR = compute()")
    monkeypatch.setattr(
        sys, "argv", ["update", "--repository", str(tmp_path), "--output", str(path)]
    )
    with pytest.raises(SystemExit) as failure:
        update.main()
    assert failure.value.code == 2
    assert path.read_text() == original


def test_published_releases_are_paginated_and_pinned(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Publishing order, drafts, and annotated tags do not change source identity."""
    pages = []
    draft = {"tag_name": "v4.0.0", "draft": True, "prerelease": False}
    stable = {"tag_name": "v4.2.0", "draft": False, "prerelease": False}

    class Response:
        def __init__(self, data: list) -> None:
            self.data = data

        def raise_for_status(self) -> None:
            pass

        def json(self) -> list:
            return self.data

    def get(_url: str, **kwargs: Any) -> Response:
        if not _url.endswith("/releases"):
            return Response({"default_branch": "main"})
        page = kwargs["params"]["page"]
        pages.append(page)
        return Response([draft] * 100 if page == 1 else [stable])

    monkeypatch.setattr(update.requests, "get", get)
    refs = (
        "b" * 40
        + "\trefs/tags/v4.2.0\n"
        + "a" * 40
        + "\trefs/tags/v4.2.0^{}\n"
        + "c" * 40
        + "\trefs/heads/main\n"
    )
    monkeypatch.setattr(
        update,
        "git",
        lambda _repository, command, *_: "d" * 40 if command == "log" else refs,
    )
    assert update.official_snapshots(tmp_path) == [
        {"id": "v4.2.0", "ref": "v4.2.0", "channel": "stable", "commit": "a" * 40},
        {
            "id": "development:" + "d" * 40,
            "ref": "main",
            "channel": "development",
            "commit": "d" * 40,
        },
    ]
    assert pages == [1, 2]


@pytest.mark.parametrize(
    "body",
    [
        "rhapi.db.pilotrun_alter(1)",
        "api = rhapi\n    api.db.pilotrun_alter(1)",
        "db = rhapi.db\n    db.pilotrun_alter(1)",
        "method = rhapi.db.pilotrun_alter\n    method(1)",
    ],
)
def test_warns_about_unguarded_new_members(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    body: str,
) -> None:
    """A low manifest version yields a located warning without failing builds."""
    root = repository_factory(valid_manifest)
    path = root / "custom_plugins/example/__init__.py"
    path.write_text(f"def initialize(rhapi):\n    {body}\n")
    result = ValidationEngine().run(ValidationContext(root))
    assert result.exit_code == 0
    assert len(result.diagnostics) == 1
    diagnostic = result.diagnostics[0]
    assert diagnostic.code == "RH003"
    assert diagnostic.severity is Severity.WARNING
    assert diagnostic.family is RuleFamily.ROTORHAZARD
    assert "1.7" in diagnostic.message
    assert "1.2" in diagnostic.message
    assert "db.pilotrun_alter" in diagnostic.message
    assert diagnostic.path == "custom_plugins/example/__init__.py"
    assert diagnostic.line in (2, 3)
    assert diagnostic.column >= 1
    assert "https://github.com/RotorHazard/RotorHazard/blob/" in diagnostic.help
    selection = RuleSelection.from_selectors(
        (rule.code for rule in ValidationEngine().rules), ignore="RH003"
    )
    assert (
        not ValidationEngine()
        .run(ValidationContext(root), selection=selection)
        .diagnostics
    )


@pytest.mark.parametrize(
    "body",
    [
        "rhapi.db.pilots",
        "api = object()\n    api.db.pilotrun_alter(1)",
        "api = rhapi\n    api = object()\n    api.db.pilotrun_alter(1)",
        "if hasattr(rhapi.db, 'pilotrun_alter'):\n        rhapi.db.pilotrun_alter(1)",
        "if rhapi.API_VERSION_MINOR >= 7:\n        rhapi.db.pilotrun_alter(1)",
        "hasattr(rhapi.db, 'pilotrun_alter') and rhapi.db.pilotrun_alter(1)",
        "getattr(rhapi.db, 'pilotrun_alter', lambda *args: None)(1)",
        (
            "if not hasattr(rhapi.db, 'pilotrun_alter'):\n"
            "        return\n    rhapi.db.pilotrun_alter(1)"
        ),
        (
            "try:\n        rhapi.db.pilotrun_alter(1)\n"
            "    except AttributeError:\n        pass"
        ),
        (
            "if True:\n        api = rhapi.db\n    else:\n"
            "        api = rhapi.ui\n    api.pilotrun_alter(1)"
        ),
        "[rhapi.db.pilotrun_alter(1) for rhapi in objects]",
        "'rhapi.db.pilotrun_alter(1)' # rhapi.db.pilotrun_alter(1)",
        "rhapi.unknown.dynamic()",
    ],
)
def test_conservative_false_positive_guards(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    body: str,
) -> None:
    """Unknown provenance and optional features must not raise the minimum."""
    root = repository_factory(valid_manifest)
    (root / "custom_plugins/example/__init__.py").write_text(
        f"def initialize(rhapi):\n    {body}\n"
    )
    assert not ValidationEngine().run(ValidationContext(root)).diagnostics


@pytest.mark.parametrize("declared", ["1.7", "1.6", "1.99", "2.0", "bad", None])
def test_satisfied_and_uncovered_manifests(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    declared: Any,
) -> None:
    """Do not invent compatibility evidence for uncovered or invalid versions."""
    valid_manifest["required_rhapi_version"] = declared
    root = repository_factory(valid_manifest)
    (root / "custom_plugins/example/__init__.py").write_text(
        "def initialize(rhapi):\n    rhapi.db.pilotrun_alter(1)\n"
    )
    result = ValidationEngine().run(ValidationContext(root))
    assert not any(item.code == "RH003" for item in result.diagnostics)


def development_snapshot(
    minor: int, method: str = "", commit: str = "b"
) -> tuple[dict, str]:
    """Represent an immutable observation on an official development branch."""
    provenance, source = snapshot("main", upstream(minor, method))
    provenance.pop("tag")
    provenance.update(
        id="development:" + commit * 40,
        ref="main",
        channel="development",
        commit=commit * 40,
        source="https://github.com/RotorHazard/RotorHazard/blob/"
        f"{commit * 40}/src/server/RHAPI.py",
    )
    return provenance, source


def test_development_history_does_not_lower_published_minimum() -> None:
    """An upstream version bump at release must preserve the stable contract."""
    method = "    def new(self): pass\n"
    catalog = build_catalog(
        [
            snapshot("v4.2.0", upstream(2)),
            development_snapshot(2, method),
            snapshot("v4.3.0", upstream(3, method)),
        ]
    )
    validate_catalog(catalog)
    evidence = required_api(("db", "new"), (1, 2), catalog)
    assert evidence["api_version"] == "1.3"
    assert evidence["channel"] == "stable"
    assert required_api(("db", "new"), (1, 3), catalog) is None


def test_development_only_member_is_not_treated_as_published() -> None:
    """Identical API numbers do not make unpublished members part of a release."""
    catalog = build_catalog(
        [
            snapshot("v4.2.0", upstream(2)),
            development_snapshot(2, "    def new(self): pass\n"),
        ]
    )
    assert required_api(("db", "new"), (1, 2), catalog)["channel"] == "development"


def test_older_development_target_survives_later_version_bump() -> None:
    """Retained observations prevent false warnings for known development APIs."""
    method = "    def new(self): pass\n"
    catalog = build_catalog(
        [
            snapshot("v4.2.0", upstream(2)),
            development_snapshot(13, method),
            development_snapshot(14, method, "c"),
        ]
    )
    assert required_api(("db", "new"), (1, 13), catalog) is None
    assert required_api(("db", "new"), (1, 2), catalog)["api_version"] == "1.13"


def test_prerelease_evidence_is_qualified() -> None:
    """Published prereleases retain their channel instead of becoming stable."""
    provenance, source = snapshot(
        "v4.3.0-beta.1", upstream(3, "    def new(self): pass\n")
    )
    provenance["channel"] = "prerelease"
    catalog = build_catalog([snapshot("v4.2.0", upstream(2)), (provenance, source)])
    assert required_api(("db", "new"), (1, 2), catalog)["channel"] == "prerelease"


def test_refresh_retains_unique_development_history(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Refresh appends observations without duplicating pins or losing old ones."""
    previous = build_catalog([development_snapshot(13)])
    current = [development_snapshot(14, commit="c")[0]]
    monkeypatch.setattr(update, "official_snapshots", lambda _: current)
    pins = update.refresh_pins(tmp_path, previous)
    assert [pin["commit"] for pin in pins] == ["c" * 40, "b" * 40]
    assert (
        update.refresh_pins(tmp_path, {"schema_version": 2, "snapshots": pins}) == pins
    )


def test_schema_migration_is_explicit() -> None:
    """Old releases migrate without inventing development or future schemas."""
    assert update.snapshot_pins(
        {"schema_version": 1, "releases": [{"tag": "v4.2.0", "commit": "a" * 40}]}
    ) == [{"id": "v4.2.0", "ref": "v4.2.0", "channel": "stable", "commit": "a" * 40}]
    with pytest.raises(ValueError, match="migration"):
        update.snapshot_pins({"schema_version": 99})


def test_bundled_development_api_has_observed_members() -> None:
    """The real development API is covered without guessing a release number."""
    catalog = load_catalog()
    dev = [item for item in catalog["snapshots"] if item["channel"] == "development"]
    assert any(item["api_version"] == "1.13" for item in dev)
    assert required_api(("db", "pilotrun_alter"), (1, 13), catalog) is None


@pytest.mark.parametrize("channel", ["development", "prerelease"])
def test_unpublished_contract_diagnostic_is_explicit(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    channel: str,
) -> None:
    """Warnings distinguish observed development APIs from stable requirements."""
    method = "    def new(self): pass\n"
    if channel == "development":
        newer = development_snapshot(13, method)
    else:
        provenance, source = snapshot("v4.6.0-beta.1", upstream(13, method))
        provenance["channel"] = channel
        newer = provenance, source
    catalog = build_catalog([snapshot("v4.2.0", upstream(2)), newer])
    monkeypatch.setattr("rhfest.compatibility.rules.load_catalog", lambda: catalog)
    root = repository_factory(valid_manifest)
    (root / "custom_plugins/example/__init__.py").write_text(
        "def initialize(rhapi):\n    rhapi.db.new()\n"
    )
    result = ValidationEngine().run(ValidationContext(root))
    assert result.exit_code == 0
    assert len(result.diagnostics) == 1
    assert f"{channel} snapshot" in result.diagnostics[0].message
    assert "1.13" in result.diagnostics[0].message
    assert "requires RHAPI" not in result.diagnostics[0].message

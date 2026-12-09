"""End-to-end regression and process-status tests."""

from collections.abc import Callable
from io import StringIO
from pathlib import Path
from typing import Any

import pytest

from rhfest.const import RHFEST_VERSION
from rhfest.core import detect_base_path, main, run_rhfest
from rhfest.report import Reporter


def test_version_option_without_a_plugin_repository(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Version inspection succeeds without discovering or validating a plugin."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GITHUB_WORKSPACE", raising=False)

    with pytest.raises(SystemExit) as result:
        main(["--version"])

    assert result.value.code == 0
    output = capsys.readouterr()
    assert output.out == f"RHFest {RHFEST_VERSION}\n"
    assert output.err == ""


@pytest.mark.parametrize(
    "action_ref", [None, "v3", "d4c698c095e92988efac768aebc6e5daa2876e94"]
)
def test_version_and_action_reference_are_reported_separately(
    monkeypatch: pytest.MonkeyPatch,
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    action_ref: str | None,
) -> None:
    """Pinned and moving refs retain the readable version in validation logs."""
    if action_ref is None:
        monkeypatch.delenv("GITHUB_ACTION_REF", raising=False)
    else:
        monkeypatch.setenv("GITHUB_ACTION_REF", action_ref)
    stream = StringIO()
    status = run_rhfest(
        repository_factory(valid_manifest),
        Reporter(stream, github_actions=True, show_debug_tree=False),
    )

    lines = stream.getvalue().splitlines()
    assert status == 0
    assert lines[0] == f"RHFest version: {RHFEST_VERSION}"
    if action_ref is None:
        assert "Action reference:" not in stream.getvalue()
    else:
        assert lines[1] == f"Action reference: {action_ref}"
    assert lines[-1] == "All checks passed!"


def test_detect_base_path_prefers_github_workspace(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """GitHub Actions should use the explicitly provided workspace."""
    monkeypatch.setenv("GITHUB_WORKSPACE", str(tmp_path))

    assert detect_base_path() == tmp_path.resolve()


def test_detect_base_path_uses_current_directory(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """The CLI and native hook validate cwd even when a legacy /repo exists."""
    monkeypatch.delenv("GITHUB_WORKSPACE", raising=False)
    monkeypatch.chdir(tmp_path)
    original_is_dir = Path.is_dir
    monkeypatch.setattr(
        Path, "is_dir", lambda path: path == Path("/repo") or original_is_dir(path)
    )

    assert detect_base_path() == tmp_path.resolve()


@pytest.mark.parametrize(
    ("manifest_change", "expected_status"),
    [
        (lambda manifest: None, 0),
        (lambda manifest: manifest.update(version="invalid"), 1),
        (lambda manifest: manifest.update(domain="other"), 1),
    ],
)
def test_representative_repository_outcomes(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    manifest_change: Callable[[dict[str, Any]], object],
    expected_status: int,
) -> None:
    """Repositories accepted/rejected before migration retain their outcome."""
    manifest_change(valid_manifest)
    repository = repository_factory(valid_manifest)
    stream = StringIO()

    status = run_rhfest(
        repository,
        Reporter(stream, github_actions=False, show_debug_tree=False),
    )

    assert status == expected_status
    if expected_status:
        assert "Found 1 error." in stream.getvalue()
    else:
        assert "All checks passed!" in stream.getvalue()


def test_invalid_manifest_json_returns_reported_failure(tmp_path: Path) -> None:
    """The CLI reports MAN000 and returns one instead of raising a traceback."""
    plugin_dir = tmp_path / "custom_plugins" / "example"
    plugin_dir.mkdir(parents=True)
    (plugin_dir / "__init__.py").write_text(
        "def initialize(rhapi):\n    pass\n",
        encoding="utf-8",
    )
    (plugin_dir / "manifest.json").write_text('{"domain": }\n', encoding="utf-8")
    stream = StringIO()

    status = run_rhfest(
        tmp_path,
        Reporter(stream, github_actions=False, show_debug_tree=False, color=False),
    )

    assert status == 1
    assert "error: MAN000 Unable to parse manifest JSON" in stream.getvalue()
    assert " --> custom_plugins/example/manifest.json:1:12" in stream.getvalue()
    assert "help: Fix the JSON syntax in manifest.json." in stream.getvalue()
    assert stream.getvalue().endswith("Found 1 error.\n")

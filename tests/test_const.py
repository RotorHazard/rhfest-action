"""Verify installed package metadata agrees with the release source."""

import tomllib
from pathlib import Path

from rhfest.const import RHFEST_VERSION


def test_installed_version_matches_project() -> None:
    """An installed package reports the version prepared for its source."""
    project = Path(__file__).resolve().parents[1] / "pyproject.toml"
    metadata = tomllib.loads(project.read_text(encoding="utf-8"))

    assert f"v{metadata['project']['version']}" == RHFEST_VERSION

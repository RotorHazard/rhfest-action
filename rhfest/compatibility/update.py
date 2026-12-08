"""Regenerate the bundled RHAPI catalog from pinned official release sources."""

import argparse
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

import requests

from rhfest.compatibility.catalog import (
    REPOSITORY,
    SOURCE_PATH,
    build_catalog,
    render_catalog,
    validate_catalog,
)

CATALOG_PATH = Path(__file__).parent / "data" / "catalog.json"
REMOVALS_PATH = Path(__file__).parent / "data" / "removals.json"
RELEASE_TAG = re.compile(r"v?([0-9]+)\.([0-9]+)\.([0-9]+)(?:-([0-9A-Za-z.-]+))?")


def git(repository: Path, *arguments: str) -> str:
    """Read repository objects without checking out or executing upstream code."""
    return subprocess.check_output(  # noqa: S603
        ["git", "-C", str(repository), *arguments],  # noqa: S607
        timeout=30,
    ).decode("utf-8")


def official_snapshots(repository: Path) -> list[dict]:
    """Pin published releases and the official default branch to immutable commits."""
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    tags = {}
    page = 1
    while True:
        response = requests.get(
            f"https://api.github.com/repos/{REPOSITORY}/releases",
            headers=headers,
            params={"per_page": 100, "page": page},
            timeout=30,
        )
        response.raise_for_status()
        data = response.json()
        for release in data:
            tag = release["tag_name"]
            match = RELEASE_TAG.fullmatch(tag)
            if not match or int(match[1]) < 4 or release["draft"]:
                continue
            prerelease = bool(release["prerelease"] or match[4])
            if prerelease and tuple(int(match[i]) for i in (1, 2, 3)) == (4, 0, 0):
                continue
            tags[tag] = "prerelease" if prerelease else "stable"
        if len(data) < 100:
            break
        page += 1
    if not any(channel == "stable" for channel in tags.values()):
        raise ValueError("No official stable RotorHazard releases discovered")
    response = requests.get(
        f"https://api.github.com/repos/{REPOSITORY}", headers=headers, timeout=30
    )
    response.raise_for_status()
    branch = response.json()["default_branch"]
    remote = git(
        repository,
        "ls-remote",
        f"https://github.com/{REPOSITORY}.git",
        "refs/tags/*",
        f"refs/heads/{branch}",
    )
    refs = dict(line.split()[::-1] for line in remote.splitlines())
    pins = pin_refs(tags, branch, refs)
    development = pins[-1]
    # Ignore unrelated upstream commits: retain a new observation only when the
    # API source itself changes, including changes without an API version bump.
    commit = git(
        repository, "log", "-1", "--format=%H", development["commit"], "--", SOURCE_PATH
    ).strip()
    if re.fullmatch(r"[0-9a-f]{40}", commit) is None:
        raise ValueError("Cannot pin development API source history")
    development.update(commit=commit, id=f"development:{commit}")
    return pins


def pin_refs(tags: dict[str, str], branch: str, refs: dict[str, str]) -> list[dict]:
    """Resolve release tags and the default branch against official Git refs."""
    snapshots = []
    for tag in sorted(tags, key=release_order):
        ref = f"refs/tags/{tag}"
        commit = refs.get(f"{ref}^{{}}", refs.get(ref))
        if commit is None or re.fullmatch(r"[0-9a-f]{40}", commit) is None:
            msg = f"Cannot pin official release {tag}"
            raise ValueError(msg)
        snapshots.append(
            {"id": tag, "ref": tag, "channel": tags[tag], "commit": commit}
        )
    commit = refs.get(f"refs/heads/{branch}")
    if commit is None or re.fullmatch(r"[0-9a-f]{40}", commit) is None:
        raise ValueError("Cannot pin official development branch")
    snapshots.append(
        {
            "id": f"development:{commit}",
            "ref": branch,
            "channel": "development",
            "commit": commit,
        }
    )
    return snapshots


def release_order(tag: str) -> tuple:
    """Order numeric release components and prerelease tokens deterministically."""
    match = RELEASE_TAG.fullmatch(tag)
    suffix = tuple(
        (0, int(part)) if part.isdigit() else (1, part)
        for part in re.split(r"[.-]", match[4] or "")
    )
    return (*(int(match[i]) for i in (1, 2, 3)), not bool(match[4]), suffix)


def snapshot_pins(catalog: dict) -> list[dict]:
    """Migrate schema-1 release pins explicitly; reject unknown future formats."""
    if catalog["schema_version"] == 1:
        return [
            {
                "id": item["tag"],
                "ref": item["tag"],
                "channel": "stable",
                "commit": item["commit"],
            }
            for item in catalog["releases"]
        ]
    if catalog["schema_version"] in {2, 3}:
        return catalog["snapshots"]
    raise ValueError("Unsupported catalog schema; review the migration")


def refresh_pins(repository: Path, previous: dict | None) -> list[dict]:
    """Retain development history so a later API bump does not erase evidence."""
    current = official_snapshots(repository)
    identities = {item["id"] for item in current}
    history = (
        [
            item
            for item in snapshot_pins(previous)
            if item["channel"] == "development" and item["id"] not in identities
        ]
        if previous
        else []
    )
    return [*current, *sorted(history, key=lambda item: item["id"])]


def regenerate(
    repository: Path, snapshots_pins: list[dict], *, removals: list[dict] | None = None
) -> dict:
    """Rebuild all pinned inputs or fail before modifying the existing catalog."""
    snapshots = []
    for pin in snapshots_pins:
        commit = pin["commit"]
        if re.fullmatch(r"[0-9a-f]{40}", commit) is None:
            raise ValueError("Catalog release commits must be immutable SHA-1 IDs")
        source = git(repository, "show", f"{commit}:{SOURCE_PATH}")
        provenance = {
            **{key: pin[key] for key in ("id", "ref", "channel")},
            "commit": commit,
            "sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
            "source": f"https://github.com/{REPOSITORY}/blob/{commit}/{SOURCE_PATH}",
        }
        snapshots.append((provenance, source))
    notices = (
        json.loads(REMOVALS_PATH.read_text(encoding="utf-8"))
        if removals is None
        else removals
    )
    catalog = build_catalog(snapshots, removals=notices)
    validate_catalog(catalog)
    for notice in notices:
        source = git(repository, "show", f"{notice['commit']}:{notice['path']}")
        lines = source.splitlines()
        index = notice["line"] - 1
        if (
            hashlib.sha256(source.encode("utf-8")).hexdigest() != notice["sha256"]
            or index >= len(lines)
            or "\n".join(lines[index : index + len(notice["quote"].splitlines())])
            != notice["quote"]
        ):
            raise ValueError("RHAPI removal notice source changed; review its evidence")
    return catalog


def main() -> int:
    """Refresh published refs explicitly, otherwise reproduce the pinned catalog."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=CATALOG_PATH)
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="Discover official release and development refs (network required)",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Check reproducibility without writing output",
    )
    args = parser.parse_args()
    try:
        previous = (
            json.loads(args.output.read_text(encoding="utf-8"))
            if args.output.exists()
            else None
        )
        pins = (
            refresh_pins(args.repository, previous)
            if args.refresh
            else snapshot_pins(previous)
        )
        rendered = render_catalog(regenerate(args.repository, pins))
        if args.check:
            return int(
                not args.output.exists()
                or args.output.read_text(encoding="utf-8") != rendered
            )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        temporary = args.output.with_suffix(".tmp")
        temporary.write_text(rendered, encoding="utf-8")
        temporary.replace(args.output)
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        subprocess.CalledProcessError,
        requests.RequestException,
    ) as err:
        parser.exit(2, f"RHAPI catalog update failed: {err}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

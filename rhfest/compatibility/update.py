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
)

CATALOG_PATH = Path(__file__).parent / "data" / "catalog.json"
RELEASE_TAG = re.compile(r"v?([0-9]+)\.([0-9]+)\.([0-9]+)")


def git(repository: Path, *arguments: str) -> str:
    """Read repository objects without checking out or executing upstream code."""
    return subprocess.check_output(  # noqa: S603
        ["git", "-C", str(repository), *arguments],  # noqa: S607
        timeout=30,
    ).decode("utf-8")


def official_releases(repository: Path) -> list[dict]:
    """Pin all published semantic stable releases to upstream commit objects."""
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    tags = []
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
            match = RELEASE_TAG.fullmatch(release["tag_name"])
            if (
                match
                and int(match[1]) >= 4
                and not release["draft"]
                and not release["prerelease"]
            ):
                tags.append(release["tag_name"])
        if len(data) < 100:
            break
        page += 1
    remote = git(
        repository, "ls-remote", "--tags", f"https://github.com/{REPOSITORY}.git"
    )
    refs = dict(line.split()[::-1] for line in remote.splitlines())
    releases = []
    for tag in sorted(
        set(tags), key=lambda tag: tuple(map(int, RELEASE_TAG.fullmatch(tag).groups()))
    ):
        ref = f"refs/tags/{tag}"
        commit = refs.get(f"{ref}^{{}}", refs.get(ref))
        if commit is None or re.fullmatch(r"[0-9a-f]{40}", commit) is None:
            msg = f"Cannot pin official release {tag}"
            raise ValueError(msg)
        releases.append({"tag": tag, "commit": commit})
    if not releases:
        raise ValueError("No official stable RotorHazard releases discovered")
    return releases


def regenerate(repository: Path, releases: list[dict]) -> dict:
    """Rebuild all pinned inputs or fail before modifying the existing catalog."""
    snapshots = []
    for release in releases:
        commit = release["commit"]
        if re.fullmatch(r"[0-9a-f]{40}", commit) is None:
            raise ValueError("Catalog release commits must be immutable SHA-1 IDs")
        source = git(repository, "show", f"{commit}:{SOURCE_PATH}")
        provenance = {
            "tag": release["tag"],
            "commit": commit,
            "sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
            "source": f"https://github.com/{REPOSITORY}/blob/{commit}/{SOURCE_PATH}",
        }
        snapshots.append((provenance, source))
    return build_catalog(snapshots)


def main() -> int:
    """Refresh published refs explicitly, otherwise reproduce the pinned catalog."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=CATALOG_PATH)
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="Discover official release refs (network required)",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Check reproducibility without writing output",
    )
    args = parser.parse_args()
    try:
        releases = (
            official_releases(args.repository)
            if args.refresh
            else json.loads(args.output.read_text(encoding="utf-8"))["releases"]
        )
        rendered = render_catalog(regenerate(args.repository, releases))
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

"""Resolve exact snapshot coverage without inventing API or release ranges."""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True, slots=True)
class MemberCoverage:
    """Presence in one extracted snapshot; call shape may still be unknown."""

    snapshot: dict
    status: Literal["present", "absent", "unknown"]
    definition: dict | None = None


def member_coverage(
    path: tuple[str, ...], snapshots: tuple[dict, ...], catalog: dict
) -> tuple[MemberCoverage, ...]:
    """Only catalogued public paths have reviewed presence/absence coverage."""
    variants = catalog["members"].get(".".join(path), [])
    covered = {item["id"] for item in catalog["snapshots"]}
    definitions = {
        identity: variant["definition"]
        for variant in variants
        for identity in variant["snapshots"]
    }
    return tuple(
        MemberCoverage(
            snapshot,
            "unknown"
            if snapshot["id"] not in covered
            else "present"
            if snapshot["id"] in definitions
            else "absent"
            if variants
            else "unknown",
            definitions.get(snapshot["id"]),
        )
        for snapshot in snapshots
    )

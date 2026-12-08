"""Conservative lifecycle evidence and explicit RotorHazard target selection."""

from dataclasses import dataclass

from rhfest.compatibility.catalog import (
    CHANNEL_PRIORITY,
    SUPPORTED_API_MAJORS,
    parse_api_version,
)


class CompatibilityTargetError(ValueError):
    """An explicitly requested RotorHazard snapshot is not in the offline catalog."""


def resolve_target(value: str, catalog: dict) -> dict:
    """Accept only known immutable snapshot IDs, allowing a release's omitted v."""
    for snapshot in catalog["snapshots"]:
        identity = snapshot["id"]
        if value == identity or (
            snapshot["channel"] != "development"
            and value.removeprefix("v") == identity.removeprefix("v")
        ):
            return snapshot
    msg = f"Unknown RotorHazard target {value!r}; choose a bundled snapshot ID."
    raise CompatibilityTargetError(msg)


@dataclass(frozen=True, slots=True)
class LifecycleEvidence:
    """A consistently documented lifecycle state at covered target snapshots."""

    status: str
    message: str
    source: str
    snapshot: dict
    replacement: str | None = None


def lifecycle_evidence(
    path: tuple[str, ...],
    declared: tuple[int, int] | None,
    catalog: dict,
    target: str | None = None,
) -> LifecycleEvidence | None:
    """Do not extrapolate lifecycle state to a runtime or a different API major."""
    if declared is not None and declared[0] not in SUPPORTED_API_MAJORS:
        return None
    if target is not None:
        snapshots = [resolve_target(target, catalog)]
        target_api = parse_api_version(snapshots[0]["api_version"])
        if target_api[0] not in SUPPORTED_API_MAJORS or (
            declared is not None and target_api[0] != declared[0]
        ):
            return None
    elif declared is not None:
        snapshots = [
            snapshot
            for snapshot in catalog["snapshots"]
            if parse_api_version(snapshot["api_version"]) == declared
        ]
        if snapshots:
            priority = min(CHANNEL_PRIORITY[item["channel"]] for item in snapshots)
            snapshots = [
                item
                for item in snapshots
                if CHANNEL_PRIORITY[item["channel"]] == priority
            ]
    else:
        return None
    member = ".".join(path)
    results = []
    variants = catalog["members"].get(member, [])
    for snapshot in snapshots:
        definition = next(
            (
                variant["definition"]
                for variant in variants
                if snapshot["id"] in variant["snapshots"]
            ),
            None,
        )
        if definition is not None and "deprecation" in definition:
            marker = definition["deprecation"]
            results.append(
                LifecycleEvidence(
                    "deprecated",
                    marker["message"],
                    f"{snapshot['source']}#L{marker['line']}",
                    snapshot,
                )
            )
            continue
        notice = next(
            (
                item
                for item in catalog["removals"]
                if item["member"] == member and snapshot["id"] in item["snapshots"]
            ),
            None,
        )
        if definition is None and notice is not None:
            results.append(
                LifecycleEvidence(
                    "removed",
                    notice["quote"],
                    notice["source"],
                    snapshot,
                    notice.get("replacement"),
                )
            )
        else:
            return None
    if not results or len({item.status for item in results}) != 1:
        return None
    return results[0]

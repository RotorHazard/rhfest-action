"""Evidence-backed lifecycle advice from the latest bundled stable release."""

from dataclasses import dataclass

from rhfest.compatibility.catalog import parse_api_version, stable_snapshots
from rhfest.compatibility.resolver import member_coverage


@dataclass(frozen=True, slots=True)
class LifecycleEvidence:
    """Explicit lifecycle evidence for the latest applicable stable snapshot."""

    status: str
    message: str
    source: str
    snapshot: dict
    replacement: str | None = None


def lifecycle_evidence(
    path: tuple[str, ...],
    declared: tuple[int, int] | None,
    catalog: dict,
) -> LifecycleEvidence | None:
    """Advise only from explicit evidence in the latest applicable stable release."""
    if declared is None:
        return None
    snapshots = stable_snapshots((declared[0], 0), catalog)
    if not snapshots:
        return None
    snapshot = snapshots[-1]
    if parse_api_version(snapshot["api_version"]) < declared:
        return None
    coverage = member_coverage(path, (snapshot,), catalog)[0]
    definition = coverage.definition
    if definition is not None and "deprecation" in definition:
        marker = definition["deprecation"]
        return LifecycleEvidence(
            "deprecated",
            marker["message"],
            f"{snapshot['source']}#L{marker['line']}",
            snapshot,
        )
    notice = next(
        (
            item
            for item in catalog["removals"]
            if item["member"] == ".".join(path) and snapshot["id"] in item["snapshots"]
        ),
        None,
    )
    if definition is None and notice is not None:
        return LifecycleEvidence(
            "removed",
            notice["quote"],
            notice["source"],
            snapshot,
            notice.get("replacement"),
        )
    return None

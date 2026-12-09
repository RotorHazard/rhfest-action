"""Versioned, offline RHAPI availability data extracted without executing code."""

import ast
import json
import re
from collections import Counter
from functools import lru_cache
from importlib.resources import files
from typing import Any

from rhfest.compatibility.aliases import (
    dynamic_alias_value,
    method_alias,
    public_self_path,
    validate_aliases,
)
from rhfest.compatibility.decorators import supported_decorators, verified_forwarders
from rhfest.compatibility.markers import deprecation_marker
from rhfest.compatibility.provenance import (
    member_evidence,
    source_span,
    validate_member_sources,
)

SCHEMA_VERSION = 3
CHANNEL_PRIORITY = {"stable": 0, "prerelease": 1, "development": 2}
REPOSITORY = "RotorHazard/RotorHazard"
SOURCE_PATH = "src/server/RHAPI.py"
SUPPORTED_API_MAJORS = frozenset({1})


def parse_api_version(value: Any) -> tuple[int, int] | None:
    """Require major.minor components and compare them as integers."""
    if not isinstance(value, str) or re.fullmatch(r"[0-9]+\.[0-9]+", value) is None:
        return None
    major, minor = value.split(".")
    return int(major), int(minor)


def is_public(name: str) -> bool:
    """Include the documented translation shortcut but exclude private members."""
    return not name.startswith("_") or name == "__"


def method_signature(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    forwarders: frozenset[str] = frozenset(),
) -> dict | None:
    """Capture call shape; arbitrary decorators make the signature unknown."""
    if not supported_decorators(node, forwarders):
        return None
    args = node.args
    positional_only = [arg.arg for arg in args.posonlyargs]
    positional = [arg.arg for arg in args.args]
    required = (positional_only + positional)[
        : len(positional_only + positional) - len(args.defaults)
    ]
    if not any(
        isinstance(item, ast.Name) and item.id == "staticmethod"
        for item in node.decorator_list
    ):
        if positional_only:
            positional_only.pop(0)
        elif positional:
            positional.pop(0)
        else:
            return None
        required = required[1:]
    keyword_only = [arg.arg for arg in args.kwonlyargs]
    required += [
        arg.arg
        for arg, default in zip(args.kwonlyargs, args.kw_defaults, strict=True)
        if default is None
    ]
    return {
        "positional_only": positional_only,
        "positional": positional,
        "keyword_only": keyword_only,
        "required": required,
        "vararg": args.vararg.arg if args.vararg else None,
        "kwarg": args.kwarg.arg if args.kwarg else None,
    }


def class_members(
    node: ast.ClassDef, lines: list[str], forwarders: frozenset[str] = frozenset()
) -> dict[str, dict]:
    """Read explicit public definitions; unknown inheritance is not flattened."""
    if any(
        not isinstance(base, ast.Name) or base.id != "object" for base in node.bases
    ):
        msg = f"Unsupported inheritance in RHAPI class {node.name}"
        raise ValueError(msg)
    members = {}
    for item in node.body:
        if not isinstance(
            item, (ast.FunctionDef, ast.AsyncFunctionDef)
        ) or not is_public(item.name):
            continue
        is_property = any(
            (isinstance(decorator, ast.Name) and decorator.id == "property")
            or (
                isinstance(decorator, ast.Attribute)
                and decorator.attr in {"setter", "deleter"}
            )
            for decorator in item.decorator_list
        )
        members[item.name] = {
            "kind": "property" if is_property else "method",
            "signature": None if is_property else method_signature(item, forwarders),
            "_location": source_span(item),
        }
        marker = deprecation_marker(item, lines)
        if marker is not None:
            members[item.name]["deprecation"] = marker
    return members


def namespace_members(
    value: ast.expr,
    prefix: str,
    classes: dict[str, ast.ClassDef],
    lines: list[str],
    forwarders: frozenset[str] = frozenset(),
) -> dict[str, dict]:
    """Resolve public namespace constructors explicitly or request a review."""
    if not isinstance(value, ast.Call):
        return {}
    if not isinstance(value.func, ast.Name):
        raise TypeError("Dynamic RHAPI namespace constructor requires review")
    namespace = classes.get(value.func.id)
    if namespace is None:
        msg = f"Unknown namespace implementation: {value.func.id}"
        raise ValueError(msg)
    return {
        f"{prefix}.{name}": metadata
        for name, metadata in class_members(namespace, lines, forwarders).items()
    }


def constructor_members(
    root: ast.ClassDef,
    classes: dict[str, ast.ClassDef],
    lines: list[str],
    forwarders: frozenset[str] = frozenset(),
) -> dict[str, dict]:
    """Resolve explicit root attributes and their local namespace implementations."""
    members = {}
    initializers = [
        node
        for node in root.body
        if isinstance(node, ast.FunctionDef) and node.name == "__init__"
    ]
    if len(initializers) != 1:
        raise ValueError("Expected one RHAPI constructor")
    initializer = initializers[0]
    remaining = Counter(
        path[0]
        for item in ast.walk(initializer)
        if isinstance(item, ast.Attribute)
        and isinstance(item.ctx, (ast.Store, ast.Del))
        and (path := public_self_path(item)) is not None
    )
    rebound = {name for name, count in remaining.items() if count > 1}
    known = class_members(root, lines, forwarders)
    for node in constructor_assignments(initializer):
        for target in node.targets:
            path = public_self_path(target)
            if path is None:
                continue
            remaining[path[0]] -= 1
            if len(path) != 1:
                continue
            name = path[0]
            blocked = (
                rebound
                | {name}
                | {pending for pending, count in remaining.items() if count > 0}
            )
            definition = method_alias(node.value, known, blocked)
            additions = {
                name: {
                    **(definition or {"kind": "attribute", "signature": None}),
                    "_location": source_span(node),
                }
            }
            if not dynamic_alias_value(node.value):
                additions.update(
                    namespace_members(node.value, name, classes, lines, forwarders)
                )
            # Rebinding a root invalidates previous namespace members. Aliases
            # to any rebound or not-yet-initialized root remain unresolved.
            for previous in tuple(known):
                if previous == name or previous.startswith(f"{name}."):
                    known.pop(previous)
                    members.pop(previous, None)
            known.update(additions)
            members.update(additions)
    return members


def constructor_assignments(initializer: ast.FunctionDef) -> list[ast.Assign]:
    """Require review of unsupported constructor initialization and mutations."""
    assignments = []
    for node in initializer.body:
        if isinstance(node, ast.Assign):
            assignments.append(node)
        elif any(
            isinstance(child, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.Delete))
            for child in ast.walk(node)
        ):
            raise ValueError(
                "Conditional, annotated or mutating "
                "RHAPI initialization requires review"
            )
    return assignments


def extract_api(source: str) -> tuple[str, dict[str, dict]]:
    """Retain the semantic extraction interface without internal source locations."""
    version, members = _extract_api(source)
    return version, {
        path: {key: value for key, value in definition.items() if key != "_location"}
        for path, definition in members.items()
    }


def _extract_api(source: str) -> tuple[str, dict[str, dict]]:
    """Extract public members from an official RHAPI source snapshot."""
    tree = ast.parse(source)
    version = literal_api_version(tree)
    classes = {node.name: node for node in tree.body if isinstance(node, ast.ClassDef)}
    root = classes.get("RHAPI")
    if root is None:
        raise ValueError("RHAPI class missing")
    lines = source.splitlines()
    forwarders = verified_forwarders(tree)
    members = class_members(root, lines, forwarders)
    members.update(constructor_members(root, classes, lines, forwarders))
    if not any(name.startswith("db.") for name in members):
        raise ValueError("RHAPI database namespace missing; extraction needs review")
    return version, dict(sorted(members.items()))


def literal_api_version(tree: ast.Module) -> str:
    """Reject computed or reassigned version constants rather than guessing."""
    names = ("API_VERSION_MAJOR", "API_VERSION_MINOR")
    constants = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if not isinstance(target, ast.Name) or target.id not in names:
                continue
            if (
                target.id in constants
                or not isinstance(node.value, ast.Constant)
                or type(node.value.value) is not int
                or node.value.value < 0
            ):
                raise ValueError("Computed or reassigned RHAPI version requires review")
            constants[target.id] = node.value.value
    if constants.keys() != set(names):
        raise ValueError("Missing RHAPI version constants")
    return ".".join(str(constants[name]) for name in names)


def build_catalog(
    snapshots: list[tuple[dict, str]], *, removals: list[dict] | None = None
) -> dict:
    """Group identical definitions while preserving each release's availability."""
    snapshots_data = []
    members: dict[str, list[dict]] = {}
    for provenance, source in snapshots:
        try:
            version, definitions = _extract_api(source)
        except (ValueError, TypeError, SyntaxError) as err:
            msg = (
                f"Cannot extract {provenance.get('ref', provenance.get('tag'))}: {err}"
            )
            raise ValueError(msg) from err
        ref = provenance.get("ref", provenance.get("tag"))
        channel = provenance.get("channel", "stable")
        identity = provenance.get("id", ref)
        snapshot = {key: value for key, value in provenance.items() if key != "tag"}
        snapshot.update(
            id=identity,
            ref=ref,
            channel=channel,
            api_version=version,
            line_count=len(source.splitlines()),
        )
        snapshots_data.append(snapshot)
        for path, extracted in definitions.items():
            definition = {
                key: value for key, value in extracted.items() if key != "_location"
            }
            span = extracted.get("_location")
            if span is None or not (
                1 <= span["line"] <= span["end_line"] <= snapshot["line_count"]
            ):
                msg = f"Incomplete RHAPI source span for {path} in {ref}"
                raise ValueError(msg)
            variants = members.setdefault(path, [])
            variant = next(
                (item for item in variants if item["definition"] == definition), None
            )
            if variant is None:
                variant = {"definition": definition, "snapshots": [], "sources": {}}
                variants.append(variant)
            variant["snapshots"].append(snapshot["id"])
            variant["sources"][snapshot["id"]] = span
    return {
        "schema_version": SCHEMA_VERSION,
        "repository": REPOSITORY,
        "source_path": SOURCE_PATH,
        "snapshots": snapshots_data,
        "removals": removals if removals is not None else [],
        "members": dict(sorted(members.items())),
    }


def render_catalog(catalog: dict) -> str:
    """Keep generated member variants on single lines for reviewable diffs."""
    header = {key: value for key, value in catalog.items() if key != "members"}
    lines = json.dumps(header, indent=2, sort_keys=True).splitlines()[:-1]
    lines[-1] += ","
    lines.append('  "members": {')
    entries = [
        f"    {json.dumps(path)}: {json.dumps(variants, sort_keys=True)}"
        for path, variants in catalog["members"].items()
    ]
    lines.append(",\n".join(entries))
    lines.extend(["  }", "}"])
    return "\n".join(lines) + "\n"


@lru_cache(maxsize=1)
def load_catalog() -> dict:
    """Load a bundled catalog; never fetch upstream during plugin validation."""
    catalog = json.loads(
        files("rhfest.compatibility")
        .joinpath("data/catalog.json")
        .read_text(encoding="utf-8")
    )
    validate_catalog(catalog)
    return catalog


def validate_catalog(catalog: dict) -> None:
    """Reject incompatible schemas and broken provenance before comparing APIs."""
    if (
        catalog.get("schema_version") != SCHEMA_VERSION
        or catalog.get("repository") != REPOSITORY
        or catalog.get("source_path") != SOURCE_PATH
    ):
        raise ValueError("Unsupported RHAPI catalog schema or source")
    snapshots = catalog.get("snapshots")
    members = catalog.get("members")
    if (
        not isinstance(snapshots, list)
        or not snapshots
        or not isinstance(members, dict)
        or not members
    ):
        raise ValueError("RHAPI catalog needs snapshot and member coverage")
    identities = set()
    for snapshot in snapshots:
        validate_snapshot(snapshot)
        if snapshot["id"] in identities:
            raise ValueError("Duplicate RHAPI snapshot identity")
        identities.add(snapshot["id"])
    for variants in members.values():
        seen = set()
        if not isinstance(variants, list) or not variants:
            raise ValueError("RHAPI member variants must be a nonempty list")
        for variant in variants:
            references = variant.get("snapshots", [])
            definition = variant.get("definition", {})
            if (
                definition.get("kind") not in {"method", "property", "attribute"}
                or not references
                or not set(references) <= identities
                or seen.intersection(references)
            ):
                raise ValueError("Invalid RHAPI member availability")
            marker = definition.get("deprecation")
            if marker is not None and (
                not isinstance(marker, dict)
                or not isinstance(marker.get("message"), str)
                or not marker["message"].startswith("Deprecated.")
                or type(marker.get("line")) is not int
                or marker["line"] < 1
            ):
                raise ValueError("Invalid RHAPI deprecation evidence")
            seen.update(references)
    validate_aliases(catalog)
    validate_member_sources(catalog)
    validate_removals(catalog)


def validate_snapshot(snapshot: dict) -> None:
    """Validate channels separately from immutable source identity."""
    commit = snapshot.get("commit", "")
    channel = snapshot.get("channel")
    ref = snapshot.get("ref")
    if (
        channel not in CHANNEL_PRIORITY
        or not isinstance(ref, str)
        or not ref
        or re.fullmatch(r"[0-9a-f]{40}", commit) is None
        or re.fullmatch(r"[0-9a-f]{64}", snapshot.get("sha256", "")) is None
        or parse_api_version(snapshot.get("api_version")) is None
        or snapshot.get("source")
        != f"https://github.com/{REPOSITORY}/blob/{commit}/{SOURCE_PATH}"
    ):
        raise ValueError("Invalid RHAPI snapshot provenance")
    if "line_count" in snapshot and (
        type(snapshot["line_count"]) is not int or snapshot["line_count"] < 1
    ):
        raise ValueError("Invalid RHAPI source line count")
    if channel == "development":
        if snapshot.get("id") != f"development:{commit}":
            raise ValueError("Development snapshots must use immutable identities")
    elif (
        snapshot.get("id") != ref
        or re.fullmatch(r"v?[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?", ref) is None
        or (channel == "stable" and "-" in ref)
    ):
        raise ValueError("Invalid published RHAPI snapshot reference")


def api_snapshots(declared: tuple[int, int], catalog: dict) -> tuple[dict, ...]:
    """Select every stable snapshot, falling back to prerelease then development."""
    if declared[0] not in SUPPORTED_API_MAJORS:
        return ()
    snapshots = [
        item
        for item in catalog["snapshots"]
        if parse_api_version(item["api_version"]) == declared
    ]
    if not snapshots:
        return ()
    priority = min(CHANNEL_PRIORITY[item["channel"]] for item in snapshots)
    return tuple(
        sorted(
            (
                item
                for item in snapshots
                if CHANNEL_PRIORITY[item["channel"]] == priority
            ),
            key=lambda item: item["id"],
        )
    )


def stable_snapshots(declared: tuple[int, int], catalog: dict) -> tuple[dict, ...]:
    """List covered stable releases at/above the minimum in a reviewed API major."""
    if declared[0] not in SUPPORTED_API_MAJORS:
        return ()
    return tuple(
        sorted(
            (
                snapshot
                for snapshot in catalog["snapshots"]
                if snapshot["channel"] == "stable"
                and parse_api_version(snapshot["api_version"])[0] == declared[0]
                and parse_api_version(snapshot["api_version"]) >= declared
            ),
            key=lambda snapshot: tuple(
                int(part) for part in snapshot["ref"].removeprefix("v").split(".")
            ),
        )
    )


def required_api(
    path: tuple[str, ...], declared: tuple[int, int], catalog: dict
) -> dict | None:
    """Return evidence of newer introduction only within covered, reviewed APIs."""
    selected = api_snapshots(declared, catalog)
    if not selected:
        return None
    snapshots = {snapshot["id"]: snapshot for snapshot in catalog["snapshots"]}
    variants = catalog["members"].get(".".join(path), [])
    available = [
        snapshots[identity]
        for variant in variants
        for identity in variant["snapshots"]
        if parse_api_version(snapshots[identity]["api_version"])[0] == declared[0]
    ]
    if not available or {item["id"] for item in selected}.intersection(
        item["id"] for item in available
    ):
        # Mixed presence within one API is release-specific, not a higher minimum.
        return None
    # Published contracts take precedence over historical development constants:
    # upstream may add a method before incrementing its API version for release.
    published = [
        snapshot for snapshot in available if snapshot["channel"] != "development"
    ]
    declared_published = any(
        parse_api_version(snapshot["api_version"]) == declared
        and snapshot["channel"] != "development"
        for snapshot in snapshots.values()
    )
    pool = (published or available) if declared_published else available
    earliest = min(
        pool,
        key=lambda snapshot: (
            parse_api_version(snapshot["api_version"]),
            CHANNEL_PRIORITY[snapshot["channel"]],
        ),
    )
    if declared_published and not published:
        return member_evidence(path, earliest, catalog)
    return (
        member_evidence(path, earliest, catalog)
        if parse_api_version(earliest["api_version"]) > declared
        else None
    )


def validate_removals(catalog: dict) -> None:
    """Require reviewed removal notices and explicit target snapshots."""
    notices = catalog.get("removals")
    if not isinstance(notices, list):
        raise TypeError("RHAPI removal evidence must be a list")
    identities = {item["id"] for item in catalog["snapshots"]}
    seen = set()
    for notice in notices:
        if not isinstance(notice, dict):
            raise TypeError("RHAPI removal notice must be an object")
        member = notice.get("member")
        refs = notice.get("snapshots")
        commit = notice.get("commit", "")
        path = notice.get("path", "")
        line = notice.get("line")
        quote = notice.get("quote")
        replacement = notice.get("replacement")
        if (
            not isinstance(member, str)
            or not member
            or not isinstance(refs, list)
            or not refs
            or not set(refs) <= identities
            or not isinstance(commit, str)
            or re.fullmatch(r"[0-9a-f]{40}", commit) is None
            or not isinstance(path, str)
            or not path
            or path.startswith("/")
            or ".." in path.split("/")
            or "#" in path
            or "?" in path
            or type(line) is not int
            or line < 1
            or not isinstance(quote, str)
            or not quote.strip()
            or not notice_names_member(quote, member)
            or re.search(r"\bremoved\b", quote, re.IGNORECASE) is None
            or not isinstance(notice.get("sha256"), str)
            or re.fullmatch(r"[0-9a-f]{64}", notice["sha256"]) is None
            or notice.get("source")
            != f"https://github.com/{REPOSITORY}/blob/{commit}/{path}#L{line}"
            or (
                replacement is not None
                and (
                    not isinstance(replacement, str)
                    or not replacement
                    or not notice_names_member(quote, replacement)
                )
            )
        ):
            raise ValueError("Invalid RHAPI removal evidence")
        for identity in refs:
            if (member, identity) in seen:
                raise ValueError("Duplicate RHAPI removal evidence")
            seen.add((member, identity))
        present = {
            identity
            for variant in catalog["members"].get(member, [])
            for identity in variant["snapshots"]
        }
        if present.intersection(refs):
            raise ValueError("RHAPI removal notice contradicts member availability")


def notice_names_member(quote: str, member: str) -> bool:
    """Require an exact public path, not a substring of a different member."""
    return (
        all(part.isidentifier() and is_public(part) for part in member.split("."))
        and re.search(rf"(?<![\w.])(?:rhapi\.)?{re.escape(member)}(?!\w|\.\w)", quote)
        is not None
    )

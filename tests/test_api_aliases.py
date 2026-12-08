"""Preserve public alias paths and snapshot-specific bound-method evidence."""

import ast
import json
from collections.abc import Callable
from copy import deepcopy
from pathlib import Path
from textwrap import indent
from typing import Any

import pytest

from rhfest.compatibility.calls import bound_signature, incompatible_call
from rhfest.compatibility.catalog import (
    api_snapshots,
    build_catalog,
    extract_api,
    load_catalog,
    render_catalog,
    required_api,
    validate_catalog,
)
from rhfest.compatibility.lifecycle import lifecycle_evidence
from rhfest.compatibility.resolver import member_coverage
from rhfest.engine import ValidationEngine
from rhfest.models import ValidationContext
from tests.test_api_compatibility import snapshot

TRANSLATE = (
    Path(__file__).parent / "fixtures/rhapi_translation_method.txt"
).read_text()
INITIALIZE = "self.db = DatabaseAPI()\nself.language = LanguageAPI()\n"


def upstream(
    aliases: str = "self.__ = self.language.__\n",
    methods: str = TRANSLATE,
    *,
    root_methods: str = "",
    minor: int = 2,
) -> str:
    """Use deterministic source that would fail immediately if executed."""
    return (
        "raise RuntimeError('upstream must never execute')\n"
        f"API_VERSION_MAJOR = 1\nAPI_VERSION_MINOR = {minor}\n"
        "class RHAPI:\n"
        "    def __init__(self):\n"
        + indent(INITIALIZE + aliases, "        ")
        + indent(root_methods, "    ")
        + "class DatabaseAPI:\n    def pilots(self): pass\n"
        + "class LanguageAPI:\n"
        + indent(methods, "    ")
    )


def check_call(expression: str, catalog: dict) -> Any:
    """Bind a root translation-alias call without evaluating arguments."""
    call = ast.parse(expression).body[0].value
    return incompatible_call(call, ("__",), (1, 2), catalog)


def test_bound_alias_and_chain_keep_canonical_target() -> None:
    """Alias chains flatten to an existing method without binding its receiver twice."""
    source = upstream("self.translate = self.language.__\nself.__ = self.translate\n")
    catalog = build_catalog([snapshot("v4.2.0", source)])
    validate_catalog(catalog)
    alias = catalog["members"]["__"][0]["definition"]
    canonical = catalog["members"]["language.__"][0]["definition"]
    assert alias == {**canonical, "alias_of": "language.__"}
    assert catalog["members"]["translate"][0]["definition"] == alias
    assert str(bound_signature(alias)) == "(text, domain=Ellipsis)"
    assert check_call("rhapi.__('hello')", catalog) is None
    assert check_call("rhapi.__(text='hello', domain='plugin')", catalog) is None
    assert check_call("rhapi.__()", catalog) is not None
    assert check_call("rhapi.__('hello', unknown=True)", catalog) is not None
    assert json.loads(render_catalog(catalog)) == catalog
    # Schema-3 readers can consume the expanded method without using alias_of.
    legacy = deepcopy(catalog)
    for name in ("__", "translate"):
        legacy["members"][name][0]["definition"].pop("alias_of")
    validate_catalog(legacy)
    assert check_call("rhapi.__()", legacy) is not None


@pytest.mark.parametrize("decorator", ["", "@staticmethod\n", "@classmethod\n"])
def test_root_method_alias_preserves_descriptor_binding(decorator: str) -> None:
    """An instance assignment captures an already bound root method."""
    receiver = "" if decorator.startswith("@staticmethod") else "self, "
    source = upstream(
        "self.__ = self.translate\n",
        root_methods=decorator + f"def translate({receiver}text, /, *, domain): pass\n",
    )
    catalog = build_catalog([snapshot("v4.2.0", source)])
    validate_catalog(catalog)
    definition = catalog["members"]["__"][0]["definition"]
    assert definition["alias_of"] == "translate"
    assert check_call("rhapi.__('text', domain='plugin')", catalog) is None
    assert check_call("rhapi.__('text')", catalog) is not None
    assert check_call("rhapi.__(text='text', domain='plugin')", catalog) is not None


@pytest.mark.parametrize(
    "aliases",
    [
        "self.__ = self.language.missing\n",
        "self.__ = self.language._private\n",
        "self.__ = external.translate\n",
        "self.__ = getattr(self.language, '__')\n",
        "self.__ = self.language.__('text')\n",
        "self.__ = lambda text: text\n",
        "self.__ = self.language\n",
        "self.__ = self.other\nself.other = self.__\n",
        "self.__ = self.__\n",
        "self.__ = self.later\nself.later = self.language.__\n",
        "self.__ = self.language.__\nself.__ = external.translate\n",
        "self.__ = self.language.__\nself.language = LanguageAPI()\n",
        "self.language = LanguageAPI()\nself.__ = self.language.__\n",
        "self.__ = self.language.__\nself.language.__ = external.translate\n",
    ],
)
def test_unresolved_aliases_do_not_gain_signatures(aliases: str) -> None:
    """Missing, cyclic, forward, dynamic and rebound targets remain unknown."""
    catalog = build_catalog([snapshot("v4.2.0", upstream(aliases))])
    validate_catalog(catalog)
    definition = catalog["members"]["__"][0]["definition"]
    assert definition == {"kind": "attribute", "signature": None}
    assert check_call("rhapi.__('text', wrong=True)", catalog) is None
    assert lifecycle_evidence(("__",), (1, 2), catalog) is None


@pytest.mark.parametrize(
    "methods",
    [
        "@property\ndef __(self): return arbitrary\n",
        "@arbitrary\ndef __(self, text): pass\n",
    ],
)
def test_unknown_target_call_shapes_do_not_become_known(methods: str) -> None:
    """A property result or arbitrary wrapper does not certify a call contract."""
    catalog = build_catalog([snapshot("v4.2.0", upstream(methods=methods))])
    validate_catalog(catalog)
    assert catalog["members"]["__"][0]["definition"]["signature"] is None
    assert check_call("rhapi.__('text', wrong=True)", catalog) is None


def test_changed_targets_and_signatures_stay_snapshot_specific() -> None:
    """Changing the canonical target does not merge unrelated release contracts."""
    methods = (
        "def first(self, text, *, first): pass\n"
        "def second(self, text, *, second): pass\n"
    )
    catalog = build_catalog(
        [
            snapshot("v4.2.0", upstream("self.__ = self.language.first\n", methods)),
            snapshot("v4.2.1", upstream("self.__ = self.language.second\n", methods)),
        ]
    )
    validate_catalog(catalog)
    coverage = member_coverage(("__",), api_snapshots((1, 2), catalog), catalog)
    assert [item.definition["alias_of"] for item in coverage] == [
        "language.first",
        "language.second",
    ]
    assert check_call("rhapi.__('text', first=True)", catalog) is None
    assert check_call("rhapi.__('text', second=True)", catalog) is None
    assert check_call("rhapi.__('text', wrong=True)", catalog) is not None
    assert required_api(("__",), (1, 2), catalog) is None


def test_missing_target_in_one_snapshot_prevents_signature_claim() -> None:
    """Retain the assigned public path without borrowing another release's target."""
    catalog = build_catalog(
        [
            snapshot("v4.2.0", upstream()),
            snapshot("v4.2.1", upstream(methods="def other(self): pass\n")),
        ]
    )
    validate_catalog(catalog)
    variants = catalog["members"]["__"]
    assert variants[0]["definition"]["signature"] is not None
    assert variants[1]["definition"]["signature"] is None
    assert variants[1]["snapshots"] == ["v4.2.1"]
    assert check_call("rhapi.__('text', wrong=True)", catalog) is None


def test_alias_availability_is_independent_of_canonical_availability() -> None:
    """The public alias has its own minimum even when its target existed earlier."""
    catalog = build_catalog(
        [
            snapshot("v4.2.0", upstream(aliases="")),
            snapshot("v4.3.0", upstream(minor=3)),
        ]
    )
    validate_catalog(catalog)
    assert required_api(("__",), (1, 2), catalog)["api_version"] == "1.3"
    assert required_api(("language", "__"), (1, 2), catalog) is None
    assert catalog["members"]["__"][0]["snapshots"] == ["v4.3.0"]


@pytest.mark.parametrize(
    "canonical", [None, "", "__", "missing", "language._private", "language..__"]
)
def test_alias_metadata_requires_a_valid_canonical_target(canonical: Any) -> None:
    """Optional metadata cannot redirect a public path to an unsupported target."""
    catalog = build_catalog([snapshot("v4.2.0", upstream())])
    catalog["members"]["__"][0]["definition"]["alias_of"] = canonical
    with pytest.raises(ValueError, match="RHAPI alias"):
        validate_catalog(catalog)


@pytest.mark.parametrize("mutation", ["signature", "cycle", "snapshot"])
def test_alias_metadata_requires_matching_snapshot_evidence(mutation: str) -> None:
    """Reject cycles and cross-release signature or availability extrapolation."""
    catalog = build_catalog(
        [snapshot("v4.2.0", upstream()), snapshot("v4.2.1", upstream())]
    )
    if mutation == "signature":
        catalog["members"]["__"][0]["definition"]["signature"] = None
    elif mutation == "cycle":
        catalog["members"]["language.__"][0]["definition"]["alias_of"] = "__"
    else:
        catalog["members"]["language.__"][0]["snapshots"] = ["v4.2.0"]
    with pytest.raises(ValueError, match="RHAPI alias"):
        validate_catalog(catalog)


def test_alias_deprecation_retains_direct_method_evidence() -> None:
    """A bound alias calls the same deprecated function, with the original marker."""
    methods = (
        "def __(self, text):\n"
        "    # Deprecated. Use the new translation API.\n    pass\n"
    )
    catalog = build_catalog([snapshot("v4.2.0", upstream(methods=methods))])
    validate_catalog(catalog)
    alias = lifecycle_evidence(("__",), (1, 2), catalog)
    target = lifecycle_evidence(("language", "__"), (1, 2), catalog)
    assert alias == target
    assert alias.status == "deprecated"
    assert "#L" in alias.source


@pytest.mark.parametrize(
    "body",
    [
        "rhapi.__('hello', wrong=True)",
        "translate = rhapi.__\n    translate('hello', wrong=True)",
    ],
)
def test_bundled_root_alias_calls_are_validated_offline(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    body: str,
) -> None:
    """Diagnostics retain the public alias path instead of rewriting to its target."""

    def no_network(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("Validation accessed the network")

    monkeypatch.setattr("requests.get", no_network)
    catalog = load_catalog()
    assert catalog["schema_version"] == 3
    assert catalog["members"]["__"][0]["definition"]["alias_of"] == "language.__"
    root = repository_factory(valid_manifest)
    path = root / "custom_plugins/example/__init__.py"
    path.write_text(f"def initialize(rhapi):\n    {body}\n")
    result = ValidationEngine().run(ValidationContext(root))
    assert result.exit_code == 0
    assert len(result.diagnostics) == 1
    diagnostic = result.diagnostics[0]
    assert diagnostic.code == "RH004"
    assert "rhapi.__" in diagnostic.message
    assert diagnostic.line in (2, 3)
    assert "v4.2.0" in diagnostic.help
    path.write_text("def initialize(rhapi):\n    rhapi.__('hello', domain='plugin')\n")
    assert not ValidationEngine().run(ValidationContext(root)).diagnostics


def test_changed_target_with_identical_signature_keeps_identity() -> None:
    """Equivalent call shapes do not erase a change in canonical target."""
    methods = "def first(self, text): pass\ndef second(self, text): pass\n"
    catalog = build_catalog(
        [
            snapshot("v4.2.0", upstream("self.__ = self.language.first\n", methods)),
            snapshot("v4.2.1", upstream("self.__ = self.language.second\n", methods)),
        ]
    )
    validate_catalog(catalog)
    assert len(catalog["members"]["__"]) == 2


def test_alias_absence_is_not_replaced_by_canonical_presence() -> None:
    """Availability refers to the alias itself even when its target exists."""
    catalog = build_catalog(
        [snapshot("v4.2.0", upstream(aliases="")), snapshot("v4.2.1", upstream())]
    )
    validate_catalog(catalog)
    coverage = member_coverage(("__",), api_snapshots((1, 2), catalog), catalog)
    assert [item.status for item in coverage] == ["absent", "present"]
    assert required_api(("__",), (1, 2), catalog) is None
    assert check_call("rhapi.__('text', wrong=True)", catalog) is None


@pytest.mark.parametrize("mutation", ["del self.__", "self.__ += arbitrary"])
def test_unsupported_alias_mutations_require_review(mutation: str) -> None:
    """Never retain a known alias after an unmodelled deletion or mutation."""
    with pytest.raises(ValueError, match="RHAPI initialization requires review"):
        extract_api(upstream("self.__ = self.language.__\n" + mutation + "\n"))

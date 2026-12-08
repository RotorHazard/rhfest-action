"""Verify reviewed forwarding decorators without executing upstream Python."""

import hashlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from rhfest.compatibility.catalog import build_catalog, load_catalog, validate_catalog
from rhfest.engine import ValidationEngine
from rhfest.models import ValidationContext
from tests.test_api_calls import mismatch
from tests.test_api_lifecycle import snapshot

WRAPPER = (Path(__file__).parent / "fixtures/rhapi_database_wrapper.txt").read_text()


def wrapped_catalog(methods: str, wrapper: str = WRAPPER) -> dict:
    """Use a real wrapper excerpt and AST-only source that cannot be imported."""
    provenance, source = snapshot("v4.2.0", 2, methods)
    source = wrapper + "\n" + source
    provenance["sha256"] = hashlib.sha256(source.encode()).hexdigest()
    catalog = build_catalog([(provenance, source)])
    validate_catalog(catalog)
    return catalog


@pytest.mark.parametrize("receiver", ["self", "cls"])
def test_forwarded_bound_arguments(receiver: str) -> None:
    """Strip instance/class receivers once and retain every parameter category."""
    decorators = "    @callWithDatabaseWrapper\n"
    if receiver == "cls":
        decorators = "    @classmethod\n" + decorators
    catalog = wrapped_catalog(
        decorators + f"    def update({receiver}, pilot, /, value=None, "
        "*, option, enabled=True): pass\n"
    )
    signature = catalog["members"]["db.update"][0]["definition"]["signature"]
    assert signature == {
        "positional_only": ["pilot"],
        "positional": ["value"],
        "keyword_only": ["option", "enabled"],
        "required": ["pilot", "option"],
        "vararg": None,
        "kwarg": None,
    }
    assert mismatch("rhapi.db.update(1, option=True)", catalog) is None
    assert mismatch("rhapi.db.update(1, value=2, option=True)", catalog) is None
    for expression in (
        "rhapi.db.update(1)",
        "rhapi.db.update(pilot=1, option=True)",
        "rhapi.db.update(1, True, False, option=True)",
        "rhapi.db.update(1, wrong=True, option=True)",
    ):
        assert mismatch(expression, catalog) is not None


@pytest.mark.parametrize(
    "change",
    [
        ("return func(self, *args, **kwargs)", "return func(self, *args)"),
        (
            "return func(self, *args, **kwargs)",
            "return func(self, 123, *args, **kwargs)",
        ),
        ("return func(self, *args, **kwargs)", "return func(self, **kwargs)"),
        ("return func(self, *args, **kwargs)", "return func(self, *args, **{})"),
        ("return wrapper", "return func"),
        ("get_db_session_handle()", "different_context()"),
        ("@functools.wraps(func)", "@arbitrary(func)"),
        ("import functools", "import arbitrary as functools"),
        ("import functools", ""),
    ],
)
def test_changed_wrapper_stays_unknown(change: tuple[str, str]) -> None:
    """A matching decorator name or wraps marker cannot certify forwarding."""
    catalog = wrapped_catalog(
        "    @callWithDatabaseWrapper\n    def update(self): pass\n",
        WRAPPER.replace(*change),
    )
    assert catalog["members"]["db.update"][0]["definition"]["signature"] is None
    assert mismatch("rhapi.db.update(wrong=True)", catalog) is None


@pytest.mark.parametrize(
    "shadow",
    [
        "callWithDatabaseWrapper = arbitrary",
        "del callWithDatabaseWrapper",
        "from elsewhere import callWithDatabaseWrapper",
        "from elsewhere import *",
        "def callWithDatabaseWrapper(func): return func",
        "class Other:\n    callWithDatabaseWrapper = arbitrary",
        "class Other:\n    def callWithDatabaseWrapper(self): pass",
        "functools = arbitrary",
        "classmethod = arbitrary",
        "functools.wraps = arbitrary",
        "callWithDatabaseWrapper.__code__ = arbitrary",
        "try:\n    pass\nexcept Exception as callWithDatabaseWrapper:\n    pass",
    ],
)
def test_shadowed_bindings_stay_unknown(shadow: str) -> None:
    """Rebinding in module or class scope invalidates the reviewed evidence."""
    catalog = wrapped_catalog(
        "    @callWithDatabaseWrapper\n    def update(self): pass\n",
        WRAPPER + "\n" + shadow + "\n",
    )
    assert mismatch("rhapi.db.update(wrong=True)", catalog) is None


@pytest.mark.parametrize(
    "decorators",
    [
        "@arbitrary",
        "@callWithDatabaseWrapper()",
        "@other.callWithDatabaseWrapper",
        "@callWithDatabaseWrapper\n    @arbitrary",
        "@staticmethod\n    @callWithDatabaseWrapper",
        "@callWithDatabaseWrapper\n    @staticmethod",
        "@callWithDatabaseWrapper\n    @classmethod",
        "@callWithDatabaseWrapper\n    @callWithDatabaseWrapper",
    ],
)
def test_unsupported_decorator_stacks_stay_unknown(decorators: str) -> None:
    """Descriptor ordering and the wrapper's receiver prevent unsafe unwrapping."""
    catalog = wrapped_catalog(f"    {decorators}\n    def update(pilot=None): pass\n")
    assert mismatch("rhapi.db.update(wrong=True)", catalog) is None
    assert catalog["members"]["db.update"][0]["definition"]["signature"] is None


@pytest.mark.parametrize("decorator", ["staticmethod", "classmethod"])
def test_plain_descriptors_keep_correct_binding(decorator: str) -> None:
    """Existing descriptor support remains independent of the database wrapper."""
    receiver = "cls, " if decorator == "classmethod" else ""
    catalog = wrapped_catalog(
        f"    @{decorator}\n    def update({receiver}pilot, /, *, option): pass\n"
    )
    assert mismatch("rhapi.db.update(1, option=True)", catalog) is None
    assert mismatch("rhapi.db.update(option=True)", catalog) is not None


def test_forwarded_variadic_arguments() -> None:
    """Preserve optional and variadic call shapes instead of using wrapper args."""
    catalog = wrapped_catalog(
        "    @callWithDatabaseWrapper\n"
        "    def update(self, pilot, /, *args, enabled=True, **kwargs): pass\n"
    )
    assert (
        mismatch("rhapi.db.update(1, 2, 3, enabled=False, custom=True)", catalog)
        is None
    )
    assert mismatch("rhapi.db.update()", catalog) is not None


def test_bundled_wrapper_signature_and_offline_diagnostic(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The regenerated real catalog produces a located RH004 warning offline."""

    def no_network(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("Validation accessed the network")

    monkeypatch.setattr("requests.get", no_network)
    catalog = load_catalog()
    signature = catalog["members"]["ui.broadcast_ui"][0]["definition"]["signature"]
    assert signature is not None
    root = repository_factory(valid_manifest)
    path = root / "custom_plugins/example/__init__.py"
    path.write_text("def initialize(rhapi):\n    rhapi.ui.broadcast_ui(wrong=True)\n")
    result = ValidationEngine().run(ValidationContext(root))
    assert result.exit_code == 0
    assert len(result.diagnostics) == 1
    diagnostic = result.diagnostics[0]
    assert diagnostic.code == "RH004"
    assert "wrong" in diagnostic.message
    assert diagnostic.line == 2
    assert "v4.2.0" in diagnostic.help
    path.write_text("def initialize(rhapi):\n    rhapi.ui.broadcast_ui('page')\n")
    assert not ValidationEngine().run(ValidationContext(root)).diagnostics


def test_wrapper_name_without_implementation_is_unknown() -> None:
    """An absent or imported wrapper cannot be certified from its name alone."""
    catalog = wrapped_catalog(
        "    @callWithDatabaseWrapper\n    def update(self): pass\n", wrapper=""
    )
    assert catalog["members"]["db.update"][0]["definition"]["signature"] is None
    assert mismatch("rhapi.db.update(wrong=True)", catalog) is None


def test_changed_wrapper_in_one_release_prevents_api_wide_signature_claim() -> None:
    """One verified snapshot cannot supply a signature for another release."""
    snapshots = []
    for tag, wrapper in (
        ("v4.2.0", WRAPPER),
        ("v4.2.1", WRAPPER.replace("return wrapper", "return func")),
    ):
        provenance, source = snapshot(
            tag, 2, "    @callWithDatabaseWrapper\n    def update(self): pass\n"
        )
        source = wrapper + "\n" + source
        provenance["sha256"] = hashlib.sha256(source.encode()).hexdigest()
        snapshots.append((provenance, source))
    catalog = build_catalog(snapshots)
    validate_catalog(catalog)
    variants = catalog["members"]["db.update"]
    assert len(variants) == 2
    assert variants[0]["definition"]["signature"] is not None
    assert variants[1]["definition"]["signature"] is None
    assert mismatch("rhapi.db.update(wrong=True)", catalog) is None

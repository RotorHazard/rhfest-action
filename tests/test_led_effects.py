"""Check RH006 registration proof, imported delays, and false-positive guards."""

from collections.abc import Callable
from pathlib import Path
from textwrap import indent
from typing import Any

import pytest

from rhfest.engine import ValidationEngine
from rhfest.models import Severity, ValidationContext
from rhfest.selection import RuleSelection

CONTRACT_IMPORTS = (
    "from led_event_manager import LEDEffect, effect_delay\nfrom e"
    "ventmanager import Evt\n"
)


def plugin_source(  # noqa: PLR0913 -- Explicit fixture variations keep test cases readable.
    body: str,
    *,
    imports: str = "import time\nimport gevent\n",
    registration: str = "args['register_fn'](LEDEffect('Example', blink, {}))",
    initialize: str = "rhapi.events.on(Evt.LED_INITIALIZE, register_handlers)",
    prefix: str = "",
    parameters: str = "args",
    contract: str = CONTRACT_IMPORTS,
) -> str:
    """Build a complete fixture without importing any external plugin dependency."""
    return (
        imports
        + contract
        + prefix
        + f"\ndef blink({parameters}):\n"
        + indent(body, "    ")
        + "\n\ndef register_handlers(args):\n"
        + indent(registration, "    ")
        + "\n\ndef initialize(rhapi):\n"
        + indent(initialize, "    ")
        + "\n"
    )


def run_source(root: Path, source: str) -> Any:
    """Analyze through the actual engine and existing source discovery."""
    (root / "custom_plugins/example/__init__.py").write_text(source, encoding="utf-8")
    selection = RuleSelection.from_selectors(
        (r.code for r in ValidationEngine().rules), select="RH006"
    )
    return ValidationEngine().run(ValidationContext(root), selection=selection)


@pytest.mark.parametrize(
    ("imports", "body", "origin"),
    [
        ("import time\n", "time.sleep(0.1)", "time.sleep"),
        ("import gevent\n", "gevent.sleep(0.1)", "gevent.sleep"),
        ("import time as clock\n", "clock.sleep(0.1)", "time.sleep"),
        ("import gevent as cooperative\n", "cooperative.sleep(0.1)", "gevent.sleep"),
        ("from time import sleep\n", "sleep(0.1)", "time.sleep"),
        ("from gevent import sleep as nap\n", "nap(0.1)", "gevent.sleep"),
        ("", "import time as clock\nclock.sleep(0.1)", "time.sleep"),
        ("import time\n", "nap = time.sleep\nnap(0.1)", "time.sleep"),
        ("import time\n", "for item in items:\n    time.sleep(0.1)", "time.sleep"),
        ("import time\n", "[time.sleep(0.1) for item in items]", "time.sleep"),
    ],
)
def test_reports_only_import_resolved_delays_in_registered_handlers(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    imports: str,
    body: str,
    origin: str,
) -> None:
    """Use canonical import provenance rather than a method's spelling."""
    root = repository_factory(valid_manifest)
    source = plugin_source(body, imports=imports)
    result = run_source(root, source)
    assert result.exit_code == 0
    assert len(result.diagnostics) == 1
    diagnostic = result.diagnostics[0]
    assert diagnostic.code == "RH006"
    assert diagnostic.severity is Severity.WARNING
    assert origin in diagnostic.message
    assert "'blink'" in diagnostic.message
    assert "effect_delay(milliseconds, args)" in diagnostic.help
    assert "time units" in diagnostic.help
    assert "no automatic rewrite" in diagnostic.help
    assert diagnostic.path == "custom_plugins/example/__init__.py"
    line = source.splitlines()[diagnostic.line - 1]
    highlighted = line[diagnostic.column - 1 : diagnostic.end_column - 1]
    assert highlighted in {"sleep", "nap"}
    selection = RuleSelection.from_selectors(
        (r.code for r in ValidationEngine().rules), ignore="RH006"
    )
    assert (
        not ValidationEngine()
        .run(ValidationContext(root), selection=selection)
        .diagnostics
    )


@pytest.mark.parametrize(
    "registration",
    [
        "register = args['register_fn']\nregister(LEDEffect('Example', blink, {}))",
        "handler = blink\nargs['register_fn'](LEDEffect('Example', handler, {}))",
        "effect = LEDEffect('Example', blink, {})\nargs['register_fn'](effect)",
        (
            "args['register_fn'](LEDEffect(label='Example', handler_fn=bl"
            "ink, valid_events={}))"
        ),
        (
            "effects = [LEDEffect('Example', blink, {})]\nfor effect in ef"
            "fects:\n    args['register_fn'](effect)"
        ),
    ],
)
def test_simple_registration_aliases_and_literal_collections(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    registration: str,
) -> None:
    """Connect actual registration, including the official effect-list pattern."""
    result = run_source(
        repository_factory(valid_manifest),
        plugin_source("time.sleep(1)", registration=registration),
    )
    assert len(result.diagnostics) == 1


def test_aliased_constructor_event_and_event_registration(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
) -> None:
    """Reuse RHAPI path provenance and resolve explicit LED/event import aliases."""
    source = plugin_source(
        "clock.sleep(1)",
        imports="import time as clock\n",
        contract=(
            "import led_event_manager as led\nfrom eventmanager import Evt as Event\n"
        ),
        registration="args['register_fn'](led.LEDEffect('Example', blink, {}))",
        initialize=(
            "events = rhapi.events\nsubscribe = events.on\nsubscribe(event="
            "Event.LED_INITIALIZE, handler_fn=register_handlers)"
        ),
    )
    assert len(run_source(repository_factory(valid_manifest), source).diagnostics) == 1


@pytest.mark.parametrize(
    "body",
    [
        "effect_delay(100, args)",
        "# time.sleep(1)\ntext = 'gevent.sleep(1)'",
        "unrelated.sleep(1)",
        "getattr(time, 'sleep')(1)",
        "time = unrelated\ntime.sleep(1)",
        "nap = time.sleep\nnap = unrelated\nnap(1)",
        "if condition:\n    nap = time.sleep\nelse:\n    nap = unrelated\nnap(1)",
        "[time.sleep(1) for time in objects]",
        "def unused():\n    time.sleep(1)\nreturn unused",
        "pending = (time.sleep(1) for item in items)",
        "callback = lambda: time.sleep(1)",
        "False and (nap := time.sleep)\nnap(1)",
        "nap = time.sleep if condition else unrelated\nnap(1)",
        "if True:\n    return\ntime.sleep(1)",
        "return\ntime.sleep(1)",
        "time.sleep = unrelated\ntime.sleep(1)",
        "global time\ntime.sleep(1)",
    ],
)
def test_valid_effects_shadowing_uncertain_calls_and_nested_scopes_do_not_warn(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    body: str,
) -> None:
    """Do not follow unresolved values, helper calls, generators, or closures."""
    result = run_source(repository_factory(valid_manifest), plugin_source(body))
    assert not result.diagnostics


@pytest.mark.parametrize(
    "registration",
    [
        "effect = LEDEffect('Example', blink, {})",  # Never registered.
        "other(LEDEffect('Example', blink, {}))",
        "args['register_fn'](factory(blink))",
        "args['register_fn'](LEDEffect('Example', wrapper(blink), {}))",
        "args['register_fn'](LEDEffect('Example', blink, {}, **options))",
        "LEDEffect = unrelated\nargs['register_fn'](LEDEffect('Example', blink, {}))",
        "args = unrelated\nargs['register_fn'](LEDEffect('Example', blink, {}))",
        (
            "args['register_fn'] = unrelated\nargs['register_fn'](LEDEffec"
            "t('Example', blink, {}))"
        ),
        (
            "effects = [LEDEffect('Example', blink, {})]\neffects.clear()\n"
            "for effect in effects:\n    args['register_fn'](effect)"
        ),
        (
            "def inner(args):\n    time.sleep(1)\nargs['register_fn'](LEDEf"
            "fect('Example', inner, {}))"
        ),
    ],
)
def test_uncertain_or_missing_handler_registration_is_not_proof(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    registration: str,
) -> None:
    """The presence of an LEDEffect constructor alone is insufficient."""
    assert not run_source(
        repository_factory(valid_manifest),
        plugin_source("time.sleep(1)", registration=registration),
    ).diagnostics


@pytest.mark.parametrize(
    "initialize",
    [
        "pass",
        "rhapi.events.on(Evt.ACTIONS_INITIALIZE, register_handlers)",
        "other.events.on(Evt.LED_INITIALIZE, register_handlers)",
        "rhapi = other\nrhapi.events.on(Evt.LED_INITIALIZE, register_handlers)",
        "rhapi.events.on(Evt.LED_INITIALIZE, wrapper(register_handlers))",
        "rhapi.events.on(Evt.LED_INITIALIZE, register_handlers, **options)",
        "Evt = unrelated\nrhapi.events.on(Evt.LED_INITIALIZE, register_handlers)",
    ],
)
def test_registration_callback_must_be_connected_to_the_led_event(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    initialize: str,
) -> None:
    """Similar call names or other event families do not establish LED context."""
    assert not run_source(
        repository_factory(valid_manifest),
        plugin_source("time.sleep(1)", initialize=initialize),
    ).diagnostics


@pytest.mark.parametrize(
    "prefix",
    [
        "time = unrelated\n",
        "from other import sleep\n",
    ],
)
def test_rebound_module_imports_and_unrelated_sleep_functions_do_not_warn(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    prefix: str,
) -> None:
    """An import spelling alone must not survive incompatible module bindings."""
    body = "time.sleep(1)" if prefix.startswith("time") else "sleep(1)"
    assert not run_source(
        repository_factory(valid_manifest), plugin_source(body, prefix=prefix)
    ).diagnostics


def test_parameters_shadow_imports_even_before_later_assignments(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
) -> None:
    """Python local scope rules prevent reading a shadowed module as time."""
    root = repository_factory(valid_manifest)
    assert not run_source(
        root, plugin_source("time.sleep(1)", parameters="args, time")
    ).diagnostics
    assert not run_source(
        root, plugin_source("time.sleep(1)\ntime = unrelated")
    ).diagnostics


def test_multiple_handlers_module_lists_nested_files_and_diagnostic_order(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
) -> None:
    """Discover nested sources once, deduplicate registrations, and sort locations."""
    root = repository_factory(valid_manifest)
    nested = root / "custom_plugins/example/nested"
    nested.mkdir()
    source = """import time
import gevent
from eventmanager import Evt
from led_event_manager import LEDEffect

def first(args):
    time.sleep(1)

def second(args):
    gevent.sleep(1)

effects = [
    LEDEffect('second', second, {}),
    LEDEffect('first', first, {}),
    LEDEffect('first-again', first, {}),
]

def register(args):
    for effect in effects:
        args['register_fn'](effect)

def setup(rhapi):
    rhapi.events.on(Evt.LED_INITIALIZE, register)
"""
    (nested / "effects.py").write_text(source)
    selection = RuleSelection.from_selectors(
        (r.code for r in ValidationEngine().rules), select="RH006"
    )
    result = ValidationEngine().run(ValidationContext(root), selection=selection)
    assert len(result.diagnostics) == 2
    assert [d.line for d in result.diagnostics] == [7, 10]
    assert all(
        d.path == "custom_plugins/example/nested/effects.py" for d in result.diagnostics
    )
    assert "first" in result.diagnostics[0].message
    assert "second" in result.diagnostics[1].message


def test_sleep_outside_registered_handler_and_inside_unregistered_helper_is_ignored(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
) -> None:
    """Do not report legitimate background waits or infer transitive helper calls."""
    source = plugin_source(
        "effect_delay(10, args)", prefix="def helper():\n    time.sleep(1)\n"
    )
    assert not run_source(repository_factory(valid_manifest), source).diagnostics


@pytest.mark.parametrize(
    "registration",
    [
        "args['register_fn'](LEDEffect(handler_fn=blink))",
        "args['register_fn'](LEDEffect('Example', blink))",
    ],
)
def test_incomplete_constructor_calls_do_not_establish_registration(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    registration: str,
) -> None:
    """Missing required contract arguments prevent a confident registration link."""
    assert not run_source(
        repository_factory(valid_manifest),
        plugin_source("time.sleep(1)", registration=registration),
    ).diagnostics


@pytest.mark.parametrize(
    "initialize",
    [
        (
            "rhapi.events.on = unrelated\nrhapi.events.on(Evt.LED_INITIALI"
            "ZE, register_handlers)"
        ),
        (
            "events = rhapi.events\nevents.on = unrelated\nevents.on(Evt.LE"
            "D_INITIALIZE, register_handlers)"
        ),
    ],
)
def test_mutated_event_registrars_do_not_establish_led_context(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    initialize: str,
) -> None:
    """An overwritten API event method is no longer a proven registrar."""
    assert not run_source(
        repository_factory(valid_manifest),
        plugin_source("time.sleep(1)", initialize=initialize),
    ).diagnostics


def test_module_object_mutation_in_other_functions_loses_sleep_provenance(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
) -> None:
    """Avoid assuming globals are unchanged when visible helpers monkeypatch them."""
    prefix = "def setup_patch():\n    time.sleep = unrelated\n"
    assert not run_source(
        repository_factory(valid_manifest),
        plugin_source("time.sleep(1)", prefix=prefix),
    ).diagnostics


def test_equal_branch_aliases_keep_delay_provenance(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
) -> None:
    """Every branch establishing the same import is sufficient evidence."""
    body = "if condition:\n    nap = time.sleep\nelse:\n    nap = time.sleep\nnap(1)"
    assert (
        len(
            run_source(
                repository_factory(valid_manifest), plugin_source(body)
            ).diagnostics
        )
        == 1
    )


def test_unicode_source_columns_for_imported_function_aliases(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
) -> None:
    """Convert AST byte offsets to one-based character ranges for aliases."""
    source = plugin_source(
        "label = 'é'; nap(1)", imports="from time import sleep as nap\n"
    )
    result = run_source(repository_factory(valid_manifest), source)
    diagnostic = result.diagnostics[0]
    line = source.splitlines()[diagnostic.line - 1]
    assert diagnostic.column == line.index("nap(1)") + 1
    assert diagnostic.end_column == diagnostic.column + 3


def test_decorated_handlers_and_cross_module_imports_are_not_guessed(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
) -> None:
    """Wrappers and imported function implementations need stronger linking proof."""
    root = repository_factory(valid_manifest)
    decorated = plugin_source("time.sleep(1)").replace(
        "def blink(args):", "@decorator\ndef blink(args):"
    )
    assert not run_source(root, decorated).diagnostics
    imported = plugin_source(
        "time.sleep(1)",
        registration="from .helpers import other\n"
        "args['register_fn'](LEDEffect('Example', other, {}))",
    )
    assert not run_source(root, imported).diagnostics


@pytest.mark.parametrize(
    "body",
    [
        "from . import time\ntime.sleep(1)",
        "try:\n    time.sleep(1)\nexcept Exception:\n    pass",
        "with manager as time:\n    time.sleep(1)",
    ],
)
def test_unsupported_binding_contexts_remain_conservative(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    body: str,
) -> None:
    """Do not preserve stale imports across unsupported control-flow contexts."""
    assert not run_source(
        repository_factory(valid_manifest), plugin_source(body)
    ).diagnostics


@pytest.mark.parametrize(
    "registration",
    [
        "for item in []:\n    args['register_fn'](LEDEffect('Example', blink, {}))",
        "while False:\n    args['register_fn'](LEDEffect('Example', blink, {}))",
    ],
)
def test_literal_zero_iteration_loops_do_not_establish_registration(
    repository_factory: Callable[[dict[str, Any], str], Path],
    valid_manifest: dict[str, Any],
    registration: str,
) -> None:
    """Known empty paths cannot register an effect handler."""
    assert not run_source(
        repository_factory(valid_manifest),
        plugin_source("time.sleep(1)", registration=registration),
    ).diagnostics

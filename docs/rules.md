# RHFest rules

Rule codes are stable identifiers. `STR` covers plugin structure, `MAN` covers
the manifest, and `RH` covers RotorHazard-specific Python analysis. See the
[README](../README.md#choose-checks) for selection and exit statuses.

## Structure rules

| Code | Requirement |
| --- | --- |
| `STR001` | A `custom_plugins` entry at the repository root |
| `STR002` | Exactly one entry below `custom_plugins` |
| `STR003` | A `manifest.json` inside that entry |
| `STR004` | A plugin directory with a regular `__init__.py`; neither may resolve outside the repository |

## Manifest rules

| Code | Requirement |
| --- | --- |
| `MAN000` | Readable UTF-8 and valid JSON within the repository |
| `MAN001` | Required fields and valid schema formats; extra fields are rejected |
| `MAN002` | Manifest `domain` matches its parent folder name |

Domains allow lowercase letters, numbers and single internal underscores.
Hyphens, leading/trailing underscores and consecutive underscores are invalid.
`zip_release` is not an accepted field. Manifest parsing failures prevent later
manifest checks; one parsed document can produce multiple schema errors.

## RotorHazard source rules

### RH000 — Python source parsing

Read and parse `.py` files under the plugin directory. Unreadable UTF-8,
syntax errors and plugin directory symlinks escaping the repository are errors.
A failed file does not prevent analysis of other files.

### RH001 — Private RHAPI access

Reject `_racecontext` access through RHAPI or simple local aliases:

```python
def initialize(rhapi):
    database = rhapi.db
    context = database._racecontext  # RH001
```

Use the public RHAPI for the intended operation. The rule recognizes parameters
named `rhapi` and attribute chains; reassignment, shadowing and ambiguous branch
bindings invalidate aliases. It does not flag unrelated objects or other
underscore-prefixed attributes, or suggest an automatic replacement.

### RH002 — Initialize entry point

Require exactly one synchronous, undecorated top-level `def initialize(rhapi)`
in `__init__.py`. Positional-only parameters and type annotations are accepted.
Defaults, extra/keyword-only/variadic parameters, async functions, imported or
assigned entry points, and multiple definitions are rejected.

### RH003 — Minimum API requirement

Warn when a public member requires a newer RHAPI than the manifest's
`required_rhapi_version`. When releases sharing that API differ in availability,
name the snapshots where the member is present and absent rather than inventing
a higher API minimum. Absence alone does not establish removal.

For the exact declared API, all covered stable snapshots are considered;
prereleases and then development observations are used only when no
higher-priority channel covers it. Development evidence is identified as such.
Unknown members, uncovered API versions, unreviewed API majors and missing or
invalid minimum declarations produce no speculative minimum finding.

### RH004 — API call signature compatibility

Warn about proven argument-binding failures in resolved RHAPI calls. Two checks
remain independent:

- **Minimum:** every selected signature at the exact declared API must be known
  and reject the call. A compatible or unknown signature, missing member or
  uncovered API suppresses this minimum finding.
- **Stable releases:** check each covered official stable snapshot at or above
  the declared minimum in the same reviewed API major. Name affected releases,
  including differences between releases sharing one API version. An uncovered
  minimum can still allow advice about a specifically observed newer release.

A newer compatible release does not cancel a minimum finding. Equivalent
failures for the same call and reason are grouped. Checks follow Python argument
binding, including required arguments, defaults, keyword restrictions and
variadic parameters; argument values and types are not evaluated. Unknown
signatures, missing members, properties and unresolved `*args`/`**kwargs` supply
no proof. Prerelease/development snapshots do not generate newer-release advice.

### RH005 — API lifecycle evidence

Give modernization advice from the latest bundled stable RotorHazard release
in the minimum's reviewed API major, provided that release meets the declared
minimum. A deprecated member is still present. Removal requires both confirmed
absence and a reviewed official notice for that exact snapshot. Suggest a
replacement only when the official evidence names one.

Unknown evidence does not trigger a finding. Older notices are not extended to
newer snapshots; if the latest release is below the minimum, no older release
is substituted. Prereleases and development snapshots do not supply lifecycle
advice. See [lifecycle evidence](rhapi-catalog.md#lifecycle-evidence) for the
accepted source markers and reviewed notices.

### Compatibility analysis limits

RH003–RH005 recognize parameters named `rhapi`, direct public member paths and
simple local root, namespace and method aliases. Reassignment and ambiguous
bindings invalidate precise paths. Dynamic lookups, arbitrary call results,
object fields, containers, closures and interprocedural flows are outside scope.

Recognized feature/version guards and `AttributeError` fallback regions are
conservatively excluded; `TypeError` fallbacks also exclude RH004 calls. Both
branches of recognized compatibility conditions may be excluded; arbitrary
predicates are not evaluated. These choices favor missed findings over warnings
about legitimate optional features.

Evidence is limited to the bundled catalog: no gaps or cross-major compatibility
are inferred. RH003/RH004 link member evidence to pinned definition lines;
aliases retain separate assignment and canonical-definition links. Absence uses
a whole-file reference. RH005 links the explicit lifecycle notice. Reported
source locations still point to the plugin's own code.

These warnings do not select an installed runtime, rewrite the manifest minimum
or require dropping legacy support. Passing checks does not prove runtime
compatibility. See [catalog coverage](rhapi-catalog.md#data-and-coverage).

### RH006 — Delay calls in registered LED effect handlers

Warn about `time.sleep` and `gevent.sleep` directly inside statically registered
LED effect handlers. Use `effect_delay(milliseconds, args)` to allow clean effect
termination. Sleep uses seconds, so the change requires reviewing units and the
handler's argument dictionary; RHFest does not rewrite it.

The rule follows a same-module registration chain:
`rhapi.events.on(Evt.LED_INITIALIZE, callback)` → `args["register_fn"]` →
`LEDEffect` → handler. For example:

```python
import time
from eventmanager import Evt
from led_event_manager import LEDEffect


def blink(args):
    time.sleep(0.1)  # RH006: consider effect_delay(100, args)


def register_handlers(args):
    args["register_fn"](LEDEffect("Blink", blink, {}))


def initialize(rhapi):
    rhapi.events.on(Evt.LED_INITIALIZE, register_handlers)
```

Explicit import/local aliases, positional or keyword constructor arguments and
literal effect lists/tuples are supported. Imported or decorated/async handlers,
closures, factories, transitive helper calls and complex `try`/`with`/`match`
control flow are outside scope. Uncertain bindings are discarded. Unregistered
functions and unrelated background sleeps do not generate warnings.

## Diagnostic output

Findings include a code, severity, message and, where available, a
repository-relative source range and help:

```text
error: MAN002 Manifest domain 'other' does not match folder 'example'.
 --> custom_plugins/example/manifest.json:2:3
  |
2 |   "domain": "other",
  |   ^^^^^^^^
  |
help: Change the manifest domain to 'example'.
```

GitHub Actions receives equivalent annotations. Local output uses color on
interactive terminals; `NO_COLOR` disables it.

## Adding a rule

1. Subclass `Rule` in `rhfest/rule.py` with a new stable code, family, phase and
   order. Declare `requires` as a `frozenset` of typed `Capability` members.
2. Consume shared `ValidationContext` data and return `Diagnostic` values from
   `check()`. Do not log, exit or depend on another rule instance.
3. Register it in `DEFAULT_RULES`, document the code and add focused tests.

Source rules reuse parsed `PythonSource` values from `Capability.PYTHON_SOURCES`;
do not rediscover or reparse files. RH003–RH005 use
`rhfest/compatibility/analysis.py` for shared access, call and guard facts.
This cache belongs to one context and exact source object; source replacement
invalidates it. Keep source snapshots read-only and compatibility decisions
outside the cache. Rules must work independently of consumer order.

## Engine contract

The registry validates codes, phases, families, ordering and capabilities before
analysis. A rule can emit only its own code and family.

| Phase | Family | Requires successful phase |
| --- | --- | --- |
| `structure` | `STRxxx` | — |
| `manifest` | `MANxxx` | `structure` |
| `source` | `RHxxx` | `structure` |

Source analysis is independent of manifest validity. Rule selection filters
collected diagnostics after analysis, preserving shared discovery and phase
dependencies. Only selected diagnostics determine output and exit status.

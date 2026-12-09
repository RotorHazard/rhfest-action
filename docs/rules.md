# RHFest rules

This document is the canonical catalog of RHFest validation rules. Rule codes
are part of RHFest's public output and must not be reassigned to another meaning.

## Rule families

- `STRxxx` — repository and plugin structure
- `MANxxx` — `manifest.json` loading and validation
- `RHxxx` — RotorHazard-specific Python source analysis

## Structure rules

### STR001 — Custom plugins entry

Require a `custom_plugins` entry at the repository root.

### STR002 — Single plugin entry

Require exactly one entry below `custom_plugins`.

### STR003 — Manifest file

Require `manifest.json` below the discovered plugin entry.

### STR004 — Plugin entry point

Require the single plugin entry to be a directory containing a regular
`__init__.py` file so RotorHazard can load it as a plugin. Plugin directories
and entry points that resolve outside the repository are rejected. Replace a
non-directory entry with a plugin directory, or add a regular `__init__.py`
file inside the existing plugin directory.

## Manifest rules

### MAN000 — Manifest parsing

Read `manifest.json` once as UTF-8 and parse it once as JSON. The source and
parsed value are retained together in `ValidationContext` for all later manifest
rules. File access, Unicode decoding, repository-boundary, and JSON syntax
failures are emitted as `MAN000` errors through the shared reporter instead of
raising an unhandled exception.

JSON syntax diagnostics include a repository-relative path and one-based source
location. `MAN001` and later manifest rules run only when MAN000 produced a
parsed manifest document. A valid JSON `null` value is therefore distinguishable
from a parsing failure and still reaches schema validation.

### MAN001 — Manifest schema

Validate all required and optional fields and formats with the manifest schema.
One invalid manifest can produce multiple `MAN001` diagnostics. Extra fields are
rejected.

Plugin domains may contain lowercase letters, numbers, and internal single
underscores. Hyphens, leading or trailing underscores, and consecutive
underscores are rejected.

The dormant `zip_release` custom validation is not enabled. `zip_release`
therefore remains an extra manifest key under the active schema.

### MAN002 — Manifest domain

Require the manifest `domain` to match the name of its parent folder.

## RotorHazard source rules

### RH000 — Python source parsing

Discover all `.py` files below the validated plugin directory in deterministic
repository-relative path order. Each file is read and parsed once with Python's
standard `ast` module, then retained in `ValidationContext` for all subsequent
`RHxxx` rules.

Unreadable UTF-8 source and Python syntax errors produce `RH000` diagnostics
through the shared reporter. A parse failure in one file does not prevent rules
from analyzing other successfully parsed files. Python files outside the
discovered plugin directory are not analyzed. A plugin directory symlink that
resolves outside the repository is rejected with `RH000` before source discovery
starts.

### RH001 — Private RHAPI access

Reject access to `_racecontext` through an RHAPI-derived expression. RotorHazard
stores its internal race context on the root API object and its public namespace
implementations, but this is an implementation detail rather than part of the
plugin API contract. See the pinned RotorHazard
[`RHAPI.py` implementation](https://github.com/RotorHazard/RotorHazard/blob/main/src/server/RHAPI.py#L29).

For example, RH001 detects all of these accesses:

```python
def initialize(rhapi):
    context = rhapi._racecontext
    database_context = rhapi.db._racecontext

    database = rhapi.db
    alias_context = database._racecontext
```

The rule recognizes parameters named `rhapi`, following RotorHazard's documented
`initialize(rhapi)` and plugin callback convention. Provenance is retained
through simple local name aliases and attribute chains. Reassignment and local
parameter shadowing invalidate an alias; conditional aliases are retained only
when every branch establishes them.

Diagnostics retain the first non-private attribute traversed from RHAPI through
aliases. For example, both `rhapi.db._racecontext` and a `database = rhapi.db`
alias report that the value originated from `rhapi.db`. This is syntactic origin
information, not a hard-coded catalog of RotorHazard namespaces, so adding or
renaming namespaces does not require an RHFest release. Root access and
control-flow paths with different possible origins receive general public-RHAPI
guidance instead of an uncertain replacement. RH001 does not offer an automatic
fix because the intended public operation cannot be inferred safely from
`_racecontext` alone.

The analysis is deliberately conservative. It does not infer provenance through
function calls, containers, imports, tuple unpacking, lambdas, or
interprocedural data flow. It does not flag unrelated objects merely because
they expose `_racecontext`, and it does not prohibit other underscore-prefixed
attributes. Comments and string literals are naturally ignored by the AST
analysis.

### RH002 — Initialize entry point

Require `__init__.py` to contain exactly one synchronous, undecorated top-level
`def initialize(rhapi)`. The single `rhapi` parameter may be positional-only or
regular positional and may carry a type annotation. Return annotations are also
accepted. Defaults, keyword-only parameters, extra parameters, `*args`,
`**kwargs`, decorators, and `async def` are rejected because they do not express
the documented contract unambiguously. Multiple top-level definitions,
including overload-style declarations, are rejected as ambiguous.

Nested functions, class methods, imported names, assignments, lambdas, comments,
and strings named `initialize` do not satisfy the entry-point contract. RH002
uses the AST and source text cached by RH000 and never reparses `__init__.py`.
Guidance refers to RotorHazard's stable `initialize(rhapi)` plugin contract and
does not embed a version-specific list of RHAPI methods.

### RH003 — Minimum API requirement

Warn when a proven public RHAPI member access was introduced after the manifest's
declared `required_rhapi_version`. The diagnostic identifies the member, declared
and required API versions, source range, and immutable upstream source reference.
Warnings do not change the process exit status. Normal `select` and `ignore`
configuration applies, including `--ignore RH003`.

RH003 consumes RH000's cached ASTs and the public-path provenance shared with
RH001. It recognizes direct access, callback parameters named `rhapi`, and simple
local root, namespace, and member aliases. Reassignment and ambiguous branch
merges invalidate precise public paths; unrelated values are not classified as
RHAPI merely because they expose a matching method name.

Recognized `hasattr`/`getattr` or `API_VERSION_MAJOR`/`API_VERSION_MINOR`
conditionals, short-circuit feature checks, early-return guard clauses, and
`AttributeError` fallback regions are excluded conservatively. Both branches of
recognized compatibility checks are excluded; RH003 does not evaluate arbitrary
Python predicates. This favors false negatives over raising the minimum for a
legitimate optional feature. Dynamic lookup, imported helpers, object fields,
containers, arbitrary call results, closures, and complex interprocedural flows
are outside the initial analysis.

Only API versions observed in the bundled catalog and explicitly reviewed API
majors are compared. Unknown members/versions and missing or invalid manifest
requirements do not yield an invented minimum. A member present in an older
release but removed later is not a newer-introduction finding; signature changes
and verified deprecations/removals belong to RH004 and RH005.

When the selected snapshots sharing the declared API version disagree on member
availability, RH003 lists the exact snapshots where it is present and absent.
It does not invent a higher API minimum or label absence as documented removal.
A feature fallback can accommodate these release differences. It considers all
stable snapshots for the exact API, falling back to prereleases and then
development observations only when that API has no higher-priority channel.
Unknown paths and uncovered API versions produce no availability warning.

Development and prerelease observations are identified explicitly in diagnostics.
A member observed only on development does not become part of a stable contract
simply because upstream has not incremented its API number. Published evidence
takes precedence for published API requirements; retained development history
prevents later refreshes from discarding known development targets.

This detects some underestimated requirements; an absence of warnings does not
certify runtime compatibility. See [catalog maintenance](rhapi-catalog.md).

### RH004 — API call signature compatibility

Warn when a statically resolved public RHAPI call is rejected by every known
signature at the manifest's declared `required_rhapi_version`. This covers
unexpected keyword arguments, too many positional arguments, missing required
parameters, positional-only/keyword-only restrictions, repeated keywords, and
parameters supplied twice. Defaults and variadic parameters follow Python's
argument-binding semantics; upstream code and argument expressions are never
executed. Parameter types and values are not checked.

RH004 reuses RH000's ASTs and the public-path provenance shared with RH001 and
RH003, including simple local aliases to bound methods. It compares only exact,
covered API versions within a reviewed API major. Stable snapshots take
precedence over prereleases, then development snapshots. If multiple signatures
exist for the same selected API/channel, accepting any known signature prevents
a finding. Every selected snapshot must contain the member with a known
signature before RH004 can warn. A missing member, unknown decorator signature,
or callable property prevents a signature finding; a signature observed in one
release is not extrapolated to another. RH004 does not extrapolate a signature
from a neighboring API minor.

The bundled signatures include methods decorated with the verified upstream
`callWithDatabaseWrapper` implementation. Its full AST must match the reviewed
forwarding code in that snapshot, with unambiguous decorator/import bindings.
The extractor preserves the wrapped method's argument categories and strips an
instance/class receiver once. Unknown or changed wrappers and unsupported
descriptor ordering remain unresolved; the decorator name alone is not proof.
See [verified forwarding decorators](rhapi-catalog.md#verified-forwarding-decorators)
for the supported combinations and immutable source references.

Explicit public root method aliases, including `rhapi.__`, use the bound target
signature recorded for each snapshot. Diagnostics keep the public alias name.
Missing, cyclic or dynamic targets remain unknown; a known signature in another
release is not sufficient. See [public method aliases](rhapi-catalog.md#public-method-aliases).

Calls protected by RH003's recognized feature/version guards or explicit
`AttributeError`/`TypeError` fallback regions are excluded conservatively. Dynamic
call targets, callable property/attribute values, unresolved `*args`/`**kwargs`,
and members missing from the target API are not signature findings. RH003
handles newer member introductions separately.

An explicit `--target SNAPSHOT` or `RHFEST_TARGET` adds a separate signature
check against that exact bundled snapshot, using the same stable/prerelease/
development ID resolution as RH005. It never replaces the manifest minimum
check: a target-compatible call may still warn about its declared minimum, and
a minimum-compatible call may warn about the target. Without a target only the
minimum contract is checked. An uncovered minimum version does not prevent
checking a known target within a reviewed API major; cross-major comparisons
remain outside coverage.

Target findings name the RotorHazard snapshot, channel and RHAPI version.
Equivalent binding errors at the same source location are combined into one
warning identifying both scopes and preserving each scope's signatures and
source evidence. Different binding errors remain separate, in minimum-then-target
order. The same guard and dynamic-argument exclusions apply to both checks.
Missing members, properties and unknown target signatures do not establish
signature incompatibility or documented removal; no neighboring snapshot is
used as a substitute.

Diagnostics identify the member, declared API, incompatible argument or binding
error, known bound signatures, and an immutable upstream source reference.
Unknown default values are displayed as `...`. This is a warning-first rollout:
findings do not fail builds, and normal selection controls including
`--ignore RH004` apply. An absence of findings does not certify runtime
compatibility or later versions' behavior.

### RH005 — API lifecycle evidence

Warn about statically established public RHAPI members that are explicitly
marked deprecated or documented as removed at the selected target. A
**deprecated** member is still present in the target source. A **removed** member
requires a reviewed official notice and confirmed absence in that target.
Missing members, similar method names, and changes in behavior do not establish
removal or a replacement.

By default, the target is the manifest's exact declared RHAPI version. Stable
snapshots take precedence over prerelease and development snapshots. All
snapshots in the selected API/channel must agree on the lifecycle state;
ambiguous patch-level history yields no finding. A member deprecated or removed
only in a later API does not invalidate a legitimate older minimum.

To inspect lifecycle state for a particular runtime, pass `--target v4.5.2`
or set `RHFEST_TARGET`. The CLI flag overrides the environment variable.
Release IDs may omit `v`;
prereleases and development snapshots require their exact bundled IDs (a
development ID includes its commit SHA). Unknown targets fail configuration with
exit code 2 and never trigger a download. Unreviewed API majors are not enabled.
The target selects RH005 lifecycle evidence and adds an exact-snapshot signature
check to RH004. RH003 still checks the manifest minimum; RH004 always keeps its
minimum check alongside any target check.
It does not certify complete runtime compatibility.

RH005 shares the existing public-member alias analysis and excludes recognized
feature/version guards and `AttributeError` fallback regions. Dynamic access,
unknown versions, cross-major assumptions, and missing evidence produce no
speculative finding. Simple method aliases are diagnosed where the member is
first retrieved. Normal select/ignore controls apply, including `--ignore RH005`.
Warnings alone do not fail validation.

Diagnostics distinguish available-but-deprecated members from documented
removals and include the affected target and an immutable evidence link. A
replacement is suggested only when the reviewed official removal notice names
it explicitly. See [catalog maintenance](rhapi-catalog.md) for supported evidence
formats and the current coverage.

### RH006 — Delay calls in registered LED effect handlers

Warn about resolved `time.sleep` and `gevent.sleep` calls directly inside a
registered LED effect handler. RotorHazard requires `effect_delay(ms, args)` to
allow clean effect termination; even a cooperative `gevent.sleep` bypasses this
contract. The diagnostic recommends the supported helper, points to the exact
call, and links to the pinned official documentation. It does not rewrite calls:
sleep arguments use seconds, whereas `effect_delay` uses milliseconds and needs
the handler's argument dictionary.

The initial rule establishes this same-module chain from RH000's cached AST:

1. An explicit import resolves `eventmanager.Evt.LED_INITIALIZE`.
2. A proven `rhapi.events.on` call connects that event to a module-level callback.
3. The callback's first positional argument supplies `args["register_fn"]`.
4. That callable receives a resolved `led_event_manager.LEDEffect`, with an
   explicit module-level handler function and required constructor arguments.

For example:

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

Explicit import aliases, simple local aliases, positional/keyword constructor
arguments, and literal lists/tuples iterated for registration are supported.
Reassignment, parameter/local shadowing, ambiguous branch bindings, and visible
object mutations invalidate uncertain provenance. Multiple registrations of the
same handler yield one finding per delay call, in deterministic source order.
Nested files are discovered through the existing source context and analyzed
independently. Unrelated background sleeps and unregistered functions do not
produce RH006 findings.

Analysis deliberately excludes imported handler implementations, nested
closures, decorated/async handlers, lambda/generator bodies, arbitrary factory
results (including `discover()`), and transitive helper calls. Complex
`try`/`with`/`match` regions and asynchronous control flow are not analyzed;
their uncertain bindings are invalidated. Thus a helper called by a registered
handler can still contain an undetected sleep. This rule does not certify
runtime behavior or prove which nonconstant conditions execute. It never imports
plugin modules, executes source, or consults the RHAPI catalog.

RH006 starts as a warning: findings do not fail validation. Normal selection
controls apply, including `--select RH006` and `--ignore RH006`. Its maintenance
boundary is the documented LED contract and the two explicitly documented delay
functions, rather than a broad table of RotorHazard APIs.

## Diagnostic output

Every diagnostic contains a stable code, severity, message, family, and optional
repository-relative path, one-based source range, and help text.

Local output follows the Ruff/ty full-diagnostic layout, including ANSI color on
interactive terminals, source ranges, and help text when available:

```text
error: MAN002 Manifest domain 'other' does not match folder 'example'.
 --> custom_plugins/example/manifest.json:2:3
  |
2 |   "domain": "other",
  |   ^^^^^^^^
  |
help: Change the manifest domain to 'example'.
```

On GitHub Actions, the same information is emitted as workflow-command metadata:

```text
::error title=rhfest (MAN002),file=custom_plugins/example/manifest.json,line=2,col=3,endLine=2,endColumn=11::custom_plugins/example/manifest.json:2:3: MAN002 Manifest domain 'other' does not match folder 'example'.%0A  help: Change the manifest domain to 'example'.
```

`NO_COLOR` disables local ANSI styling. Non-interactive output is uncolored
automatically.

## Adding a rule

1. Subclass the common `Rule` contract in `rhfest/rule.py` with a new stable code,
   family, phase, and order. Focused rules may live in a subpackage such as
   `rhfest/compatibility/`; the built-in registry stays in `rhfest/rules.py`.
2. Declare required context values as a `frozenset` of typed `Capability`
   members in `requires`. Use `ValidationContext` for shared discovery data
   instead of another rule instance.
3. Return `Diagnostic` values from `check()`; do not log or exit from a rule.
4. Register the rule in `DEFAULT_RULES`.
5. Document its stable code in this catalog.
6. Add focused engine, rule, reporter, and outcome tests as appropriate.

Python source rules must consume the parsed `PythonSource` values exposed through
`Capability.PYTHON_SOURCES`; they must not rediscover files or parse source a
second time. Keep provenance helpers in `rhfest/source.py` reusable when a
future rule needs the same conservative symbol knowledge.

RH003, RH004 and RH005 request a shared provenance analysis from
`rhfest/compatibility/analysis.py`. Each parsed source snapshot is analyzed once
for those three rules within its `ValidationContext`. The result retains both
ordered callback streams (public member accesses and calls) and immutable guard
sets. Attribute and call guards remain separate: a `TypeError` fallback protects
RH004 calls, while `AttributeError` protects member accesses as well.

The first consuming rule prepares the cache; no compatibility rule must run
before another one. Each rule still applies its own filtering, catalog evidence
and diagnostic ordering. Selection continues to filter diagnostics after
analysis. Cache entries are local to the context and tied to the exact
`PythonSource` object, so a newly parsed snapshot replaces the entry for that
path even when its text is unchanged. AST nodes and guard IDs are never reused
from a different context or source snapshot. Source snapshots are treated as
read-only. Manifest requirements, target selection and diagnostics are not
cached, so rules evaluate the current compatibility inputs on every check.

Structure errors prevent the manifest phase from running. MAN000 converts
manifest loading and JSON parsing failures to diagnostics; later manifest rules
require its successfully prepared document.

## Engine contract

The engine validates its complete registry before analyzing a repository. It
rejects malformed or duplicate codes, unknown phases, family/phase conflicts,
non-integer order values, and prerequisites that are not typed `Capability`
members. A rule is also prevented from emitting a diagnostic under another
rule's code or family.

Phases and their success dependencies are declarative:

| Phase | Family | Requires successful phase |
| --- | --- | --- |
| `structure` | `STRxxx` | — |
| `manifest` | `MANxxx` | `structure` |
| `source` | `RHxxx` | `structure` |

The `source` phase is independent of manifest policy. Python source rules can
therefore run when repository discovery succeeds, even if
`manifest.json` contains a schema or domain error.

Rule selection filters collected diagnostics after analysis instead of skipping
registered rules. Exact codes and complete family prefixes are resolved against
the validated registry before analysis starts. `ignore` is applied after
`select` and takes precedence. Context discovery and phase failure behavior
therefore remain available to dependent rules even when a prerequisite rule's
own diagnostic is not selected for display. The filtered diagnostics are the
ones rendered, summarized, and used to calculate exit status.

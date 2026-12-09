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

Availability evidence links present members to their recorded commit-pinned
definition spans. Reviewed absence links to the whole snapshot source, since a
missing member has no definition location.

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

Warn about statically resolved RHAPI calls with proven argument-binding failures.
The manifest's `required_rhapi_version` remains a declared minimum, not a promise
of compatibility with every later RotorHazard release or a runtime selection.
RHFest never raises or rewrites that minimum automatically.

The minimum check compares all selected snapshots at the exact declared API.
Stable snapshots take precedence, then prerelease and development observations
when no higher-priority channel covers that API. Every selected member signature
must be known and reject the call before a minimum incompatibility is reported.
Any accepted or unknown shape, missing member or uncovered minimum suppresses
that minimum finding. API versions are not interpolated across gaps.

Independently, release advice checks every covered official stable snapshot in
the same reviewed API major whose API version is at or above the minimum, through
the latest bundled stable release. Each snapshot is checked against its own
signature. A minimum-compatible call may still have an observed signature risk
in some releases; a newer compatible release does not cancel a minimum finding.
Mixed compatible/incompatible snapshots sharing an API version are described by
name, never as proof that the entire API version is incompatible. An uncovered
minimum may still allow a finding about a specifically observed newer stable
snapshot; it does not establish a minimum contract for the uncovered version.
Prerelease/development snapshots do not generate release advice.

Equivalent binding errors for the same call and source token are grouped into
one warning, distinguishing the declared minimum and named stable snapshots.
The evidence retains each scope's signatures and immutable source URL with the
member definition's exact line span. Alias evidence also links the assignment and
canonical definition separately. Different
binding errors remain separate, in minimum-first then numeric release order.
Unknown signatures, missing members, properties, unresolved calls and incomplete
coverage supply no signature proof. Absence is never treated as documented
removal, and no neighboring release supplies a missing signature.

Member source coordinates describe upstream code; the reported diagnostic range
still locates the plugin call or keyword. Missing-member evidence has no invented
source span. See [member source provenance](rhapi-catalog.md#member-source-provenance).

RH004 consumes the shared context-local provenance analysis, including simple
root, namespace and bound-method aliases. It preserves the alias name and source
range used by the plugin. Known signatures include the
[verified forwarding decorator](rhapi-catalog.md#verified-forwarding-decorators)
and [public method aliases](rhapi-catalog.md#public-method-aliases).
Unexpected keywords, positional/keyword-only restrictions, repeated arguments,
missing required parameters, defaults and variadic parameters follow Python
binding semantics without evaluating argument values. Unknown defaults display
as `...`; parameter types and behavior are not checked.

Existing feature/version guards and `AttributeError`/`TypeError` fallbacks remain
conservative exclusions for both minimum and release checks. Compound predicates
are not evaluated; a guarded path is not a promise of compatibility. Unresolved
`*args`/`**kwargs`, arbitrary decorators and callable property values stay unknown.

RH004 is advisory: warnings do not fail validation, and normal selection controls
including `--ignore RH004` apply. Reviewing call arguments or a compatibility
fallback remains the developer's decision; newer-release advice does not require
raising the manifest minimum. No finding certifies full runtime compatibility.

### RH005 — API lifecycle evidence

Give modernization advice using explicit upstream evidence in the latest bundled
**stable** RotorHazard release of the declared minimum's reviewed API major,
provided that release meets the declared API minimum. A deprecated member is
still present in that snapshot. A removed member needs a reviewed official notice
for that exact snapshot and confirmed absence there. Replacement advice is
included only when explicitly named by the official evidence.

RH005 uses that release's own definitions and notices; it does not extend an
older notice to later snapshots, borrow an older deprecation when the latest
state is unknown, or infer removal/replacement from absence. Different API majors
and prerelease/development snapshots do not supply default lifecycle advice.
Missing/invalid minimum declarations and coverage entirely below the minimum
produce no speculative advice. A latest stable release below the API minimum
does not cause a fallback to an older release. Selection uses numeric RotorHazard
release order, independently of API version labels shared by multiple releases.

The recognized extractor marker is an unconditional leading method-body comment
starting with `Deprecated.`. Conditional warnings and parameter-level notes are
not member-wide evidence. Reviewed removal notices pin the official source,
quote, hash and affected snapshots. See [catalog lifecycle evidence](rhapi-catalog.md#lifecycle-evidence).

RH005 shares provenance and attribute guards with RH003, including simple method
aliases. `AttributeError` fallbacks and feature/version checks are excluded
conservatively. A method alias retains its original deprecation evidence, while
removal advice still requires a notice for the public path being diagnosed.

Messages identify the latest bundled stable release and distinguish
`available but deprecated` from `documented as removed`, with immutable evidence
links. They do not claim knowledge of the user's installed version or require an
upgrade, dropping legacy support, or changing the manifest minimum. Findings are
warnings with the existing selection, ignore and exit-status behavior; use
`--ignore RH005` to filter them.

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
read-only. Manifest requirements, catalog evidence and diagnostics are not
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

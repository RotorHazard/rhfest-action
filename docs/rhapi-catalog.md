# RHAPI compatibility catalog

The compatibility rules use generated data rather than a handwritten table of
methods and minimum versions. The catalog is shipped in
`rhfest/compatibility/data/catalog.json`; ordinary validation, Docker, and
pre-commit runs do not contact GitHub or execute RotorHazard code.

RH003–RH005 share a context-local cache of source provenance, public accesses,
calls and compatibility guards. This reduces repeated source analysis without
changing catalog selection, compatibility evidence or diagnostic ordering.
The cache stores facts for an exact parsed source snapshot; it never shares
results across validation contexts or caches compatibility decisions. See the
[rule authoring contract](rules.md#adding-a-rule) for details.

## Data and coverage

Schema 3 stores stable releases, prereleases, and official default-branch
observations as distinct snapshots. Each snapshot records its channel, ref,
immutable upstream commit, RHAPI major/minor, SHA-256 of the UTF-8 source, and immutable
source URL. Public root and namespace members retain per-snapshot availability.
Development identities contain the commit SHA, so later refreshes retain older
observations instead of rewriting their evidence.
Identical definitions are grouped to keep generated diffs reviewable. Method
definitions include parameter names, positional/keyword categories, required
parameters, and variadic flags. Properties and attributes are distinguished from
methods. The extractor recognizes the reviewed `callWithDatabaseWrapper`
implementation described below. Arbitrary decorators yield an unknown signature;
they are not assumed to preserve the wrapped function's call contract.

The catalog covers public definitions and explicit namespace construction in
`src/server/RHAPI.py` from semantic published releases starting with RotorHazard
4.0.0 and the official development branch. Early 4.0.0 prereleases predate the
supported versioned API and are excluded. It does not claim coverage of private
internals, dynamically created
members, external namespace implementations, arbitrary object attributes,
events, enumeration values, or behavior. Structural changes and unknown
inheritance require an extractor review rather than silently dropping a
namespace. A changed schema version is rejected explicitly by the runtime loader.

`SUPPORTED_API_MAJORS` in `rhfest/compatibility/catalog.py` is an explicit review
boundary. Newly observed major versions can be stored, but RH003 does not assume
cross-major compatibility or automatically enable a new major. API minors are
compared numerically; gaps such as 1.6 without a covered release are not filled
by extrapolation.

Different RotorHazard releases can expose the same RHAPI version. The catalog
keeps those snapshots distinct. The shared resolver selects every stable snapshot
for an exact API version, falling back to prerelease and then development
snapshots only when no higher-priority channel covers that API. It distinguishes
a catalogued path present in a snapshot, a catalogued path absent there, and an
unknown public path. Uncovered API versions have no selected snapshots.
A present method can still have an unknown signature.

RH003 checks minimum availability only, including mixed availability in selected
snapshots sharing the declared API. It names observed presence and absence
without inventing a higher API minimum or documented removal.

RH004 preserves that minimum's independent signature check. It also checks each
covered official stable release at or above the declared API minimum in the same
reviewed major. Proven failures are scoped to named snapshots, including partial
incompatibility within one API version. Equivalent call/reason findings are
grouped with their source evidence. Unknown or absent definitions do not supply
signature proof, and gaps are not extrapolated. A newer compatible signature does
not cancel a minimum finding. Prerelease/development snapshots never generate
forward-looking advice.

RH005 uses explicit lifecycle evidence from the latest eligible stable release
in numeric RotorHazard release order, not a single representative API version.
That release must meet the declared API minimum in the same reviewed major.
Deprecated-but-present and documented removal remain distinct, and absence never
establishes removal or a replacement. Evidence for an earlier snapshot is not
automatically extended to the latest one. Unknown latest evidence gives no
lifecycle finding.

This policy is advisory. It never rewrites the manifest minimum, selects a runtime
for the user or claims knowledge of an installed version. Keeping legacy support
remains a developer decision. Coverage describes the bundled observations only,
not missing releases or a continuous range of full behavioral compatibility.
There is no runtime-selection setting, manifest field or Action input. See the
[v4.0.0 migration notes](../CHANGELOG.md) for removal of the earlier configuration.

Development-only members are reported as development observations,
even when upstream has not incremented the API constant yet. Published evidence
is preferred when checking a published API contract: a historical development
snapshot must not lower a released member's minimum. Earlier development
observations remain usable for plugins that declare a development-only API
version after upstream moves on. Absence from a snapshot alone is not evidence
of deprecation.

## Member source provenance

Schema 3 retains semantic definition variants and adds a `sources` map to each
variant. Its keys are the variant's exact snapshot IDs; each value records
one-based, inclusive `line` and `end_line` coordinates. Each reference resolves
through that snapshot's existing immutable commit, source URL and SHA-256. URLs
are stored once per snapshot rather than repeated for every member. Snapshots
also record the pinned source's `line_count` to bound every span.

For example, a variant may contain:

```json
"sources": {
  "v4.2.0": {"line": 120, "end_line": 128},
  "v4.2.1": {"line": 124, "end_line": 132}
}
```

These are illustrative coordinates. Real coordinates come only from the AST of
the pinned source. A method/property span includes its decorators through the
last body statement. Root attributes and aliases point to their explicit
constructor assignment. Identical semantic definitions remain grouped even when
their locations differ between snapshots. Signature checking of an alias links
both its assignment and the canonical method definition, without rebinding the
receiver or treating the canonical method as a replacement recommendation.

RH003 availability/introduction evidence and RH004 signature evidence use
commit-pinned GitHub links with `#Lstart-Lend` anchors, or `#Lstart` for a single
line. Absence has no definition span: a mixed-availability finding provides
precise present-definition links and whole-file snapshot references for reviewed
absence, without inventing a missing-member location.

Definition provenance is distinct from lifecycle evidence. RH005 still cites
the exact explicit `Deprecated.` comment line or the separately reviewed removal
notice. A definition span alone establishes neither deprecation, removal nor a
replacement. Direct deprecation markers must lie inside their recorded method
span; aliases retain the canonical method's marker and source line.

New generation must record a bounded span for every member/snapshot reference.
Partial maps, missing source sizes, invalid/reversed/out-of-file coordinates and
contradictory marker locations are rejected. Incomplete extraction fails before
the updater can replace the existing catalog. Rendering and reproduction remain
deterministic and offline. No upstream module is imported or executed.

The metadata is additive: existing schema-3 readers can ignore it. This loader
also accepts older schema-3 catalogs without any member source maps or source
line counts, using only their immutable whole-file links. It never guesses
precise lines for legacy data. New source metadata must be complete across the
catalog; partially removed metadata is not interpreted as legacy coverage.

## Public method aliases

The extractor resolves explicit root assignments such as
`self.__ = self.language.__` in constructor source order. The target must already
be a known bound method on the root or an explicitly constructed namespace.
Previously resolved method aliases can be chained; their canonical target is
flattened. Each public alias keeps its own path and snapshot availability, with
the target's already bound signature copied once. Changes to the target or its
signature stay specific to that snapshot. RH003 compares the public alias's
availability, and RH004 diagnostics retain the alias name used by the plugin.

Schema 3 adds optional `alias_of` metadata to resolved method definitions, for
example `"alias_of": "language.__"` on the `__` member. The normal `kind` and
`signature` fields remain usable by existing readers without following aliases.
Catalogs without `alias_of` still load. Validation checks that each canonical
target is a direct public method in every referenced snapshot, with matching
signature and deprecation evidence. Self references, cycles, missing targets
and cross-snapshot contradictions in metadata are rejected.

Missing or forward targets, cyclic assignments, private/external paths,
`getattr` lookups and arbitrary call results keep unknown signatures. Properties
and namespace objects are not assumed to be callable methods. Aliases depending
on rebound roots or nested mutations also remain unresolved; the extractor
does not model arbitrary constructor execution. Conditional or annotated
initialization, deletions, augmented assignments and unsupported namespace
constructors still require review.

A resolved alias to a deprecated method retains that method's explicit marker
and source line. A removed canonical path does not establish a removal notice
for a public alias. RH005 still requires reviewed evidence for the public path
it diagnoses.

The bundled `__` alias points to `language.__` in every pinned snapshot. Its
assignment and translation-method signature are verified in immutable sources,
including [v4.2.0](https://github.com/RotorHazard/RotorHazard/blob/ba713ed2994912184836862bebc24621dd600b5c/src/server/RHAPI.py),
and preserved in regression fixtures. Normal validation remains offline and
never evaluates the constructor or imports upstream code.

## Verified forwarding decorators

`callWithDatabaseWrapper` is verified from the complete function AST in each
pinned `RHAPI.py`, including its `functools.wraps` decoration, database-session
context and unchanged `func(self, *args, **kwargs)` forwarding. The reviewed
implementation occurs in immutable releases including
[v4.2.0](https://github.com/RotorHazard/RotorHazard/blob/ba713ed2994912184836862bebc24621dd600b5c/src/server/RHAPI.py)
and [v4.5.2](https://github.com/RotorHazard/RotorHazard/blob/d7f650928903517cfdb41fdc5fa861db183eca0f/src/server/RHAPI.py).
A regression fixture preserves this source excerpt. Matching ignores comments
and formatting, but a changed implementation or ambiguous decorator/`functools`
binding leaves the decorated signature unknown. The name or `functools.wraps`
alone is never sufficient evidence. Shadowing in nested scopes is conservatively
treated as ambiguous as well.

For verified instance methods and `@classmethod` outside the verified wrapper,
the catalog retains the underlying method's parameters and strips the bound
receiver exactly once. Positional-only, keyword-only, required, optional and
variadic arguments keep their original categories. A `staticmethod` combined
with this wrapper remains unknown: the wrapper itself requires a positional
receiver even if the underlying function would accept keyword-only arguments
or no arguments. A wrapper outside `classmethod`, repeated wrappers, decorator
calls, qualified aliases and arbitrary decorator stacks also stay unknown.
Plain `staticmethod` and `classmethod` signatures retain their existing binding
semantics. Property signatures remain unknown.

Verification happens during catalog generation using ASTs only. Validation
continues to read schema-3 signatures offline and never imports or executes
upstream code. Any newly recognized wrapper implementation requires review,
regression tests and catalog regeneration before it can affect RH004.

## Lifecycle evidence

RH005 reads lifecycle evidence from the same bundled catalog. The extractor
recognizes an unconditional leading method-body comment starting with
`Deprecated.` and retains the exact message and source line. Conditional
warnings, argument notes, and arbitrary occurrences of words such as
"deprecated" or "removed" are not member-wide evidence. New annotation formats
need an extractor review and tests.

The current pinned upstream sources explicitly deprecate `config.config`,
`config.get_item`, and `config.set_item` starting in the covered RHAPI 1.3
snapshots. Their comments provide no explicit replacement suggestion, so RH005
does not invent one. Conditional migration warnings in `db.option` and
`db.option_set` do not deprecate those entire methods.

Verified removals are maintained in `rhfest/compatibility/data/removals.json`;
this input is part of RHFest, not a separately distributed catalog. The list is
currently empty: no reviewed upstream removal is claimed. A reviewed record
must provide:

- `member` and explicit affected `snapshots` (bundled snapshot IDs).
- Official source `commit`, `path`, and the source file's UTF-8 `sha256`.
- One-based `line`, exact `quote` (possibly multiple lines), and immutable
  `source` URL including its line anchor. The notice must explicitly mention
  the member and removal.
- Optional `replacement`, included only when named in the official quote.

The updater verifies the pinned notice source, digest, and quote before
publishing any generated data. Unknown snapshots, duplicate records, and notices
that contradict member availability fail generation. It never interprets
absence as a removal notice or extends notices to unreviewed future snapshots.
The validated notices are embedded in `catalog.json`; normal validation does
not fetch or parse upstream sources. See the [RH005 rule](rules.md#rh005--api-lifecycle-evidence)
for latest-stable modernization advice and its limits.

## Reproduce the pinned catalog offline

Use a RotorHazard Git checkout containing the pinned commits. No checkout or
execution of the upstream Python is performed:

```bash
uv run python -m rhfest.compatibility.update \
  --repository ../RotorHazard --check
```

Without `--refresh`, the updater uses only the committed snapshot pins and
`git show`. `--check` exits nonzero when regenerated data differs and never
writes output. This can be used when reviewing an RHFest release without
depending on the current upstream branch or GitHub availability.

## Discover new official snapshots

Fetch new RotorHazard objects into the source checkout, then explicitly refresh:

```bash
git -C ../RotorHazard fetch origin --tags
git -C ../RotorHazard fetch origin
uv run python -m rhfest.compatibility.update \
  --repository ../RotorHazard --refresh
```

Refresh paginates official GitHub releases and resolves their tags against the
official remote, including annotated-tag peeling. It also discovers the official
default branch and pins the last commit that changed `RHAPI.py`, avoiding
updates for unrelated upstream commits. Drafts and non-semantic historical tags
are outside this catalog. Previous development snapshots are preserved.
Schema-1 and schema-2 pins migrate explicitly; unknown future schemas require review.
`GH_TOKEN` or `GITHUB_TOKEN` may provide authentication; neither is needed for
offline checks.

Generation must finish for every selected source before atomically replacing
the existing catalog. Network errors, missing commits, malformed versions,
unsupported constructors/inheritance, or changed source layout leave the
previous catalog intact. Fetch the missing source or extend the extractor and
its tests, then rerun the update; do not delete failed releases to hide gaps.

Review new definitions, source provenance, and API major coverage before
committing the generated diff. Run Ruff, pytest, and the offline reproduction
check. Updating this data and releasing a new RHFest version is intentional:
the same RHFest version should produce the same result tomorrow.

## Weekly maintenance

`.github/workflows/refresh-rhapi-catalog.yaml` runs on Mondays at 06:17 UTC
and supports manual dispatch. The schedule becomes active once the workflow is
present on the repository's default branch. It prepares updates against
`develop` and skips verification and PR creation when the generated catalog is
unchanged. Otherwise it reproduces the catalog offline, runs Ruff and pytest,
and opens a draft PR using `.github/PULL_REQUEST_TEMPLATE/rhapi-catalog.md`. An existing open maintenance PR
is updated on the same branch. It uses the repository token and needs no new
secret. GitHub may require a maintainer to approve workflow runs originating
from that token's PR events; the maintenance job runs the checks itself before
opening the PR.

Regular CI and lint workflows run on PRs and pushes to `main`/`develop`, avoiding
duplicate feature-branch push and PR runs. Superseded runs are cancelled.

The job never merges, force-pushes, or publishes an RHFest release. It preserves
existing branch commits and merges `develop`; conflicts fail for manual review.
Review snapshot channels, definitions, and source provenance before merging.
Changed upstream structures or new API majors need extractor/compatibility
review and focused tests. Catalog updates only affect users after an RHFest
release; pin an exact release tag or commit for reproducible plugin checks.

## Catalog updates and RHFest releases

The bundled catalog belongs to the pinned RHFest release or commit. Merging a
catalog PR does not update existing Action tags or Docker images: users receive
it with a subsequent RHFest release. Catalog changes can wait for the next
regular release; each catalog PR does not require its own RHFest release.
Updating a catalog without changing the engine still changes its
available evidence, so immutable RHFest tags and images must not be overwritten.

Keep distribution bundled with RHFest. Validation uses only the included
catalog, with no runtime downloads, remote cache, or separate catalog versions
for users to manage. Weekly maintenance prepares reviewed changes for a future
release; it does not change the behavior of an already released RHFest version.

## Rules and follow-up work

- [Catalog foundation #386](https://github.com/RotorHazard/rhfest-action/issues/386).
- [RH003 #387](https://github.com/RotorHazard/rhfest-action/issues/387): warning-only
  checks for unguarded public member introductions newer than the declared API.
- [RH004 #388](https://github.com/RotorHazard/rhfest-action/issues/388): call
  signature compatibility, including parameters added to existing methods.
- [RH005 #389](https://github.com/RotorHazard/rhfest-action/issues/389): verified
  official deprecations/removals and latest-stable modernization advice.

RH003, RH004, and RH005 use the bundled catalog for member introductions, call
signature compatibility, and explicit lifecycle evidence respectively. None of
these rules certifies behavioral or complete runtime compatibility.

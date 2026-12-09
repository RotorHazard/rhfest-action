# RHAPI compatibility catalog

RH003–RH005 use `rhfest/compatibility/data/catalog.json`, bundled with RHFest.
Validation is offline and never imports or executes RotorHazard code. For how
this evidence affects diagnostics, see the [rule reference](rules.md#rh003--minimum-api-requirement).

## Data and coverage

The catalog covers public definitions and explicit namespace construction in
`src/server/RHAPI.py` from official semantic releases starting with RotorHazard
4.0.0, plus pinned default-branch observations. Early 4.0.0 prereleases without
the versioned API are excluded. Private internals, dynamic members, external
namespace implementations, events, enumeration values and behavior are outside
coverage.

Schema 3 keeps stable, prerelease and development snapshots distinct. Each
records its ref, immutable commit, API major/minor, source URL and SHA-256.
Development identities include the commit so refreshes preserve older evidence.
Members retain snapshot-specific availability and semantic definition variants,
including parameter categories, required arguments and variadic flags.

`SUPPORTED_API_MAJORS` in `rhfest/compatibility/catalog.py` defines the reviewed
major boundary. New majors require review; missing API minors are not inferred.
For exact-API minimum checks, stable snapshots take precedence over prerelease
and then development snapshots. Newer-release signature and lifecycle advice
uses official stable releases only. Missing members, unknown signatures and
uncovered API versions remain distinct.

## Member source provenance

Each definition variant has a `sources` map keyed by snapshot ID, containing
one-based inclusive `line` and `end_line` values. Snapshots carry a `line_count`
to bound these spans. Method/property spans include decorators and the body;
root attributes and aliases point to constructor assignments. Line shifts do
not split otherwise identical semantic definitions.

RH003/RH004 render commit-pinned definition links; alias calls also link the
canonical method. Missing members have no definition location and use whole-file
references. Definition locations establish no lifecycle status: RH005 keeps its
separate explicit comment or removal-notice evidence.

New generation requires complete, bounded source metadata for every reference.
Partial maps, invalid coordinates and direct deprecation markers outside their
method span are rejected. Legacy schema-3 catalogs without source maps or line
counts still load with whole-file links; precise locations are never guessed.

## Public method aliases

Explicit root assignments such as `self.__ = self.language.__` resolve in
constructor order to already known bound methods. Aliases retain their own
availability and public name, the canonical target in optional `alias_of`
metadata, and its bound signature and deprecation evidence. Alias chains are
flattened and the receiver is stripped only once.

Missing/forward/cyclic targets, dynamic lookups, rebound roots and unsupported
mutations remain unresolved. Properties and namespaces are not assumed callable.
The loader checks canonical targets, signatures and lifecycle metadata in every
referenced snapshot. A canonical method's removal does not establish a removal
notice for its alias.

## Verified forwarding decorators

The extractor recognizes `callWithDatabaseWrapper` only when its complete AST
matches the reviewed implementation: `functools.wraps`, database-session context
and unchanged `func(self, *args, **kwargs)` forwarding. A matching name alone is
insufficient. Changed implementations, ambiguous bindings and unsupported
stacks leave signatures unknown.

Verified instance methods and an outer `classmethod` preserve the underlying
argument categories. Combining the wrapper with `staticmethod`, placing it
outside `classmethod`, repeating it or calling it as a decorator factory remains
unknown. Plain static/class methods retain normal binding semantics; properties
have unknown call signatures. New wrapper implementations require review,
regression tests and regeneration.

## Lifecycle evidence

The extractor accepts an unconditional leading method-body comment starting
with `Deprecated.` and retains the exact message and line. Conditional warnings
and parameter notes do not deprecate an entire member. Replacements must be
explicitly named in the evidence.

Reviewed removals are maintained in `rhfest/compatibility/data/removals.json`
and embedded in the generated catalog. Each record requires:

- `member` and explicit affected `snapshots`;
- official source `commit`, `path` and UTF-8 `sha256`;
- one-based `line`, exact `quote` and immutable `source` URL with its line anchor;
- optional `replacement`, only when named in the official quote.

The updater verifies the source, digest and quote. Unknown snapshots, duplicate
records and notices contradicting member availability fail generation. Absence
alone never establishes removal, and evidence is not extended to unreviewed
snapshots. The current reviewed removal list is empty.

## Reproduce the pinned catalog offline

Use a RotorHazard Git checkout containing the pinned commits:

```bash
uv run python -m rhfest.compatibility.update \
  --repository ../RotorHazard --check
```

Without `--refresh`, generation uses committed pins and `git show`, without
checking out or executing upstream code. `--check` exits nonzero on differences
and never writes output.

## Discover new official snapshots

```bash
git -C ../RotorHazard fetch origin --tags
git -C ../RotorHazard fetch origin
uv run python -m rhfest.compatibility.update \
  --repository ../RotorHazard --refresh
```

Refresh discovers official releases, resolves tags including annotated tags,
and pins the default branch's last `RHAPI.py` change. Drafts and non-semantic
historical tags are excluded; earlier development observations are retained.
`GH_TOKEN` or `GITHUB_TOKEN` may authenticate discovery; offline checks need
neither. Older schema-1/2 pins migrate explicitly; future schemas require review.

Generation replaces the catalog atomically only after every selected source
succeeds. Missing commits, network failures, unsupported constructors/inheritance
or changed source layout leave the previous catalog intact. Fetch missing
objects or extend the extractor and its tests; do not hide gaps by deleting
failed releases.

Review definitions, source spans, snapshot channels and API-major coverage.
Run Ruff, pytest and the offline reproduction check before committing.

## Weekly maintenance

`.github/workflows/refresh-rhapi-catalog.yaml` runs Mondays at 06:17 UTC once on
the default branch, and supports manual dispatch. Changed data is reproduced
offline and checked with Ruff and pytest before a draft PR against `develop`.
Unchanged catalogs produce no PR. The job updates its existing maintenance
branch, merges `develop` without force-pushing, and leaves conflicts for review.
It neither merges PRs nor publishes releases.

## Catalog updates and RHFest releases

Catalog changes reach users through a subsequent RHFest release; they can wait
for the next regular release. There are no runtime downloads or separate
catalog versions for users to manage. Merging a catalog PR does not change an
already released version. Preserve immutable release refs and images so pinned
validation remains reproducible.

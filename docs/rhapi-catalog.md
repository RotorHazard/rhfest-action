# RHAPI compatibility catalog

The compatibility rules use generated data rather than a handwritten table of
methods and minimum versions. The catalog is shipped in
`rhfest/compatibility/data/catalog.json`; ordinary validation, Docker, and
pre-commit runs do not contact GitHub or execute RotorHazard code.

## Data and coverage

Schema 2 stores stable releases, prereleases, and official default-branch
observations as distinct snapshots. Each snapshot records its channel, ref,
immutable upstream commit, RHAPI major/minor, SHA-256 of the UTF-8 source, and immutable
source URL. Public root and namespace members retain per-snapshot availability.
Development identities contain the commit SHA, so later refreshes retain older
observations instead of rewriting their evidence.
Identical definitions are grouped to keep generated diffs reviewable. Method
definitions include parameter names, positional/keyword categories, required
parameters, and variadic flags. Properties and attributes are distinguished from
methods. Arbitrary decorators yield an unknown signature; they are not assumed
to preserve the wrapped function's call contract.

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
keeps those snapshots distinct. RH003 compares API minima only: an API member
added without an API version increment cannot be assigned a higher API minimum
reliably. Development-only members are reported as development observations,
even when upstream has not incremented the API constant yet. Published evidence
is preferred when checking a published API contract: a historical development
snapshot must not lower a released member's minimum. Earlier development
observations remain usable for plugins that declare a development-only API
version after upstream moves on. Absence from a snapshot alone is not evidence
of deprecation.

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
Schema-1 release pins migrate explicitly; unknown future schemas require review.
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
it with a subsequent RHFest release. Multiple catalog changes can be batched in
one release. Updating a catalog without changing the engine still changes its
available evidence, so immutable RHFest tags and images must not be overwritten.

A separately versioned catalog could decouple data updates from engine releases.
That would require an explicit catalog selection, schema compatibility checks,
and recorded provenance. Any remote selection should resolve to an immutable
version and digest, not a moving `latest`; the bundled catalog should remain the
default for offline validation. This separate distribution is not implemented
by the current PR.

## Rules and follow-up work

- [Catalog foundation #386](https://github.com/RotorHazard/rhfest-action/issues/386).
- [RH003 #387](https://github.com/RotorHazard/rhfest-action/issues/387): warning-only
  checks for unguarded public member introductions newer than the declared API.
- [RH004 #388](https://github.com/RotorHazard/rhfest-action/issues/388): call
  signature compatibility, including parameters added to existing methods.
- [RH005 #389](https://github.com/RotorHazard/rhfest-action/issues/389): verified
  official deprecations/removals and explicit target-version semantics.

Only RH003 is implemented in this first change. The catalog retains the data
needed for later rules, but no speculative RH004/RH005 diagnostics are emitted.

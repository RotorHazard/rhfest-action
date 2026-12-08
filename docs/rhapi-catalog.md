# RHAPI compatibility catalog

The compatibility rules use generated data rather than a handwritten table of
methods and minimum versions. The catalog is shipped in
`rhfest/compatibility/data/catalog.json`; ordinary validation, Docker, and
pre-commit runs do not contact GitHub or execute RotorHazard code.

## Data and coverage

Each covered semantic stable RotorHazard release records its tag, immutable
upstream commit, RHAPI major/minor, SHA-256 of the UTF-8 source, and immutable
source URL. Public root and namespace members retain per-release availability.
Identical definitions are grouped to keep generated diffs reviewable. Method
definitions include parameter names, positional/keyword categories, required
parameters, and variadic flags. Properties and attributes are distinguished from
methods. Arbitrary decorators yield an unknown signature; they are not assumed
to preserve the wrapped function's call contract.

The catalog covers public definitions and explicit namespace construction in
`src/server/RHAPI.py` from semantic stable releases starting with RotorHazard
4.0.0. It does not claim coverage of private internals, dynamically created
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
reliably, and absence from a snapshot alone is not evidence of deprecation.

## Reproduce the pinned catalog offline

Use a RotorHazard Git checkout containing the pinned commits. No checkout or
execution of the upstream Python is performed:

```bash
uv run python -m rhfest.compatibility.update \
  --repository ../RotorHazard --check
```

Without `--refresh`, the updater uses only the committed release pins and
`git show`. `--check` exits nonzero when regenerated data differs and never
writes output. This can be used when reviewing an RHFest release without
depending on the current upstream branch or GitHub availability.

## Discover new official releases

Fetch new RotorHazard objects into the source checkout, then explicitly refresh:

```bash
git -C ../RotorHazard fetch origin --tags
uv run python -m rhfest.compatibility.update \
  --repository ../RotorHazard --refresh
```

Refresh paginates official GitHub releases and resolves their tags against the
official remote, including annotated-tag peeling. Drafts, prereleases, and
non-semantic historical tags are outside this catalog. `GH_TOKEN` or
`GITHUB_TOKEN` may provide authentication; neither is needed for offline checks.

Generation must finish for every selected source before atomically replacing
the existing catalog. Network errors, missing commits, malformed versions,
unsupported constructors/inheritance, or changed source layout leave the
previous catalog intact. Fetch the missing source or extend the extractor and
its tests, then rerun the update; do not delete failed releases to hide gaps.

Review new definitions, source provenance, and API major coverage before
committing the generated diff. Run Ruff, pytest, and the offline reproduction
check. Updating this data and releasing a new RHFest version is intentional:
the same RHFest version should produce the same result tomorrow.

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

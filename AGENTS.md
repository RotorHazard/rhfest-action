# RHFest

RHFest is a Python CLI used by a native composite GitHub Action and a standard Python pre-commit hook. Both integrations install the package from their selected source ref. The Action uses uv, its own lockfile and a temporary environment; pre-commit uses pip and an isolated environment with an available Python 3.12+ interpreter. The hook resolves dependencies from pyproject.toml without consuming uv.lock. Keep release preparation explicit and simple; the publish workflow builds the version already recorded in the source.

## Release preparation

The next release containing the native integrations and removal of the Action's `target` input must be v4.0.0. The Python pre-commit hook also changes the local runtime prerequisite from Docker to Python 3.12+. Keep historical v3 release refs and moving v3 Action tags on the Docker-based implementation; do not publish these changes as v3.x. Include the migration instructions from the changelog in the release notes.

For a release `X.Y.Z`, update these files together in the release PR, before creating the release tag:

1. Run `uv version --no-sync X.Y.Z` to update `[project].version` in `pyproject.toml` and the project version in `uv.lock`. Use the real release version, without a leading `v`.
2. Finalize the user-facing changes in `CHANGELOG.md` under the new version and release date. Update the comparison links at the bottom, including the `Unreleased` baseline. Preserve historical release entries and version references.

Check that the package version, lockfile version, changelog version and intended GitHub release tag (`vX.Y.Z`) agree. The integration files need no per-release changes: the Action installs its selected source with the frozen lockfile, and the hook uses `language: python` with `entry: rhfest`. Do not replace source-pinned execution with the latest package from PyPI, or introduce a separate version constant, runtime version lookup or release-time version override.

## Release checks

Run the existing checks:

```bash
uv run --group dev pytest
uv run --group dev pre-commit run --all-files
uv run --group dev pre-commit validate-manifest .pre-commit-hooks.yaml
uv build --no-sources
uv run rhfest --version
docker build -t rhfest-release-check .
docker run --rm rhfest-release-check --version
```

Install the wheel and sdist separately in fresh environments outside the source checkout. Verify `rhfest --version`, `python -m rhfest.core --version`, successful and failing plugin validation, and loading the bundled RHAPI catalog. Both artifacts, the local CLI and the locally built image must report `vX.Y.Z`. The Action and hook install the selected source, so they can also validate prepared changes before publication.

## Publication

Publish the GitHub release as `vX.Y.Z` from the commit containing all release preparation changes, using the existing release branch and PR process. Release Drafter supplies the draft release notes.

The existing `Release` workflow (`.github/workflows/publish.yaml`) runs on `release: published`. Its PyPI job verifies that the release tag is exactly `v` followed by the package version, builds the wheel and sdist, verifies the installed wheel and bundled catalog, and publishes through Trusted Publishing. Use canonical package versions in release tags, including prereleases (for example `v3.4.0rc1`). Do not rewrite the version during publication.

PyPI setup is a one-time account-side step. The distribution and console command are both named `rhfest`. Register a pending Trusted Publisher at https://pypi.org/manage/account/publishing/ with these fields:

- PyPI project name: `rhfest`
- GitHub owner: `RotorHazard`
- Repository: `rhfest-action`
- Workflow filename: `publish.yaml`
- Environment: `release`

Create the matching GitHub environment `release` before the first publication. The workflow uses OIDC with job-level `id-token: write`; no PyPI API token is needed. A pending publisher does not reserve the project name. After the first successful upload, confirm the project belongs to the intended PyPI maintainer/account.

The same workflow independently builds the Docker image using the package version in the tagged source and publishes it to GHCR. For stable releases it also updates the moving image and Action tags, such as `v3` and `v3.4`.

Verify both publication jobs succeed. Run `uvx --python 3.12 rhfest@X.Y.Z --version` and `docker run --rm ghcr.io/rotorhazard/rhfest-action:vX.Y.Z --version` to confirm the published versions before considering the release complete. If one publication job fails, retry that failed job rather than rerunning a successful immutable PyPI upload.

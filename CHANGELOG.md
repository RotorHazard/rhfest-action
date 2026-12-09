# Changelog

This changelog highlights user-facing changes in RHFest. The complete list of merged pull requests remains available in the corresponding GitHub release.

## Unreleased

### RHAPI compatibility

- Add per-member, per-snapshot definition spans and commit-pinned source links to RH003/RH004 evidence, including separate alias assignment and canonical definition references. Preserve semantic grouping and schema-3 compatibility while keeping lifecycle notices distinct.

- Preserve independent RH004 minimum checks and add advisory signature checks for named official stable releases at or above the minimum in the same API major. Group equivalent failures without claiming entire API versions are incompatible or inferring removals from absence.
- RH005 now gives evidence-backed modernization advice for the latest applicable bundled stable release. Deprecated-but-present and documented removal remain distinct; keeping legacy support and the declared minimum remains a developer decision.

- Share one cached source-provenance analysis per file and validation context across RH003, RH004 and RH005, preserving independent rule selection, guard semantics and diagnostic ordering.

- Resolve explicit public root method aliases such as `rhapi.__` to their canonical targets, preserving snapshot availability and bound signatures. Keep missing, cyclic or dynamic aliases unresolved; retain schema 3 with optional `alias_of` metadata.

- Extract signatures through the verified upstream `callWithDatabaseWrapper` implementation, preserving method binding and argument categories. Regenerate the bundled catalog from the existing snapshot pins; changed or unknown decorators remain unresolved.

- Resolve every covered stable snapshot sharing an RHAPI version, distinguishing present, absent and unknown members. RH003 reports release-specific availability differences without inventing a higher API minimum or removal notice.
- Require known signatures in every selected snapshot before RH004 reports an incompatible call; missing members and unknown signatures do not establish signature incompatibility.

### Breaking changes — planned for v4.0.0

- Runtime target selection has been removed entirely. Remove `with.target` from Action workflows, `--target` from CLI/pre-commit arguments, and unset `RHFEST_TARGET` (and legacy `INPUT_TARGET`) when upgrading. The CLI flag is rejected and old environment values are ignored; there is no replacement target setting or manifest field. RH003 checks minimum availability, RH004 preserves minimum diagnostics plus named stable-release advice, and RH005 advises from explicit lifecycle evidence in the latest applicable bundled stable release. These warnings do not require dropping legacy support or raising the manifest minimum.
- The native Python pre-commit hook requires an available Python 3.12+ interpreter instead of Docker. Install a supported interpreter before updating the hook ref; use `language_version` if pre-commit runs on an older Python.
- The native Action uses a Bash shell and uv on the runner. GitHub-hosted Ubuntu is the supported runner; custom runners must support this execution model.

Keep existing v3 release refs and moving v3 tags on the Docker-based implementation. Publish these integration changes as v4.0.0.

### Native GitHub Action

The GitHub Action now runs the Python package directly through uv instead of building a Docker image. The repository path and the `select` and `ignore` inputs remain unchanged. The Action provisions Python itself, uses the selected source ref and lockfile, and validates the caller's repository in a separate environment.

### Native pre-commit hook

The `rhfest` pre-commit hook now installs the Python package from the selected Git ref in pre-commit's isolated environment instead of building a Docker image. Python 3.12 or newer must be available. The repository URL, hook ID, stages, arguments and environment settings remain unchanged after updating the ref. Dependencies are resolved from `pyproject.toml`; pre-commit does not use `uv.lock`.

### Standalone package distribution

The minimum supported Python version is now 3.12. The Action provisions its own Python 3.15 runtime independently of the plugin's interpreter.

RHFest releases can now publish the `rhfest` package to PyPI through Trusted Publishing. The `rhfest` command can be run with uvx or installed with pipx, using Python 3.12 or newer. The existing GitHub Action and pre-commit hook continue to use their selected source ref.

### Consistent version reporting

The Action, pre-commit hook, local CLI and published Docker image now install the same Python package and report its package version. SHA-pinned Actions report the release version instead of using the commit hash as the version. The Action continues to run its selected source ref.

The package version is now part of normal release preparation alongside the changelog. Version detection no longer depends on the `RHFEST_VERSION` environment variable or Docker build argument.

The installed `rhfest` command also supports `--version`. Existing `python -m rhfest.core` invocations remain available.

## [3.3.0] - 2026-12-08

### Added

- Added `RH003` warnings when statically resolved public RHAPI members require a newer API than the plugin's declared `required_rhapi_version`.
- Added `RH004` warnings for call arguments that are incompatible with the known signatures at the declared API version, including newer parameters on existing methods.
- Added `RH005` warnings for explicitly deprecated members and support for reviewed removal notices. Checks use the declared minimum API by default, preserving legitimate support for older RotorHazard versions.
- Added explicit RotorHazard target selection for `RH005` through `--target`, `RHFEST_TARGET`, and the Action's `target` input.
- Added `RH006` warnings for resolved `time.sleep` and `gevent.sleep` calls directly inside statically registered LED effect handlers, with guidance to use `effect_delay`.
- Added a bundled RHAPI catalog covering official stable releases, prereleases, and pinned development snapshots. Validation remains offline and does not execute plugin or upstream source code.
- Added weekly draft PRs for reviewed catalog updates. Catalog changes are delivered with regular RHFest releases.

The new rules report warnings without failing validation and support the existing `select` and `ignore` controls. Dynamic or uncertain cases remain outside their documented analysis scope; passing these checks does not certify complete runtime compatibility.

## [3.2.3] - 2026-08-30

### Added

- Stable releases now publish moving major and minor Git tags, such as `v3` and `v3.2`, for users who prefer automatic compatible Action updates.

## [3.2.2] - 2026-08-29

### Fixed

- Plugin domains containing hyphens, leading or trailing underscores, or consecutive underscores are now rejected.

## [3.2.1] - 2026-08-29

### Fixed

- Dockerfile-based GitHub Actions now report the selected Action version instead of `dev`.

## [3.2.0] - 2026-08-29

### Added

- Added an official Docker-based pre-commit hook. Plugin authors can now pin an RHFest release in `.pre-commit-config.yaml` and run the same validation during commits, pushes, and manual checks.
- Added rule selection and suppression through `select` and `ignore` Action inputs, equivalent environment variables, and local command-line options.
- Added validation for the plugin entry point and its `initialize(rhapi)` function.
- Added detection of private RHAPI race-context access, including access through simple aliases.

### Changed

- The GitHub Action now builds RHFest from the Dockerfile included in the selected Action revision. This makes testing or returning to an older RHFest release independent of a separately moving container tag.
- Validation now reports stable rule codes and consistently formatted local and GitHub Actions diagnostics.

### Fixed

- Invalid manifest JSON is now reported as a regular RHFest diagnostic instead of ending validation with a Python traceback.

## [3.1.0] - 2026-07-11

### Added

- Added dedicated validation for the plugin domain in `manifest.json`.

## [3.0.1] - 2026-03-26

### Changed

- Updated the RHFest runtime and build validation to support Python 3.14.

## [3.0.0] - 2025-06-05

### Removed

- Removed `category` validation from RHFest. Plugin categories are now managed by the RotorHazard community-plugins repository.

## [2.1.2] - 2025-04-17

### Changed

- Refined the manifest validation patterns for more consistent validation of versioned values and identifiers.

## [2.1.1] - 2025-03-20

### Changed

- Improved the regular expressions used to validate manifest values.

## [2.1.0] - 2025-03-18

### Added

- RHFest now reports the exact version used for a validation run.

## [2.0.1] - 2025-03-13

### Changed

- Optional manifest fields may now explicitly contain `null` values.
- Improved the documented workflow for running RHFest locally with Docker.

## [2.0.0] - 2025-03-09

### Added

- Added support for additional optional manifest fields.

### Changed

- Renamed the `documentation` manifest field to `documentation_uri`.
- Manifest validation now accepts additional fields that RHFest does not know about, allowing plugins to adopt new RotorHazard metadata without waiting for an RHFest update.
- Updated category validation to use the community-plugins category source.

### Removed

- Removed validation for `codeowners`, `tags`, and `zip_release` from the manifest schema.

## [1.3.3] - 2025-03-03

### Fixed

- Improved Docker dependency installation so RHFest builds and runs more reliably.

## [1.3.2] - 2025-03-03

### Fixed

- Fixed repository volume mounting and automatic path detection across GitHub Actions and local Docker environments.

### Changed

- Migrated Docker dependency management to uv.

## [1.3.1] - 2025-03-03

### Fixed

- Corrected the Python base image and optimized dependency installation in the Docker image.

## [1.3.0] - 2025-03-03

### Added

- Added validation for the `category` field in `manifest.json`.

### Changed

- Updated project references from Dutch Drone Squad to RotorHazard.

## [1.2.1] - 2025-02-04

### Changed

- Improved how RHFest locates and performs plugin repository structure validation.

## [1.2.0] - 2025-01-30

### Added

- Added validation for the `zip_release` and `zip_filename` manifest fields.

## [1.1.2] - 2025-01-11

### Fixed

- Fixed repository base-path handling during validation.

## [1.1.1] - 2025-01-11

### Changed

- Improved validation logging and path reporting.

## [1.1.0] - 2025-01-11

### Added

- Added directory structure output to help diagnose manifest discovery problems.

## [1.0.1] - 2025-01-10

### Fixed

- Validation failures now return the correct process exit status to GitHub Actions.

## [1.0.0] - 2025-01-09

### Added

- Initial release of the RHFest GitHub Action with plugin repository structure and manifest validation.
- Added validation logging and GitHub Actions integration.

[Unreleased]: https://github.com/RotorHazard/rhfest-action/compare/v3.3.0...develop
[3.3.0]: https://github.com/RotorHazard/rhfest-action/compare/v3.2.3...v3.3.0
[3.2.3]: https://github.com/RotorHazard/rhfest-action/compare/v3.2.2...v3.2.3
[3.2.2]: https://github.com/RotorHazard/rhfest-action/compare/v3.2.1...v3.2.2
[3.2.1]: https://github.com/RotorHazard/rhfest-action/compare/v3.2.0...v3.2.1
[3.2.0]: https://github.com/RotorHazard/rhfest-action/compare/v3.1.0...v3.2.0
[3.1.0]: https://github.com/RotorHazard/rhfest-action/compare/v3.0.1...v3.1.0
[3.0.1]: https://github.com/RotorHazard/rhfest-action/compare/v3.0.0...v3.0.1
[3.0.0]: https://github.com/RotorHazard/rhfest-action/compare/v2.1.2...v3.0.0
[2.1.2]: https://github.com/RotorHazard/rhfest-action/compare/v2.1.1...v2.1.2
[2.1.1]: https://github.com/RotorHazard/rhfest-action/compare/v2.1.0...v2.1.1
[2.1.0]: https://github.com/RotorHazard/rhfest-action/compare/v2.0.1...v2.1.0
[2.0.1]: https://github.com/RotorHazard/rhfest-action/compare/v2.0.0...v2.0.1
[2.0.0]: https://github.com/RotorHazard/rhfest-action/compare/v1.3.3...v2.0.0
[1.3.3]: https://github.com/RotorHazard/rhfest-action/compare/v1.3.2...v1.3.3
[1.3.2]: https://github.com/RotorHazard/rhfest-action/compare/v1.3.1...v1.3.2
[1.3.1]: https://github.com/RotorHazard/rhfest-action/compare/v1.3.0...v1.3.1
[1.3.0]: https://github.com/RotorHazard/rhfest-action/compare/v1.2.1...v1.3.0
[1.2.1]: https://github.com/RotorHazard/rhfest-action/compare/v1.2.0...v1.2.1
[1.2.0]: https://github.com/RotorHazard/rhfest-action/compare/v1.1.2...v1.2.0
[1.1.2]: https://github.com/RotorHazard/rhfest-action/compare/v1.1.1...v1.1.2
[1.1.1]: https://github.com/RotorHazard/rhfest-action/compare/v1.1.0...v1.1.1
[1.1.0]: https://github.com/RotorHazard/rhfest-action/compare/v1.0.1...v1.1.0
[1.0.1]: https://github.com/RotorHazard/rhfest-action/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/RotorHazard/rhfest-action/releases/tag/v1.0.0

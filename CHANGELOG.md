# Changelog

This changelog highlights user-facing changes in RHFest. The complete list of merged pull requests remains available in the corresponding GitHub release.

## Unreleased

## [4.0.0] - 2026-12-09

### Breaking changes

- The pre-commit hook changes from Docker in v3.3.0 to a native Python hook.
  Install Python 3.12+ before updating the hook ref; Docker is no longer required.
- The GitHub Action changes from Docker in v3.3.0 to native execution through uv.
  GitHub-hosted Ubuntu is supported; custom runners need Bash and must support
  uv and its provisioned Python runtime.
- Runtime target selection from v3.3.0 is removed. Delete `with.target`,
  CLI/pre-commit `--target` arguments and `RHFEST_TARGET`/`INPUT_TARGET` settings.
  There is no replacement setting or manifest field.
- Docker images are no longer published starting with v4.0.0. Replace direct
  image usage with the pinned CLI, native Action or Python hook. Historical
  images and v3 release refs remain available.

When upgrading the hook ref, keep the same repository URL, hook ID, stages and
selector arguments. If needed, set `language_version: python3.12` to select an
installed supported interpreter. Existing v3 refs and moving v3 tags retain
the Docker implementation.

### Added

- Standalone `rhfest` CLI distribution through PyPI, runnable with uvx or pipx
  on Python 3.12+. The Action and hook install their selected Git ref.
- Consistent package-version reporting, including `rhfest --version`.

### RHAPI compatibility

- RH003 distinguishes member availability between releases sharing an API version.
- RH004 keeps minimum-API signature checks and adds advice for affected newer
  stable releases in the same reviewed API major, grouping equivalent failures.
- RH005 gives explicit deprecation/removal advice from the latest applicable
  bundled stable release. Absence alone does not establish removal.
- Better signature coverage for verified forwarding decorators and public method
  aliases, with precise commit-pinned definition links in RH003/RH004 evidence.

Compatibility warnings remain non-fatal and work offline. They do not rewrite
the declared minimum or require dropping legacy support.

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

[Unreleased]: https://github.com/RotorHazard/rhfest-action/compare/v4.0.0...develop
[4.0.0]: https://github.com/RotorHazard/rhfest-action/compare/v3.3.0...v4.0.0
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

# RHFest Action

A reusable GitHub Action that validates the repository structure and `manifest.json` files for RotorHazard plugins. Validation runs through a shared rule engine and reports stable rule codes in local output and **GitHub-friendly annotations**.

## 🛠️ Features

- ✅ Schema validation for keys in `manifest.json`
- ✅ Plugin repository structure validation
  - 📁 Presence of `custom_plugins` folder
  - 📁 Presence of single plugin domain folder
  - 📄 Presence of `manifest.json` file
  - 🔁 Plugin domain folder matches the `domain` in `manifest.json`
- ✅ RotorHazard-specific Python linting
  - 🔒 Detects private `_racecontext` access through RHAPI and simple aliases
  - 🌳 Uses reusable AST analysis instead of text matching
- 🚨 GitHub Action annotations for validation errors
- ⚠️ Warning diagnostics that do not fail validation
- 🪝 Native Python pre-commit hook
- 📋 Validates for example:
  - **domain** format (e.g., lowercase letters, numbers, underscores)
  - **version** [semver](https://semver.org) format (e.g., `X.Y.Z`)
  - **dependencies** using the [version specifiers](https://packaging.python.org/en/latest/specifications/version-specifiers/#id5) format (e.g., `==X.Y.Z`)
  - **documentation_uri** URL format

## 🚀 How to Use

Create a file `.github/workflows/validate.yml` in your plugin repository with the following content:

```yaml
name: Validate Plugin Manifest

on:
  push:
  pull_request:

jobs:
  validate:
    name: Run RHFest validation
    runs-on: ubuntu-latest
    steps:
      - name: Check out repository
        uses: actions/checkout@v7

      - name: Run RHFest validation
        uses: RotorHazard/rhfest-action@v3.2.2
```

Pinning a complete release tag keeps validation reproducible. Moving tags are
also available for users who prefer automatic compatible updates:

- `RotorHazard/rhfest-action@v3.2` follows patch releases within v3.2.
- `RotorHazard/rhfest-action@v3` follows minor and patch releases within v3.

Moving tags trade strict reproducibility for automatic updates.

RHFest reports its installed Python package version. The Action provisions Python
3.15 through uv and installs the source at the selected ref using its lockfile;
it does not require Docker or a PyPI release. The `select` and `ignore` inputs
stay the same. Validation uses a separate environment under the runner's temporary
directory and checks the caller's repository without syncing its Python
environment. uv's download cache is keyed on the Action's own lockfile.

The supported runner is GitHub-hosted Ubuntu. The pre-commit hook uses a
separate Python environment managed by pre-commit.

During release preparation, run `uv version --no-sync X.Y.Z` and include the
updated `pyproject.toml` and `uv.lock` with the changelog. Use the same version
for the release tag. Package metadata supplies the version for every
installation, including the published Docker image.

To adopt rule families incrementally or suppress a deliberate exception, pass
the corresponding Action inputs:

```yaml
      - name: Run selected RHFest validation
        uses: RotorHazard/rhfest-action@v3.2.2
        with:
          select: "STR,MAN,RH002"
          ignore: "MAN002"
```

## Standalone CLI

The Python package and installed command are both named `rhfest`. It requires
Python 3.12 or newer. After a release is published to PyPI,
replace `X.Y.Z` with that release version in these examples.

Run without a permanent installation using uv (which can provision Python):

```bash
uvx --python 3.12 rhfest@X.Y.Z
```

Or install using pipx and an available Python 3.12 interpreter:

```bash
pipx install --python python3.12 "rhfest==X.Y.Z"
rhfest --version
```

Run `rhfest` from the plugin repository root. The same selection flags,
environment settings and exit statuses apply to the CLI and integrations.

## Pre-commit

RHFest provides a standard Python pre-commit hook. Install Python 3.12 or newer
and run pre-commit with that interpreter; Docker is not required. Pre-commit
installs RHFest from the selected Git ref in its own isolated environment.

Replace `vX.Y.Z` below with a release containing the Python hook. Earlier
releases retain their Docker hook; update `rev` deliberately when migrating.
The repository URL, hook ID, stages and arguments stay the same:

```yaml
repos:
  - repo: https://github.com/RotorHazard/rhfest-action
    rev: vX.Y.Z
    hooks:
      - id: rhfest
```

If pre-commit runs on an older Python, install a supported interpreter and add
`language_version: python3.12` under `id: rhfest` (or choose another installed
Python 3.12+ version). See [pre-commit's interpreter selection](https://pre-commit.com/#overriding-language-version).
The hook's interpreter is independent of the Python version running RotorHazard.

The Git ref pins RHFest's source. Dependencies are resolved with pip from
`pyproject.toml` when pre-commit creates the environment; this does not use
`uv.lock` or freeze dependency versions. The environment is reused for later
runs. Existing selector arguments and `RHFEST_*` settings continue to apply.

## Test plugin locally

_Needs Docker installed_

RHFest is available as a [Docker image](https://github.com/RotorHazard/rhfest-action/pkgs/container/rhfest-action), which makes it easy to test locally without installing any dependencies. To test your RotorHazard plugin repository, you can use the following command:

```bash
docker run --rm -v "$(pwd)":/repo ghcr.io/rotorhazard/rhfest-action:v3.2.2
```

The moving `v3.2` and `v3` container tags are also available for users who
prefer automatic compatible updates.

Rule selection flags can be passed directly to the container:

```bash
docker run --rm -v "$(pwd)":/repo \
  ghcr.io/rotorhazard/rhfest-action:v3.2.2 \
  --select STR,MAN,RH002 --ignore MAN002
```

## Development

How to setup the development environment.

### Prerequisites

You need the following tools to get started:

- [uv] - A python virtual environment/package manager
- [Python] 3.12 or newer - The programming language

### Installation

1. Clone the repository
2. Install all dependencies with UV. This will create a virtual environment and install all dependencies

```bash
uv sync --group dev
```

3. Setup the pre-commit check, you must run this inside the virtual environment

```bash
uv run pre-commit install
```

4. Run the application

```bash
uv run rhfest
```

Use `--select` and `--ignore` with comma-separated exact codes or complete rule
families. Options may be repeated:

```bash
uv run python -m rhfest.core --select STR,MAN --select RH002 --ignore MAN002
```

Selectors are case-insensitive. `ignore` is applied after `select` and therefore
always takes precedence. Unknown codes, unknown families, partial codes, and
empty selectors are configuration errors with exit status `2`. When no selector
is configured, RHFest continues to run and report every registered rule.

`RHFEST_SELECT` and `RHFEST_IGNORE` provide the equivalent environment-based
configuration. The GitHub Action inputs use the same parser through
`INPUT_SELECT` and `INPUT_IGNORE`. Explicit CLI flags override their respective
environment value.

RHFest validates the current directory outside GitHub Actions and Docker. Set
`GITHUB_WORKSPACE` to validate another path using the same discovery behavior as
the action. A run exits with status `1` when it contains one or more error
diagnostics; warnings alone exit with status `0`.

Use `uv run rhfest --version` to inspect the installed version. Docker users can
run `docker run --rm ghcr.io/rotorhazard/rhfest-action:v3 --version`.

### Run tests

```bash
uv run --group dev pytest
```

The test suite covers the rule engine, repository and Python-source discovery,
manifest schema, RHAPI provenance, reporting, and exit status. CI runs it on all
supported Python versions.

## Rule engine

Every finding is represented as data with a stable code, severity, message,
family, and optional repository-relative path, one-based line, and one-based
column. Rules return these diagnostics without writing logs themselves. The
engine sorts registered rules by phase, order, and code, executes applicable
rules, and passes the collected result to one reporter.

The rule families are:

- `STRxxx` — repository and plugin structure
- `MANxxx` — `manifest.json` loading and validation
- `RHxxx` — RotorHazard-specific Python source analysis

See the [rule catalog](docs/rules.md) for the stable code mapping, detailed rule
behavior, diagnostic formats, analysis limits, and instructions for adding a rule.

### Minimum RHAPI requirements

`RH003` warns when a statically established public RHAPI member was introduced
after the plugin's declared `required_rhapi_version`. It uses a catalog bundled
with each RHFest release, covering official stable releases, prereleases, and pinned
development snapshots, and never downloads or
executes upstream code during validation. Warnings do not fail existing builds;
`--ignore RH003` suppresses them through the normal rule-selection controls.
When releases sharing the declared API differ in member availability, RH003
lists the covered snapshots where the member is present and absent. It does
not invent a higher API minimum for those differences.

The first version handles direct member paths and simple local aliases.
Recognized feature/version guards and `AttributeError` fallback paths are
excluded conservatively. Dynamic access, arbitrary call results, object fields,
closures, unknown API versions, and unreviewed API majors are not proof of
compatibility. RHFest does not rewrite the manifest or certify that a plugin
works at runtime. See [catalog maintenance](docs/rhapi-catalog.md) for coverage,
source provenance, reproducible updates, weekly draft PRs, and the follow-up rules.

`RH004` checks statically resolved calls against the declared minimum API and
covered official stable releases at or above that minimum in the same reviewed
API major. It distinguishes minimum incompatibility from observed risks in named
releases, including patch releases sharing an API version. A compatible newer
release does not cancel a minimum finding; a valid minimum does not prove the
call works in every later release. Equivalent failures are grouped into one
warning per call and reason, with the affected snapshots and source evidence.
Availability and signature evidence links directly to the member's definition
lines in the pinned upstream commit; aliases also link their canonical definition.

`RH005` gives modernization advice from explicit upstream deprecation/removal
evidence in the latest bundled stable release of the applicable API major,
provided that release is at or above the declared API minimum. Deprecated members
are still present; removal and replacement advice require official evidence.
Absence alone proves neither. This advice does not require dropping legacy
support or raising `required_rhapi_version`.

Both rules use the bundled catalog offline. They do not execute upstream code,
inspect an installed RotorHazard runtime or claim complete runtime compatibility.
Unknown signatures, absent members, unresolved calls and recognized compatibility
fallbacks do not produce speculative signature findings. Prerelease/development
snapshots do not generate forward-looking advice. Verified forwarding wrappers
and public method aliases such as `rhapi.__` retain their known call shapes.
Warnings remain non-fatal and can be filtered with normal `select`/`ignore` rules:

```bash
uv run python -m rhfest.core --select RH003,RH004,RH005
```

See the [compatibility rules](docs/rules.md#rh004--api-call-signature-compatibility)
and [catalog coverage](docs/rhapi-catalog.md) for limits and reproducible updates.
For v4.0.0 migration, remove the old runtime-selection flag and environment
setting described in the [changelog](CHANGELOG.md); no replacement target setting
or manifest field is needed.

### LED effect delays

`RH006` warns about resolved `time.sleep` and `gevent.sleep` calls directly in
statically registered LED effect handlers. It follows the documented
`Evt.LED_INITIALIZE` / `register_fn` / `LEDEffect` chain and recommends
`effect_delay(milliseconds, args)` without an automatic rewrite. Simple import
aliases and literal effect lists are supported; factory results, imported
handlers, and indirect helper calls remain outside the initial scope.
Warnings do not fail validation, and `--ignore RH006` suppresses them. The rule
uses cached source ASTs and works offline without catalog changes. See the
[RH006 rule](docs/rules.md#rh006--delay-calls-in-registered-led-effect-handlers)
for supported patterns and analysis limits.

### Run pre-commit checks

As this repository uses the [pre-commit][pre-commit] framework, all changes
are linted and tested with each commit. You can run all checks and tests
manually, using the following command:

```bash
uv run pre-commit run --all-files
```

To manual run only on the staged files, use the following command:

```bash
uv run pre-commit run
```

### Test Docker image

To build the Docker image locally, run the following command:

```bash
docker build -t rhfest-action:latest .
```

To run the Docker image, use the following command:

```bash
docker run --rm -v "$(pwd)":/repo rhfest-action:latest
```

## 🌟 Credits

This project was inspired by:

- Manifest validation in [HACS](https://hacs.xyz/)
- Manifest validation (Hassfest) in [Home Assistant](https://www.home-assistant.io/)

## License

Distributed under the **MIT** License. See [`LICENSE`](LICENSE) for more information.

<!-- LINK -->
[uv]: https://docs.astral.sh/uv/
[Python]: https://www.python.org/
[pre-commit]: https://pre-commit.com/

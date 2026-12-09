# RHFest

RHFest validates RotorHazard plugin structure, `manifest.json` and Python source.
Run it as a GitHub Action, a pre-commit hook or a standalone CLI. Errors fail
validation; advisory warnings help you review RHAPI compatibility and LED effects.

## GitHub Action

Add `.github/workflows/validate.yml` to your plugin repository:

```yaml
name: Validate plugin
on:
  push:
  pull_request:

jobs:
  validate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: RotorHazard/rhfest-action@vX.Y.Z
```

Replace `vX.Y.Z` with a published release tag. The native integrations documented
here will first ship in **v4.0.0**; v3 releases use Docker. See the
[migration notes](CHANGELOG.md#unreleased) before upgrading.

The native Action supports GitHub-hosted Ubuntu and provisions Python through
uv. It installs RHFest from the selected ref and lockfile in an isolated
environment. Pin a full release tag or commit for reproducible checks; moving
major and minor tags opt into automatic updates.

## Local CLI

Python 3.12+ is required. From your plugin repository root, run a published
version with [uv](https://docs.astral.sh/uv/):

```bash
uvx --python 3.12 rhfest@X.Y.Z
```

For a permanent installation with pipx:

```bash
pipx install --python python3.12 'rhfest==X.Y.Z'
rhfest
rhfest --version
```

Replace `X.Y.Z` with a version published to PyPI. The CLI validates the current
directory; `GITHUB_WORKSPACE` can point it at another repository.

New Docker images stop with v4.0.0. Historical v3 images and release refs remain
available. Replace direct image invocations with the pinned CLI above or the
native Action/hook, and run from the plugin repository root. See the
[consumer migration tracker](https://github.com/RotorHazard/rhfest-action/issues/403).

## Pre-commit

Add this to `.pre-commit-config.yaml`, choosing a published release containing
the native Python hook (v4.0.0 or later):

```yaml
repos:
  - repo: https://github.com/RotorHazard/rhfest-action
    rev: vX.Y.Z
    hooks:
      - id: rhfest
```

An installed Python 3.12+ interpreter is required. If pre-commit uses an older
Python, add `language_version: python3.12` under the hook, or select another
installed supported version. This interpreter is independent of RotorHazard's.

Pre-commit installs the selected source ref in its own environment, resolving
dependencies from `pyproject.toml` rather than `uv.lock`.

## Choose checks

Use exact rule codes or complete families (`STR`, `MAN`, `RH`):

```bash
rhfest --select STR,MAN,RH002 --ignore MAN002
```

For the Action, use equivalent inputs:

```yaml
      - uses: RotorHazard/rhfest-action@vX.Y.Z
        with:
          select: STR,MAN,RH002
          ignore: MAN002
```

Pre-commit accepts the same flags through `args`. `RHFEST_SELECT` and
`RHFEST_IGNORE` also configure selection; explicit CLI flags override their
respective environment value. Selectors are case-insensitive, may be repeated,
and `ignore` takes precedence. All rules are reported by default.

| Exit status | Meaning |
| --- | --- |
| `0` | No errors; warnings may be present |
| `1` | Validation errors |
| `2` | Invalid configuration, including unknown or empty selectors |

## Checks

| Rules | What they check |
| --- | --- |
| `STR001`–`STR004` | Plugin layout and entry-point file |
| `MAN000`–`MAN002` | Manifest parsing, schema and domain |
| `RH000`–`RH002` | Python parsing, private RHAPI access and `initialize(rhapi)` |
| `RH003` | Minimum RHAPI member availability |
| `RH004` | Call signatures at the minimum API and in covered newer stable releases |
| `RH005` | Explicit upstream deprecation/removal evidence in the latest applicable stable release |
| `RH006` | Sleep calls in registered LED effect handlers |

RH003–RH006 are warnings. Compatibility checks use a bundled catalog offline
and do not execute plugin or upstream code. They cover statically established
patterns; passing validation does not certify runtime compatibility. They never
rewrite your manifest or require you to drop legacy support.

See the [rule reference](docs/rules.md) for behavior and analysis limits, and
[catalog maintenance](docs/rhapi-catalog.md) for coverage and updates.

## Development

```bash
uv sync --group dev
uv run pre-commit install
uv run --group dev pytest
uv run --group dev pre-commit run --all-files
```

Run the working copy with `uv run rhfest`. For contribution details, see
[adding a rule](docs/rules.md#adding-a-rule), [catalog maintenance](docs/rhapi-catalog.md)
and the [release procedure](AGENTS.md#release-preparation).

## Credits and license

Inspired by [HACS](https://hacs.xyz/) and Home Assistant's
[Hassfest](https://www.home-assistant.io/). Distributed under the
[MIT License](LICENSE).

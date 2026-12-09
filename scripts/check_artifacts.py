"""Check wheel and sdist installs outside the checkout using the active Python."""

# ruff: noqa: INP001

import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path


def main() -> None:
    """Install both distributions and exercise their public entry points."""
    root = Path(__file__).resolve().parents[1]
    version = tomllib.loads((root / "pyproject.toml").read_text())["project"]["version"]
    uv = shutil.which("uv")
    if uv is None:
        raise RuntimeError("uv must be available to check distributions")
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("GITHUB_", "RHFEST_", "INPUT_"))
        and key not in {"PYTHONPATH", "VIRTUAL_ENV"}
    }
    env["NO_COLOR"] = "1"

    def run(command: list[str], cwd: Path, expected: int = 0) -> str:
        result = subprocess.run(  # noqa: S603
            command, cwd=cwd, env=env, capture_output=True, text=True, check=False
        )
        if result.returncode != expected:
            message = (
                f"{command} exited {result.returncode}, expected {expected}:\n"
                f"{result.stdout}\n{result.stderr}"
            )
            raise RuntimeError(message)
        return result.stdout

    def require(condition: bool, message: str) -> None:  # noqa: FBT001
        if not condition:
            raise RuntimeError(message)

    with tempfile.TemporaryDirectory(prefix="rhfest-artifacts-") as temporary:
        work = Path(temporary)
        plugin = work / "plugin repository" / "custom_plugins" / "example"
        plugin.mkdir(parents=True)
        (plugin / "__init__.py").write_text("def initialize(rhapi):\n    pass\n")
        manifest = {
            "domain": "example",
            "name": "Example",
            "description": "Installed distribution check",
            "required_rhapi_version": "1.2",
            "version": "1.0.0",
        }
        for suffix in ("py3-none-any.whl", "tar.gz"):
            artifact = root / "dist" / f"rhfest-{version}-{suffix}"
            if suffix == "tar.gz":
                artifact = root / "dist" / f"rhfest-{version}.{suffix}"
            require(artifact.is_file(), f"Missing distribution: {artifact}")
            environment = work / suffix
            run([uv, "venv", "--python", sys.executable, str(environment)], work)
            python = str(environment / "bin" / "python")
            cli = str(environment / "bin" / "rhfest")
            run([uv, "pip", "install", "--python", python, str(artifact)], work)
            probe = run(
                [
                    python,
                    "-I",
                    "-c",
                    (
                        "import json, rhfest; from importlib.metadata import version; "
                        "from rhfest.compatibility.catalog import load_catalog; "
                        "print(json.dumps([version('rhfest'), rhfest.__file__, "
                        "len(load_catalog()['snapshots'])]))"
                    ),
                ],
                work,
            )
            installed_version, location, snapshots = json.loads(probe)
            require(installed_version == version, "Incorrect installed version")
            require(
                not Path(location).resolve().is_relative_to(root),
                "Imported source checkout instead of installed package",
            )
            require(snapshots > 0, "Bundled catalog has no snapshots")
            for command in ([cli], [python, "-I", "-m", "rhfest.core"]):
                require(
                    run([*command, "--version"], work) == f"RHFest v{version}\n",
                    "Incorrect entry-point version",
                )
                for domain, expected in (("example", 0), ("other", 1)):
                    manifest["domain"] = domain
                    (plugin / "manifest.json").write_text(json.dumps(manifest))
                    output = run(command, plugin.parents[1], expected)
                    require(
                        "All checks passed!" in output
                        if expected == 0
                        else "MAN002" in output,
                        "Unexpected plugin validation output",
                    )
                run([*command, "--ignore", "MAN002"], plugin.parents[1])
            print(f"{artifact.name}: version, catalog and CLI checks passed")  # noqa: T201


if __name__ == "__main__":
    main()

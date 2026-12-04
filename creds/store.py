"""The config file and the env files that hold the secrets."""

from __future__ import annotations

import os
import tempfile
import tomllib
from pathlib import Path
from typing import Any

import click


def config_path() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "creds" / "config.toml"


def config() -> dict[str, Any]:
    try:
        return tomllib.loads(config_path().read_text())
    except FileNotFoundError as e:
        msg = f"{config_path()} is missing; the README shows what goes in it."
        raise click.ClickException(msg) from e
    except tomllib.TOMLDecodeError as e:
        msg = f"{config_path()} is not valid TOML: {e}"
        raise click.ClickException(msg) from e


def path(entry: str) -> Path:
    """An entry's env file: in `dir`, unless the config's [files] table names another place for it."""
    cfg = config()
    return Path(cfg.get("files", {}).get(entry) or Path(cfg["dir"]) / f"{entry}.env").expanduser()


def read(service: str) -> dict[str, str]:
    """The KEY=VALUE lines of a service's env file; empty when there is no file."""
    try:
        lines = path(service).read_text().splitlines()
    except FileNotFoundError:
        return {}
    return dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))


def write(service: str, values: dict[str, str]) -> Path:
    """Replace a service's env file in one step; only the owner can read it."""
    target = path(service)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.")  # mode 600, a name of its own
    with os.fdopen(fd, "w") as f:
        f.writelines(f"{key}={value}\n" for key, value in values.items())
        f.flush()
        os.fsync(fd)
    Path(tmp).replace(target)
    return target

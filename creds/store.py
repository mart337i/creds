"""The config file and the env files that hold the secrets."""

from __future__ import annotations

import os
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


def path(service: str) -> Path:
    return Path(config()["dir"]).expanduser() / f"{service}.env"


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
    tmp = target.with_name(f".{target.name}.tmp")
    tmp.unlink(missing_ok=True)
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        f.writelines(f"{key}={value}\n" for key, value in values.items())
    tmp.replace(target)
    return target

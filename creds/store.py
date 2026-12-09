"""The config file and the env files that hold the secrets."""

from __future__ import annotations

import os
import stat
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
    try:
        place = cfg.get("files", {}).get(entry)
        target = Path(place).expanduser() if place else Path(cfg["dir"]).expanduser() / f"{entry}.env"
    except (AttributeError, TypeError) as e:
        msg = f"In {config_path()}, [files] must map entry names to paths."
        raise click.ClickException(msg) from e
    if not target.is_absolute():  # a relative one would land in whatever folder you are in
        msg = f"In {config_path()}, the path for {entry} must be absolute or start with ~: {target}"
        raise click.ClickException(msg)
    return target


def _parse(target: Path) -> dict[str, str]:
    lines = target.read_text().splitlines() if target.is_file() else []
    return dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))


def read(entry: str) -> dict[str, str]:
    """The KEY=VALUE lines of an entry's env file; empty when there is no file."""
    return read_file(path(entry))


def read_file(target: Path) -> dict[str, str]:
    """Read a private env file without executing it."""
    try:
        st = target.lstat()
    except FileNotFoundError:
        return {}
    if not stat.S_ISREG(st.st_mode) or st.st_mode & 0o077:
        msg = f"{target} must be a regular file that only you can read. Fix it with: chmod 600 {target}"
        raise click.ClickException(msg)
    return _parse(target)


def write(entry: str, values: dict[str, str]) -> Path:
    """Set these keys in an entry's env file, keeping its other keys, in one step; only the owner can read it."""
    target = path(entry)
    values = {**_parse(target), **values}  # also from a file with a wrong mode: the new file repairs it
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.")  # mode 600, a name of its own
    with os.fdopen(fd, "w") as f:
        f.writelines(f"{key}={value}\n" for key, value in values.items())
        f.flush()
        os.fsync(fd)
    Path(tmp).replace(target)
    return target

"""AWS SSO login and the CodeArtifact token, both through the aws CLI."""

from __future__ import annotations

import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import click

from creds import store

TOKEN_LIFETIME = timedelta(hours=12)  # CodeArtifact's default


def _aws() -> str:
    """The aws CLI; a systemd timer's PATH often lacks the folder it is in."""
    candidates = [Path.home() / ".local/bin/aws", Path("/usr/local/bin/aws")]
    if found := shutil.which("aws") or next((str(p) for p in candidates if p.exists()), None):
        return found
    msg = "The aws CLI was not found on PATH, in ~/.local/bin or in /usr/local/bin."
    raise click.ClickException(msg)


def login(cfg: dict[str, Any]) -> int:
    """Start the SSO login; the aws CLI prints a URL and a code, so it also works over SSH."""
    return subprocess.run([_aws(), "sso", "login", "--no-browser", "--profile", cfg["profile"]], check=False).returncode  # noqa: S603


def sso_valid(cfg: dict[str, Any]) -> bool:
    """Ask AWS; the cached token's own expiry is no guide, because the aws CLI renews that token."""
    argv = [_aws(), "sts", "get-caller-identity", "--profile", cfg["profile"]]
    return subprocess.run(argv, check=False, capture_output=True).returncode == 0  # noqa: S603


def refresh_token(cfg: dict[str, Any]) -> Path:
    """Fetch a CodeArtifact token and save it as CODEARTIFACT_AUTH_TOKEN; the old file stays on failure."""
    argv = [_aws(), "codeartifact", "get-authorization-token", "--query", "authorizationToken", "--output", "text"]
    for option in ("domain", "owner", "region", "profile"):
        argv += [f"--{'domain-owner' if option == 'owner' else option}", cfg[option]]
    result = subprocess.run(argv, check=False, capture_output=True, text=True)  # noqa: S603
    token = result.stdout.strip()
    if result.returncode or not token:
        why = (result.stderr or "").strip() or "the aws CLI gave an empty answer"
        msg = f"No CodeArtifact token: {why}\nIf the SSO login has expired, run `creds login`."
        raise click.ClickException(msg)
    return store.write("codeartifact", {"CODEARTIFACT_AUTH_TOKEN": token})


def token_expiry() -> datetime | None:
    """When the saved CodeArtifact token ends, from the file's time; None when there is no file."""
    try:
        written = store.path("codeartifact").stat().st_mtime
    except FileNotFoundError:
        return None
    return datetime.fromtimestamp(written).astimezone() + TOKEN_LIFETIME

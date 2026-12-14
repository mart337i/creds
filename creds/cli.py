"""creds: log in to, refresh and check your credentials."""

from __future__ import annotations

import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import click

from creds import atlassian, aws, store

SERVICES = ["aws", "codeartifact", "docker", *atlassian.SERVICES]
# `creds create`: a type -> the keys it asks for, each after the entry's name (github -> GITHUB_API_KEY)
TYPES = {"api": ("API_KEY",), "login": ("USERNAME", "PASSWORD")}


@click.group()
def cli() -> None:
    """Log in to, refresh and check your credentials."""


@cli.command()
@click.argument("service", required=False)
def login(service: str | None) -> None:
    """Log in to SERVICE; without one, to AWS SSO and then CodeArtifact.

    SERVICE is aws, codeartifact, docker, bitbucket or jira. For a second Bitbucket or Jira token,
    add a name of your own: bitbucket-deploy.
    """
    if service == "docker":
        _login_docker()
        return
    if service and atlassian.service(service):
        atlassian.login(service)
        return
    if service not in (None, "aws", "codeartifact"):
        msg = f"{service!r} is not one of {', '.join(SERVICES)}, nor one of those with a -name."
        raise click.BadParameter(msg)
    cfg = store.config()
    if service != "codeartifact" and (code := aws.login(cfg["aws"])):
        sys.exit(code)
    if service != "aws":
        click.echo(f"CodeArtifact token saved to {aws.refresh_token(cfg['codeartifact'])}")


def _login_docker() -> None:
    target = Path.home() / ".config/esoft/docker.env"
    values = store.read_file(target)
    username, token = (values.get(key, "").strip() for key in ("username", "token"))
    if not username or not token:
        msg = f"{target} must contain nonempty username and token entries."
        raise click.ClickException(msg)
    try:
        result = subprocess.run(  # noqa: S603
            ["docker", "login", "--username", username, "--password-stdin"],  # noqa: S607
            input=token + "\n", text=True, capture_output=True, check=False,
        )
    except FileNotFoundError as e:
        msg = "Docker CLI was not found on PATH."
        raise click.ClickException(msg) from e
    if result.returncode:
        msg = f"Docker Hub login failed (exit {result.returncode}). Check the token and Docker credential store."
        raise click.ClickException(msg)
    click.echo("Logged in to Docker Hub.")


@cli.command()
@click.argument("name")
@click.option("--type", "kind", type=click.Choice([*TYPES, "custom"]), help="Asked for when left out.")
def create(name: str, kind: str | None) -> None:
    """Save a secret of your own as NAME.env: an API key, a user name and password, or keys you name.

    Run it again with the same NAME to add or replace keys; the file's other keys stay.
    For a bitbucket or jira entry this is `creds login NAME`.
    """
    if not re.fullmatch(r"[A-Za-z]\w*(-\w+)*", name, re.ASCII):  # its keys start with the name
        msg = f"{name!r} must be plain words, with - between them, and start with a letter."
        raise click.BadParameter(msg)
    if atlassian.service(name.lower()):
        atlassian.login(name.lower())
        return
    if name.lower() in SERVICES:
        msg = f"{name!r} is a service of its own; use `creds login {name.lower()}`."
        raise click.BadParameter(msg)
    kind = kind or click.prompt("Type", type=click.Choice([*TYPES, "custom"]))
    values = {}
    prefix = name.upper().replace("-", "_")
    for suffix in TYPES.get(kind, ()):
        values[f"{prefix}_{suffix}"] = click.prompt(f"{prefix}_{suffix}", hide_input=suffix != "USERNAME").strip()
    while kind == "custom" and (key := click.prompt("Key (empty to finish)", default="", show_default=False).strip()):
        if not re.fullmatch(r"[A-Za-z_]\w*", key, re.ASCII):
            msg = f"{key!r} is not a variable name; nothing was saved."
            raise click.ClickException(msg)
        values[key] = click.prompt(key, hide_input=True).strip()
    if not values:
        msg = "No keys given; nothing was saved."
        raise click.ClickException(msg)
    click.echo(f"Saved {', '.join(values)} to {store.write(name, values)}")


@cli.command()
@click.argument("name")
def edit(name: str) -> None:
    """Change the values NAME.env holds, key by key; Enter keeps a value.

    For bitbucket and jira entries the new values are tested first, as `creds login` does; one with
    no file yet gets that login.
    """
    if not re.fullmatch(r"\w+(-\w+)*", name, re.ASCII) or name in ("aws", "codeartifact", "docker"):
        msg = f"{name!r} is not an entry `creds edit` can change."
        raise click.BadParameter(msg)
    if not (values := store.read(name)):
        if atlassian.service(name):  # nothing to edit yet: its login asks for everything
            atlassian.login(name)
            return
        msg = f"{store.path(name)} has no keys; make it with `creds create {name}`."
        raise click.ClickException(msg)
    for key, old in values.items():
        secret = key.upper().endswith(("KEY", "TOKEN", "PASSWORD", "SECRET"))
        ask = f"{key} (Enter keeps it)"
        new = click.prompt(ask, default="" if secret else old, hide_input=secret, show_default=not secret).strip()
        values[key] = (new.rstrip("/") if atlassian.service(name) else new) or old  # a URL as `creds login` saves it
    if atlassian.service(name) and (error := atlassian.check(name, values)):
        msg = f"{atlassian.service(name)} did not accept them ({error}); nothing was saved."
        raise click.ClickException(msg)
    click.echo(f"Saved to {store.write(name, values)}")


@cli.command()
def refresh() -> None:
    """Fetch a new CodeArtifact token without asking anything; for a timer."""
    aws.refresh_token(store.config()["codeartifact"])


def _until(expiry: datetime | None) -> str:
    if expiry is None:
        return "missing"
    if expiry < datetime.now().astimezone():
        return "expired"
    return f"valid until {expiry.astimezone():%Y-%m-%d %H:%M}"


@cli.command()
def status() -> None:
    """Show each service: valid, expired, missing or invalid; and each other env file: saved, with its key names."""
    cfg = store.config()
    rows = {"aws": "valid" if aws.sso_valid(cfg["aws"]) else "expired", "codeartifact": _until(aws.token_expiry())}
    for entry in atlassian.entries():
        values = store.read(entry)
        error = atlassian.check(entry, values) if values else "missing"
        rows[entry] = "valid" if error is None else error if error.startswith("missing") else f"invalid ({error})"
    others = {*cfg.get("files", {}), *(p.stem for p in Path(cfg["dir"]).expanduser().glob("?*.env"))}
    for entry in sorted(others - set(rows)):  # from `creds create`, or put there by hand; nothing can test them
        try:
            # a hand-made file can hold a line that is no variable: what stands before its = may be a secret
            keys = [key for key in store.read(entry) if re.fullmatch(r"[A-Za-z_]\w*", key, re.ASCII)]
            rows[entry] = f"saved ({', '.join(keys)})" if keys else "no keys"
        except click.ClickException:
            rows[entry] = "not private (chmod 600)"
    width = max(map(len, rows)) + 2
    for entry, state in rows.items():
        click.echo(f"{entry:<{width}}{state}")


def main() -> None:
    try:
        cli()
    except KeyError as e:
        sys.exit(f"Error: {store.config_path()} lacks the key {e}; the README shows what goes in it.")


if __name__ == "__main__":
    main()

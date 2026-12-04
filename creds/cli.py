"""creds: log in to, refresh and check your credentials."""

from __future__ import annotations

import sys
from datetime import datetime

import click

from creds import atlassian, aws, store

SERVICES = ["aws", "codeartifact", *atlassian.SERVICES]


@click.group()
def cli() -> None:
    """Log in to, refresh and check your credentials."""


@cli.command()
@click.argument("service", required=False, type=click.Choice(SERVICES))
def login(service: str | None) -> None:
    """Log in to SERVICE; without one, to AWS SSO and then CodeArtifact."""
    if service in atlassian.SERVICES:
        atlassian.login(service)
        return
    cfg = store.config()
    if service != "codeartifact" and (code := aws.login(cfg["aws"])):
        sys.exit(code)
    if service != "aws":
        click.echo(f"CodeArtifact token saved to {aws.refresh_token(cfg['codeartifact'])}")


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
    """Show each service: valid, expired, missing or invalid."""
    cfg = store.config()
    rows = {"aws": "valid" if aws.sso_valid(cfg["aws"]) else "expired", "codeartifact": _until(aws.token_expiry())}
    for service in atlassian.SERVICES:
        values = store.read(service)
        error = atlassian.check(service, values) if values else "missing"
        rows[service] = "valid" if error is None else error if error.startswith("missing") else f"invalid ({error})"
    for service, state in rows.items():
        click.echo(f"{service:<13}{state}")


def main() -> None:
    try:
        cli()
    except KeyError as e:
        sys.exit(f"Error: {store.config_path()} lacks the key {e}; the README shows what goes in it.")


if __name__ == "__main__":
    main()

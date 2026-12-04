"""Bitbucket and Jira: an email and an API token, tested with one read-only call before they are saved.

An entry is a service, or a service with a name of your own ("bitbucket-deploy") for a second token.
"""

from __future__ import annotations

import base64
import re
import urllib.error
import urllib.request
from pathlib import Path

import click

from creds import store

# service -> (the keys of its env file, the URL of the test call)
SERVICES = {
    "bitbucket": (
        ("BITBUCKET_WORKSPACE", "BITBUCKET_EMAIL", "BITBUCKET_API_TOKEN"),
        "https://api.bitbucket.org/2.0/repositories/{BITBUCKET_WORKSPACE}?pagelen=1",
    ),
    "jira": (("JIRA_URL", "JIRA_EMAIL", "JIRA_API_TOKEN"), "{JIRA_URL}/rest/api/3/myself"),
}


def service(entry: str) -> str | None:
    """The service an entry belongs to; None for another service or a name that is not plain words."""
    base = entry.split("-", 1)[0]
    return base if base in SERVICES and re.fullmatch(r"\w+(-\w+)*", entry, re.ASCII) else None


def entries() -> list[str]:
    """Each service, plus the named entries that have a file or a line in the config's [files] table."""
    cfg = store.config()
    named = {*cfg.get("files", {}), *(p.stem for p in Path(cfg["dir"]).expanduser().glob("*-*.env"))}
    return [*SERVICES, *sorted(entry for entry in named - set(SERVICES) if service(entry))]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would carry the token to another URL, so it counts as a refusal (HTTP 3xx)."""

    def redirect_request(self, *_args: object, **_kwargs: object) -> None:
        return None


def check(entry: str, values: dict[str, str]) -> str | None:
    """What is wrong with these values, or None when the service accepts them."""
    keys, url = SERVICES[service(entry)]
    if missing := [key for key in keys if not values.get(key)]:
        return f"missing {', '.join(missing)}"
    url = url.format(**values)
    if not url.startswith("https://"):
        return "the URL must start with https://"
    email, token = values[keys[1]], values[keys[2]]
    request = urllib.request.Request(url)  # noqa: S310 - https only, see above
    request.add_header("Authorization", "Basic " + base64.b64encode(f"{email}:{token}".encode()).decode())
    try:
        urllib.request.build_opener(_NoRedirect).open(request, timeout=10).close()
    except urllib.error.HTTPError as e:
        # 403: the login is right, but the token's scopes do not cover this call; such a token is still good.
        return None if e.code == 403 else f"HTTP {e.code}"  # noqa: PLR2004
    except OSError as e:
        return str(e)
    return None


def login(entry: str) -> None:
    """Ask for the values, test them, and save them only when the service accepts them."""
    keys, _ = SERVICES[service(entry)]
    saved = store.read(entry)
    values = {}
    for key in keys:
        secret = key.endswith("TOKEN")
        default = None if secret else saved.get(key)
        values[key] = click.prompt(key, default=default, hide_input=secret).strip().rstrip("/")
    if error := check(entry, values):
        msg = f"{service(entry)} did not accept them ({error}); nothing was saved."
        raise click.ClickException(msg)
    click.echo(f"Saved to {store.write(entry, values)}")

"""Bitbucket and Jira: an email and an API token, tested with one read-only call before they are saved."""

from __future__ import annotations

import base64
import urllib.error
import urllib.request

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


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would carry the token to another URL, so it counts as a refusal (HTTP 3xx)."""

    def redirect_request(self, *_args: object, **_kwargs: object) -> None:
        return None


def check(service: str, values: dict[str, str]) -> str | None:
    """What is wrong with these values, or None when the service accepts them."""
    keys, url = SERVICES[service]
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
        return f"HTTP {e.code}"
    except OSError as e:
        return str(e)
    return None


def login(service: str) -> None:
    """Ask for the values, test them, and save them only when the service accepts them."""
    keys, _ = SERVICES[service]
    saved = store.read(service)
    values = {}
    for key in keys:
        secret = key.endswith("TOKEN")
        default = None if secret else saved.get(key)
        values[key] = click.prompt(key, default=default, hide_input=secret).strip().rstrip("/")
    if error := check(service, values):
        msg = f"{service} did not accept them ({error}); nothing was saved."
        raise click.ClickException(msg)
    click.echo(f"Saved to {store.write(service, values)}")

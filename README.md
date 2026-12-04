# A CLI tool to refresh AWS SSO login only when it has expired.

### Install with `pipx`

```
pipx install auto-aws-sso
```

### Usage

```
auto-aws-sso --profile <profile> --session <session>
```

## How it works

It reads the profile's SSO token from `~/.aws/sso/cache`. If the token is missing or expired (or you pass `--force`), it runs `aws sso login --no-browser --profile <profile>`. The AWS CLI prints a URL and a code: open the URL in any browser, on any machine, and approve. No browser is started, so it works over SSH.

## Prerequisites

You need the `aws` CLI installed and in your `PATH`.

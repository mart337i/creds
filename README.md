# creds

One CLI to log in to, refresh and check the credentials you use every day: AWS SSO, the AWS
CodeArtifact token (for uv, pip and Docker builds), Bitbucket and Jira.

    creds status              # each service: valid, expired, missing or invalid
    creds login               # AWS SSO, then a new CodeArtifact token
    creds login docker        # Docker Hub only, with the token in ~/.config/esoft/docker.env
    creds login bitbucket     # asks for workspace, email and API token, tests them, saves them
    creds login jira          # asks for site URL, email and API token, tests them, saves them
    creds create github       # a secret of your own: asks for a type, then the values
    creds edit jira           # change an entry's values, key by key; Enter keeps a value
    creds refresh             # a new CodeArtifact token, asks nothing; for a timer

`creds login aws` runs `aws sso login --no-browser`. The AWS CLI prints a URL and a code: open the
URL in any browser, on any machine, and approve. No browser is started, so it works over SSH.

`creds login docker` needs the Docker CLI and a private `~/.config/esoft/docker.env` file
(`chmod 600 ~/.config/esoft/docker.env`). Use plain `username=...` and `token=...` lines.
The command passes the Docker Hub access token through stdin. It ignores `password` and `email`
and never prompts for them. Configure a Docker credential helper to avoid storing the login
in Docker's base64-encoded config file. Use `docker logout` to clear the local login.

## Install

Needs Python 3.11+, [uv](https://docs.astral.sh/uv/) and the `aws` CLI.

    uv tool install git+https://github.com/mart337i/creds.git

## Config

`~/.config/creds/config.toml` says where the secrets go and which AWS names to use:

    dir = "~/.config/secrets"

    [aws]
    profile = "dev"            # an SSO profile in ~/.aws/config

    [codeartifact]
    domain = "my-domain"
    owner = "123456789012"
    region = "eu-west-1"
    profile = "dev"

## Where the secrets are

Each service has one env file in `dir`, readable only by you (mode 600):

| File | Keys |
| --- | --- |
| `codeartifact.env` | `CODEARTIFACT_AUTH_TOKEN` |
| `bitbucket.env` | `BITBUCKET_WORKSPACE`, `BITBUCKET_EMAIL`, `BITBUCKET_API_TOKEN` |
| `jira.env` | `JIRA_URL`, `JIRA_EMAIL`, `JIRA_API_TOKEN` |

For a second token of the same service, add a name of your own to the service:
`creds login bitbucket-deploy` saves `bitbucket-deploy.env` with the same keys, and `creds status`
shows it as its own row. If a tool wants the file in a place of its own, say so in the config:

    [files]
    bitbucket-deploy = "~/.config/deploy/env"

## Secrets of your own

`creds create NAME` saves `NAME.env` in `dir`, for a secret no service above covers. It asks for a
type, or takes `--type`:

| Type | Keys, for `creds create my-db` |
| --- | --- |
| `api` | `MY_DB_API_KEY` |
| `login` | `MY_DB_USERNAME`, `MY_DB_PASSWORD` |
| `custom` | the key names you type, until an empty one |

Run it again with the same name to add or replace keys; the other keys stay. Nothing tests these
values. `creds status` shows every such file in `dir` as `saved`, with its key names and never a
value. To remove an entry, delete its file.

`creds edit NAME` asks for each key the file holds; Enter keeps the value. It shows the current
value of a key, except one whose name ends in KEY, TOKEN, PASSWORD or SECRET. A Bitbucket or Jira
entry is tested before it is saved, as with `creds login`. `creds create jira`, and `creds edit jira`
before there is a file, run `creds login jira`.

A login is tested with one read-only call. HTTP 403 counts as accepted: the email and token are
right, and the token's scopes just do not cover that call.

The files are plain text. A file is replaced in one step, so a symlink to it stays valid, and a
failed refresh or a refused login leaves the old file as it was. The AWS SSO token stays where
the AWS CLI keeps it, in `~/.aws/sso/cache`.

Forked from [nikhilbadyal/auto-aws-sso](https://github.com/nikhilbadyal/auto-aws-sso).

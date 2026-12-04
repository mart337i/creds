# ruff: noqa: S101
from __future__ import annotations

import os
import stat
import subprocess
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from click.testing import CliRunner

from creds import atlassian, aws, store
from creds.cli import cli

CONFIG = """
dir = "{dir}"
[aws]
profile = "dev"
[codeartifact]
domain = "d"
owner = "123"
region = "eu-west-1"
profile = "pkg"
"""
JIRA = {"JIRA_URL": "https://x.atlassian.net", "JIRA_EMAIL": "a@b.c", "JIRA_API_TOKEN": "t"}


def done(returncode: int, stdout: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], returncode, stdout=stdout)


class CredsTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.dir = self.home / "secrets"
        (self.home / ".config/creds").mkdir(parents=True)
        (self.home / ".config/creds/config.toml").write_text(CONFIG.format(dir=self.dir))
        env = patch.dict(os.environ, {"HOME": str(self.home), "XDG_CONFIG_HOME": str(self.home / ".config")})
        env.start()
        self.addCleanup(env.stop)

    def run_cli(self, *args: str, aws_result: subprocess.CompletedProcess[str] | None = None, **kwargs: str):  # noqa: ANN201
        with patch.object(aws.subprocess, "run", return_value=aws_result or done(0, "tok\n")) as run:
            result = CliRunner().invoke(cli, list(args), **kwargs)
        return result, [call.args[0][1:] for call in run.call_args_list]

    def test_login_aws_runs_sso_login_without_browser(self) -> None:
        result, calls = self.run_cli("login", "aws")
        assert calls == [["sso", "login", "--no-browser", "--profile", "dev"]]
        assert result.exit_code == 0

    def test_failed_sso_login_exits_with_aws_exit_code_and_fetches_no_token(self) -> None:
        result, calls = self.run_cli("login", aws_result=done(255))
        assert result.exit_code == 255  # noqa: PLR2004
        assert len(calls) == 1

    def test_refresh_saves_token_for_owner_only_and_keeps_symlinks_to_it(self) -> None:
        self.dir.mkdir()
        (self.dir / "codeartifact.env").write_text("CODEARTIFACT_AUTH_TOKEN=old\n")
        link = self.home / ".codeartifact.env"
        link.symlink_to(self.dir / "codeartifact.env")
        result, calls = self.run_cli("refresh")
        assert result.exit_code == 0
        assert calls[0][-8:] == ["--domain", "d", "--domain-owner", "123", "--region", "eu-west-1", "--profile", "pkg"]
        assert link.is_symlink()
        assert link.read_text() == "CODEARTIFACT_AUTH_TOKEN=tok\n"
        assert stat.S_IMODE((self.dir / "codeartifact.env").stat().st_mode) == 0o600  # noqa: PLR2004

    def test_refresh_without_token_fails_and_keeps_the_old_file(self) -> None:
        store.write("codeartifact", {"CODEARTIFACT_AUTH_TOKEN": "old"})
        result, _ = self.run_cli("refresh", aws_result=done(255))
        assert result.exit_code == 1
        assert "creds login" in result.output
        assert store.read("codeartifact") == {"CODEARTIFACT_AUTH_TOKEN": "old"}

    def test_status_shows_each_state(self) -> None:
        store.write("codeartifact", {"CODEARTIFACT_AUTH_TOKEN": "t"})
        store.write("jira", JIRA)
        error = urllib.error.HTTPError("u", 401, "Unauthorized", {}, None)  # type: ignore[arg-type]
        with patch.object(atlassian.urllib.request, "urlopen", side_effect=error):
            result, calls = self.run_cli("status", aws_result=done(255))
        rows = dict(line.split(None, 1) for line in result.output.splitlines())
        assert calls == [["sts", "get-caller-identity", "--profile", "dev"]]
        assert rows["aws"] == "expired"
        assert rows["codeartifact"].startswith("valid until ")
        assert rows["bitbucket"] == "missing"
        assert rows["jira"] == "invalid (HTTP 401)"

    def test_atlassian_login_saves_only_what_the_service_accepts(self) -> None:
        answers = "\n".join(JIRA.values()) + "\n"
        error = urllib.error.HTTPError("u", 401, "Unauthorized", {}, None)  # type: ignore[arg-type]
        with patch.object(atlassian.urllib.request, "urlopen", side_effect=error):
            result, _ = self.run_cli("login", "jira", input=answers)
        assert result.exit_code == 1
        assert store.read("jira") == {}
        with patch.object(atlassian.urllib.request, "urlopen") as urlopen:
            result, _ = self.run_cli("login", "jira", input=answers)
        assert result.exit_code == 0
        assert store.read("jira") == JIRA
        request = urlopen.call_args.args[0]
        assert request.full_url == "https://x.atlassian.net/rest/api/3/myself"
        assert request.get_header("Authorization") == "Basic YUBiLmM6dA=="  # a@b.c:t

    def test_check_refuses_a_url_without_https(self) -> None:
        with patch.object(atlassian.urllib.request, "urlopen") as urlopen:
            assert atlassian.check("jira", {**JIRA, "JIRA_URL": "http://x"}) == "the URL must start with https://"
        urlopen.assert_not_called()


if __name__ == "__main__":
    unittest.main()

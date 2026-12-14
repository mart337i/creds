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
JIRA = {"JIRA_URL": "https://x.atlassian.net", "JIRA_EMAIL": "a@b.c", "JIRA_API_TOKEN": "s3cr3t-value"}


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

    def test_login_runs_sso_login_then_fetches_the_token_and_does_not_print_it(self) -> None:
        result, calls = self.run_cli("login")
        assert [call[:2] for call in calls] == [["sso", "login"], ["codeartifact", "get-authorization-token"]]
        assert store.read("codeartifact") == {"CODEARTIFACT_AUTH_TOKEN": "tok"}
        assert "tok" not in result.output.replace("token", "")

    def test_login_codeartifact_skips_the_sso_login(self) -> None:
        _, calls = self.run_cli("login", "codeartifact")
        assert [call[0] for call in calls] == ["codeartifact"]

    def test_docker_login_passes_only_the_token_through_stdin(self) -> None:
        target = self.home / ".config/esoft/docker.env"
        target.parent.mkdir()
        target.write_text("username=test-user\npassword=unused\nemail=unused\ntoken=test-token\n")
        target.chmod(0o600)
        for code in (0, 1):
            with patch("creds.cli.subprocess.run", return_value=done(code, "test-token")) as run:
                result = CliRunner().invoke(cli, ["login", "docker"])
            run.assert_called_once_with(
                ["docker", "login", "--username", "test-user", "--password-stdin"],
                input="test-token\n", text=True, capture_output=True, check=False,
            )
            assert result.exit_code == code
            assert "Docker Hub" in result.output
            assert "test-token" not in result.output

    def test_docker_login_does_not_fall_back_to_password(self) -> None:
        target = self.home / ".config/esoft/docker.env"
        target.parent.mkdir()
        target.write_text("username=test-user\npassword=unused\n")
        target.chmod(0o600)
        result, calls = self.run_cli("login", "docker")
        assert result.exit_code == 1
        assert "token" in result.output
        assert not calls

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
        denied = subprocess.CompletedProcess([], 255, stdout="", stderr="AccessDenied")
        for answer in (denied, done(0, "\n")):
            result, _ = self.run_cli("refresh", aws_result=answer)
            assert result.exit_code == 1
            assert "creds login" in result.output
            assert store.read("codeartifact") == {"CODEARTIFACT_AUTH_TOKEN": "old"}
        assert "AccessDenied" in self.run_cli("refresh", aws_result=denied)[0].output

    def test_missing_aws_cli_and_broken_config_give_a_message_not_a_traceback(self) -> None:
        with patch.object(aws.shutil, "which", return_value=None), patch.object(aws.Path, "exists", return_value=False):
            result = CliRunner().invoke(cli, ["refresh"])
        assert result.exit_code == 1
        assert "aws CLI was not found" in result.output
        (self.home / ".config/creds/config.toml").write_text("dir = ")
        result = CliRunner().invoke(cli, ["refresh"])
        assert result.exit_code == 1
        assert "not valid TOML" in result.output

    def test_status_shows_each_state(self) -> None:
        store.write("codeartifact", {"CODEARTIFACT_AUTH_TOKEN": "t"})
        store.write("jira", JIRA)
        error = urllib.error.HTTPError("u", 401, "Unauthorized", {}, None)  # type: ignore[arg-type]
        with patch.object(atlassian.urllib.request.OpenerDirector, "open", side_effect=error):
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
        with patch.object(atlassian.urllib.request.OpenerDirector, "open", side_effect=error):
            result, _ = self.run_cli("login", "jira", input=answers)
        assert result.exit_code == 1
        assert store.read("jira") == {}
        with patch.object(atlassian.urllib.request.OpenerDirector, "open") as urlopen:
            result, _ = self.run_cli("login", "jira", input=answers)
        assert result.exit_code == 0
        assert store.read("jira") == JIRA
        assert JIRA["JIRA_API_TOKEN"] not in result.output
        request = urlopen.call_args.args[0]
        assert request.full_url == "https://x.atlassian.net/rest/api/3/myself"
        assert request.get_header("Authorization") == "Basic YUBiLmM6czNjcjN0LXZhbHVl"  # a@b.c:s3cr3t-value

    def test_named_entry_has_its_own_file_and_the_config_can_place_it(self) -> None:
        elsewhere = self.home / "deploy" / "env"
        with (self.home / ".config/creds/config.toml").open("a") as f:
            f.write(f'[files]\njira-bot = "{elsewhere}"\n')
        answers = "\n".join(JIRA.values()) + "\n"
        with patch.object(atlassian.urllib.request.OpenerDirector, "open"):
            assert self.run_cli("login", "jira-other", input=answers)[0].exit_code == 0
            assert self.run_cli("login", "jira-bot", input=answers)[0].exit_code == 0
            rows = dict(line.split(None, 1) for line in self.run_cli("status")[0].output.splitlines())
        assert (self.dir / "jira-other.env").exists()
        assert not (self.dir / "jira.env").exists()
        assert not (self.dir / "jira-bot.env").exists()
        assert elsewhere.read_text().splitlines()[2] == "JIRA_API_TOKEN=s3cr3t-value"
        assert stat.S_IMODE(elsewhere.stat().st_mode) == 0o600  # noqa: PLR2004
        assert not elsewhere.is_symlink()
        assert rows["jira"] == "missing"
        assert rows["jira-other"] == rows["jira-bot"] == "valid"

    def test_write_keeps_the_other_keys_of_the_file(self) -> None:
        store.write("jira", {"OTHER_TOOL_SETTING": "keep", "JIRA_API_TOKEN": "old"})
        store.write("jira", JIRA)
        assert store.read("jira") == {"OTHER_TOOL_SETTING": "keep", **JIRA}

    def test_a_file_that_others_can_read_or_a_relative_place_is_refused(self) -> None:
        store.write("jira", JIRA)
        (self.dir / "jira.env").chmod(0o644)
        result, _ = self.run_cli("status")
        assert result.exit_code == 1
        assert "chmod 600" in result.output
        (self.dir / "jira.env").chmod(0o600)
        with (self.home / ".config/creds/config.toml").open("a") as f:
            f.write('[files]\njira-bot = "deploy/env"\n')
        result, _ = self.run_cli("status")
        assert result.exit_code == 1
        assert "must be absolute" in result.output

    def test_a_token_whose_scopes_do_not_cover_the_test_call_is_still_valid(self) -> None:
        for code, expected in ((403, None), (401, "HTTP 401")):
            error = urllib.error.HTTPError("u", code, "x", {}, None)  # type: ignore[arg-type]
            with patch.object(atlassian.urllib.request.OpenerDirector, "open", side_effect=error):
                assert atlassian.check("jira", JIRA) == expected

    def test_login_refuses_an_unknown_service(self) -> None:
        (self.dir).mkdir()
        (self.dir / "other-thing.env").write_text("X=1\n")
        for name in ("gitlab-x", "jira-x/../../escaped", "jira-", "jira-a b"):
            result, calls = self.run_cli("login", name)
            assert result.exit_code == 2  # noqa: PLR2004
            assert calls == []
        assert list(self.home.rglob("escaped*")) == []
        # an env file of no known service is listed with its key names, once only its owner can read it

        def row() -> str:
            return next(line for line in self.run_cli("status")[0].output.splitlines() if "other-thing" in line)

        assert "not private" in row()
        (self.dir / "other-thing.env").chmod(0o600)
        assert "saved (X)" in row()

    def test_create_saves_an_api_key_for_the_owner_only_and_does_not_print_it(self) -> None:
        result, _ = self.run_cli("create", "github", input="api\ns3cr3t-value\n")
        assert result.exit_code == 0
        assert store.read("github") == {"GITHUB_API_KEY": "s3cr3t-value"}
        assert stat.S_IMODE((self.dir / "github.env").stat().st_mode) == 0o600  # noqa: PLR2004
        assert "GITHUB_API_KEY" in result.output
        assert "s3cr3t-value" not in result.output

    def test_create_login_saves_a_user_name_and_a_password_and_keeps_earlier_keys(self) -> None:
        self.run_cli("create", "my-db", "--type", "api", input="k3y\n")
        result, _ = self.run_cli("create", "my-db", "--type", "login", input="reader\np4ss\n")
        assert result.exit_code == 0
        assert store.read("my-db") == {"MY_DB_API_KEY": "k3y", "MY_DB_USERNAME": "reader", "MY_DB_PASSWORD": "p4ss"}
        assert "p4ss" not in result.output

    def test_create_custom_takes_keys_until_an_empty_one_and_refuses_a_bad_key(self) -> None:
        result, _ = self.run_cli("create", "smtp", "--type", "custom", input="SMTP_HOST\nmail.x\nSMTP_PORT\n587\n\n")
        assert result.exit_code == 0
        assert store.read("smtp") == {"SMTP_HOST": "mail.x", "SMTP_PORT": "587"}
        result, _ = self.run_cli("create", "bad", "--type", "custom", input="NOT A KEY\n")
        assert result.exit_code == 1
        assert store.read("bad") == {}

    def test_create_refuses_a_service_of_its_own_and_a_name_that_is_not_plain_words(self) -> None:
        for name in ("aws", "AWS", "codeartifact", "docker", "../escaped", "a b", "1password"):
            result, _ = self.run_cli("create", name, input="api\nx\n")
            assert result.exit_code == 2, name  # noqa: PLR2004
            assert "Type" not in result.output  # refused before it asks anything
        assert list(self.home.rglob("*.env")) == []

    def test_status_lists_a_created_entry_with_its_key_names_only(self) -> None:
        self.run_cli("create", "github", "--type", "api", input="s3cr3t-value\n")
        with patch.object(atlassian.urllib.request.OpenerDirector, "open"):
            result, _ = self.run_cli("status")
        rows = dict(line.split(None, 1) for line in result.output.splitlines())
        assert rows["github"] == "saved (GITHUB_API_KEY)"
        assert "s3cr3t-value" not in result.output

    def test_edit_asks_for_each_key_and_enter_keeps_the_value(self) -> None:
        store.write("my-db", {"MY_DB_USERNAME": "reader", "MY_DB_PASSWORD": "p4ss"})
        result, _ = self.run_cli("edit", "my-db", input="writer\n\n")
        assert result.exit_code == 0
        assert store.read("my-db") == {"MY_DB_USERNAME": "writer", "MY_DB_PASSWORD": "p4ss"}
        assert "p4ss" not in result.output
        result, _ = self.run_cli("edit", "my-db", input="\nn3w\n")
        assert store.read("my-db") == {"MY_DB_USERNAME": "writer", "MY_DB_PASSWORD": "n3w"}
        assert "n3w" not in result.output

    def test_edit_of_a_service_saves_only_what_the_service_accepts(self) -> None:
        store.write("jira", JIRA)
        error = urllib.error.HTTPError("u", 401, "Unauthorized", {}, None)  # type: ignore[arg-type]
        with patch.object(atlassian.urllib.request.OpenerDirector, "open", side_effect=error):
            result, _ = self.run_cli("edit", "jira", input="\n\nwr0ng\n")
        assert result.exit_code == 1
        assert store.read("jira") == JIRA
        with patch.object(atlassian.urllib.request.OpenerDirector, "open") as urlopen:
            result, _ = self.run_cli("edit", "jira", input="\nnew@b.c\n\n")
        assert result.exit_code == 0
        assert store.read("jira") == {**JIRA, "JIRA_EMAIL": "new@b.c"}
        assert JIRA["JIRA_API_TOKEN"] not in result.output
        urlopen.assert_called_once()

    def test_create_and_edit_of_a_service_without_a_file_run_its_login(self) -> None:
        answers = "\n".join(JIRA.values()) + "\n"
        for command, name in (("create", "jira"), ("create", "Jira"), ("edit", "jira"), ("create", "jira-two")):
            with patch.object(atlassian.urllib.request.OpenerDirector, "open") as urlopen:
                result, _ = self.run_cli(command, name, input=answers)
            assert result.exit_code == 0, (command, name)
            assert "Type" not in result.output
            assert store.read(name.lower()) == JIRA
            urlopen.assert_called_once()
            store.path(name.lower()).unlink()

    def test_edit_refuses_an_entry_without_a_file_and_a_fetched_token(self) -> None:
        store.write("codeartifact", {"CODEARTIFACT_AUTH_TOKEN": "t"})
        for name, code in (("nothing", 1), ("codeartifact", 2), ("../escaped", 2)):
            result, _ = self.run_cli("edit", name, input="x\n")
            assert result.exit_code == code, name
        assert store.read("codeartifact") == {"CODEARTIFACT_AUTH_TOKEN": "t"}

    def test_status_shows_only_variable_names_of_a_hand_made_file(self) -> None:
        self.dir.mkdir()
        (self.dir / "odd.env").write_text("https://user:p4ss@host/?a=b\nTOKEN=x\n")
        (self.dir / "empty.env").write_text("")
        for name in ("odd.env", "empty.env"):
            (self.dir / name).chmod(0o600)
        with patch.object(atlassian.urllib.request.OpenerDirector, "open"):
            result, _ = self.run_cli("status")
        rows = dict(line.split(None, 1) for line in result.output.splitlines())
        assert rows["odd"] == "saved (TOKEN)"
        assert rows["empty"] == "no keys"
        assert "p4ss" not in result.output

    def test_check_refuses_a_url_without_https(self) -> None:
        with patch.object(atlassian.urllib.request.OpenerDirector, "open") as urlopen:
            assert atlassian.check("jira", {**JIRA, "JIRA_URL": "http://x"}) == "the URL must start with https://"
        urlopen.assert_not_called()

    def test_check_does_not_follow_a_redirect(self) -> None:
        request = atlassian.urllib.request.Request("https://x.atlassian.net/a")
        assert atlassian._NoRedirect().redirect_request(request, None, 302, "Found", {}, "http://evil/") is None  # noqa: SLF001
        with patch.object(atlassian.urllib.request, "build_opener") as build:
            assert atlassian.check("jira", JIRA) is None
        build.assert_called_once_with(atlassian._NoRedirect)  # noqa: SLF001


if __name__ == "__main__":
    unittest.main()

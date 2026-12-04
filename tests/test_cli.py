from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from click.testing import CliRunner

from auto_aws_sso import cli


class LoginTests(unittest.TestCase):
    def _invoke(self, returncode: int) -> tuple[list[str], int]:
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "config"
            config.write_text("[profile dev]\nsso_start_url = https://example.awsapps.com/start\n")
            with (
                patch.object(cli, "AWS_CONFIG_PATH", str(config)),
                patch.object(cli, "have_internet", return_value=True),
                patch.object(cli.subprocess, "run", return_value=subprocess.CompletedProcess([], returncode)) as run,
            ):
                result = CliRunner().invoke(cli.cli, ["--profile", "dev", "--session", "s", "--force"])
        return run.call_args.args[0], result.exit_code

    def test_runs_aws_sso_login_without_browser(self) -> None:
        argv, exit_code = self._invoke(0)
        self.assertEqual(argv, ["aws", "sso", "login", "--no-browser", "--profile", "dev"])  # noqa: PT009
        self.assertEqual(exit_code, 0)  # noqa: PT009

    def test_failed_login_exits_with_aws_exit_code(self) -> None:
        _, exit_code = self._invoke(255)
        self.assertEqual(exit_code, 255)  # noqa: PT009


if __name__ == "__main__":
    unittest.main()

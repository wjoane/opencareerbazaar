"""Tests of the deployment scripts in infra/deploy with a fake docker and a fake age.

They need Linux with bash, git, flock, GNU df and Python: ``make test-deploy``.
"""

import fcntl
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "infra" / "deploy"

FAKE_DOCKER = """#!/usr/bin/env bash
args="$*"
echo "${OCB_VERSION:0:7} $args" >>"$FAKE_CALLS"
if [ -n "${FAKE_FAIL-}" ] && [[ "${OCB_VERSION:0:7} $args" =~ $FAKE_FAIL ]]; then
  echo "fake failure" >&2
  exit 1
fi
case $args in
  *" ps --quiet"*) echo container ;;
  *pg_dump*) echo dump ;;
esac
"""
FAKE_AGE = """#!/usr/bin/env bash
[ "$(cat)" = the-key ] || exit 1
cp "${@: -1}" "$5"
"""


def run(*command: object, cwd: Path) -> str:
    return subprocess.run(
        [str(part) for part in command], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


class DeployTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.home = self.tmp / "home"
        self.runtime = self.tmp / "run"
        self.calls_file = self.tmp / "calls"
        bin_dir = self.tmp / "bin"
        for folder in (self.home / "config", self.runtime, bin_dir):
            folder.mkdir(parents=True)
        for name, content in (("docker", FAKE_DOCKER), ("age", FAKE_AGE)):
            (bin_dir / name).write_text(content)
            (bin_dir / name).chmod(0o755)

        self.source = self.tmp / "source"
        self._create_source()
        self.old = self._commit("old")
        self.new = self._commit("new")
        run("git", "switch", "-q", "-c", "other", cwd=self.source)
        self.unmerged = self._commit("unmerged")
        run("git", "switch", "-q", "main", cwd=self.source)

        entry = (DEPLOY / "ocb-deploy").read_text()
        entry = entry.replace("home=/opt/opencareerbazaar", f"home={self.home}")
        entry = entry.replace("https://github.com/wjoane/opencareerbazaar.git", str(self.source))
        self.entry = self.tmp / "ocb-deploy"
        self.entry.write_text(entry)

        config = self.home / "config"
        shutil.copy(DEPLOY / "server.env.example", config / "server.env")
        self.secrets = (DEPLOY / "secrets.example").read_text().replace("=\n", "=generated\n")
        (config / ".secrets").write_text(self.secrets)
        (config / "portals.yml").write_text("portals: []\n")
        self.env = {
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "FAKE_CALLS": str(self.calls_file),
            "OCB_RUNTIME_DIR": str(self.runtime),
            "OCB_HEALTH_TIMEOUT": "0",
        }

    def _create_source(self) -> None:
        self.source.mkdir()
        run("git", "init", "-q", "-b", "main", cwd=self.source)
        for name in ("docker-compose.yml", "docker-compose.server.yml", ".env-example"):
            shutil.copy(ROOT / name, self.source / name)
        shutil.copytree(ROOT / "infra", self.source / "infra")
        # The real script must leave room on a real disk; the test machine may be full.
        script = self.source / "infra" / "deploy" / "deploy.sh"
        script.write_text(script.read_text().replace("5 * 1024 * 1024", "0"))

    def _commit(self, message: str) -> str:
        identity = ("-c", "user.name=test", "-c", "user.email=test@example.com")
        run("git", "add", "-A", cwd=self.source)
        run("git", *identity, "commit", "-q", "--allow-empty", "-m", message, cwd=self.source)
        return run("git", "rev-parse", "HEAD", cwd=self.source)

    def deploy(
        self, commit: str, *, fail: str = "", key: str = "the-key"
    ) -> subprocess.CompletedProcess[str]:
        self.calls_file.write_text("")
        return subprocess.run(
            ["bash", str(self.entry)],
            input=key,
            env={**self.env, "SSH_ORIGINAL_COMMAND": commit, "FAKE_FAIL": fail},
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def calls(self, text: str) -> list[int]:
        lines = self.calls_file.read_text().splitlines()
        return [number for number, line in enumerate(lines) if text in line]

    def current(self) -> str:
        return (self.home / "current").read_text().strip()

    def closed(self) -> bool:
        return (self.home / "caddy" / "maintenance.on").exists()

    def deploy_old_first(self) -> None:
        self.assertEqual(self.deploy(self.old).returncode, 0)

    def assert_no_secrets_left(self) -> None:
        self.assertEqual(list(self.runtime.iterdir()), [])

    # --- success ---

    def test_deployment_runs_the_steps_in_order(self) -> None:
        self.deploy_old_first()
        result = self.deploy(self.new)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.current(), self.new)
        self.assertFalse(self.closed())
        self.assert_no_secrets_left()
        steps = [
            "pull",
            "stop scheduler",
            "pg_dump",
            "alembic upgrade head",
            "litellm mlflow api web",
            "--check-heads",
            "up -d --no-deps worker",
            "up -d --no-deps scheduler",
        ]
        positions = [self.calls(step)[-1] for step in steps]
        self.assertEqual(positions, sorted(positions))

    def test_first_deployment_succeeds(self) -> None:
        self.deploy_old_first()
        self.assertEqual(self.current(), self.old)

    def test_same_version_can_be_deployed_again(self) -> None:
        self.deploy_old_first()
        self.assertEqual(self.deploy(self.old).returncode, 0)

    def test_only_five_dumps_are_kept(self) -> None:
        for number in range(7):
            (self.home / "dumps" / f"2020010{number}").mkdir(parents=True)
        self.deploy_old_first()
        self.assertEqual(len(list((self.home / "dumps").iterdir())), 5)

    # --- refusals ---

    def test_entry_point_refuses_anything_but_a_commit_of_main(self) -> None:
        for argument in ("", "main", "; id", self.new[:12], f"{self.new} x", self.unmerged):
            with self.subTest(argument=argument):
                self.assertEqual(self.deploy(argument).returncode, 2)
                self.assertEqual(self.calls(""), [])

    def test_older_version_is_refused(self) -> None:
        self.assertEqual(self.deploy(self.new).returncode, 0)
        self.assertEqual(self.deploy(self.old).returncode, 2)
        self.assertEqual(self.current(), self.new)

    def test_second_deployment_at_the_same_time_is_refused(self) -> None:
        with (self.home / "deploy.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            result = self.deploy(self.new)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.calls(""), [])

    # --- failures before anything changes ---

    def assert_unchanged(self, result: subprocess.CompletedProcess[str]) -> None:
        self.assertEqual(result.returncode, 1)
        self.assertIn("The site was not changed", result.stdout)
        self.assertEqual(self.current(), self.old)
        self.assertFalse(self.closed())
        self.assertEqual(self.calls(" stop "), [])
        self.assert_no_secrets_left()

    def test_missing_and_example_settings_are_named(self) -> None:
        self.deploy_old_first()
        secrets = self.secrets.replace("POSTGRES_PASSWORD=generated", "POSTGRES_PASSWORD=", 1)
        secrets = secrets.replace("LITELLM_MASTER_KEY=generated", "LITELLM_MASTER_KEY=replace-me")
        (self.home / "config" / ".secrets").write_text(secrets)
        result = self.deploy(self.new)
        self.assert_unchanged(result)
        self.assertIn(": POSTGRES_PASSWORD, LITELLM_MASTER_KEY (public", result.stdout)

    def test_example_password_with_a_comment_is_refused(self) -> None:
        self.deploy_old_first()
        secrets = self.secrets.replace(
            "POSTGRES_PASSWORD=generated", "POSTGRES_PASSWORD=opencareerbazaar # change me", 1
        )
        (self.home / "config" / ".secrets").write_text(secrets)
        result = self.deploy(self.new)
        self.assert_unchanged(result)
        self.assertIn(": POSTGRES_PASSWORD (public", result.stdout)

    def test_wrong_key_changes_nothing(self) -> None:
        self.deploy_old_first()
        self.assert_unchanged(self.deploy(self.new, key="wrong"))

    def test_failed_download_changes_nothing(self) -> None:
        self.deploy_old_first()
        self.assert_unchanged(self.deploy(self.new, fail=" pull "))

    # --- failures after the site is closed ---

    def assert_old_version_runs(self, result: subprocess.CompletedProcess[str]) -> None:
        self.assertEqual(result.returncode, 1)
        self.assertIn("The previous version is running again", result.stdout)
        self.assertEqual(self.current(), self.old)
        self.assertFalse(self.closed())
        lines = self.calls_file.read_text().splitlines()
        started = [
            line.partition(" up -d --no-deps ")[2]
            for line in lines
            if line.startswith(self.old[:7]) and " up -d --no-deps " in line
        ]
        self.assertEqual(
            started[-3:], ["litellm mlflow api web", "worker scraper-worker", "scheduler"]
        )
        self.assert_no_secrets_left()

    def test_failure_before_the_migration_keeps_the_databases(self) -> None:
        self.deploy_old_first()
        new, old = self.new[:7], self.old[:7]
        for step in (f"{new} .*caddy reload", f"{old} .* stop ", "pg_dump", "pg_restore --list"):
            with self.subTest(step=step):
                self.assert_old_version_runs(self.deploy(self.new, fail=step))
                self.assertEqual(self.calls("--clean"), [])

    def test_failure_after_the_migration_restores_the_databases(self) -> None:
        self.deploy_old_first()
        new = self.new[:7]
        for step in ("alembic upgrade", "litellm mlflow api web", "health_check.py", "check-heads"):
            with self.subTest(step=step):
                self.assert_old_version_runs(self.deploy(self.new, fail=f"{new} .*{step}"))
                self.assertEqual(len(self.calls("--clean")), 3)

    def test_failed_restore_keeps_the_site_closed(self) -> None:
        self.deploy_old_first()
        result = self.deploy(self.new, fail="alembic upgrade|--clean")
        self.assertEqual(result.returncode, 1)
        self.assertIn("GOING BACK FAILED TOO", result.stdout)
        self.assertTrue(self.closed())
        self.assertEqual(self.calls("litellm mlflow api web"), [])
        self.assertEqual(len(list((self.home / "dumps").glob(f"*{self.new}/*.dump"))), 3)

    def test_failed_worker_start_while_going_back_keeps_the_site_closed(self) -> None:
        self.deploy_old_first()
        old, new = self.old[:7], self.new[:7]
        result = self.deploy(
            self.new, fail=f"{new} .*alembic upgrade|{old} .*up -d --no-deps worker"
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("GOING BACK FAILED TOO", result.stdout)
        self.assertTrue(self.closed())

    def test_failed_first_deployment_keeps_the_site_closed(self) -> None:
        result = self.deploy(self.new, fail="alembic upgrade")
        self.assertEqual(result.returncode, 1)
        self.assertTrue(self.closed())
        self.assertFalse((self.home / "current").exists())

    def test_worker_failure_is_reported_but_not_rolled_back(self) -> None:
        self.deploy_old_first()
        result = self.deploy(self.new, fail="inspect ping")
        self.assertEqual(result.returncode, 1)
        self.assertIn("FAILED after reopening", result.stdout)
        self.assertEqual(self.current(), self.new)
        self.assertEqual(self.calls("--clean"), [])

    def test_public_output_has_no_command_output(self) -> None:
        self.deploy_old_first()
        result = self.deploy(self.new, fail="alembic upgrade")
        self.assertNotIn("fake failure", result.stdout + result.stderr)
        logs = "".join(path.read_text() for path in (self.home / "logs" / "deploy").iterdir())
        self.assertIn("fake failure", logs)
        self.assertNotIn("generated", logs)


if __name__ == "__main__":
    unittest.main()

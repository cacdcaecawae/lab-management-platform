"""Verification cleanup must never operate on a shared database or someone else's run."""
import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import DEFAULT, MagicMock, patch

SCRIPT = Path(__file__).resolve().parents[2] / ".claude/skills/verify-lab/scripts/database.py"
RUN = "abcdef0123456789"


def git_bash():
    return next(p / "bin/bash.exe" for p in Path(shutil.which("git")).parents if (p / "bin/bash.exe").is_file())


class CleanupTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "verify-lab uses Git Bash on Windows")
    def test_run_published_with_both_markers_despite_an_interrupted_start(self):
        with tempfile.TemporaryDirectory() as root:
            scripts = Path(root) / ".claude/skills/verify-lab/scripts"
            scripts.mkdir(parents=True)
            shutil.copy(SCRIPT.parent / "env.sh", scripts)
            state = Path(root) / "backend/var/verify"
            abandoned = state.with_suffix("." + RUN)
            abandoned.mkdir(parents=True)
            command = [git_bash(), "-c", "source env.sh && check_state_path && create_run && load_run"]
            env = dict(os.environ, PYTHON=sys.executable)
            published = subprocess.run(command, cwd=scripts, env=env, capture_output=True, check=True)
            run = (state / "run").read_bytes()
            self.assertIn(b"cleanup.sh " + run.strip(), published.stdout)
            self.assertEqual((state / "preparing").read_bytes(), run)
            self.assertRegex(run, rb"^[a-f0-9]{16}\n$")
            self.assertNotEqual(subprocess.run(command, cwd=scripts, env=env, capture_output=True).returncode, 0)
            self.assertEqual((state / "run").read_bytes(), run)
            self.assertTrue(abandoned.exists())

    @unittest.skipUnless(os.name == "nt", "verify-lab uses Git Bash on Windows")
    def test_listener_pid_does_not_depend_on_windows_display_language(self):
        command = """source env.sh
netstat() {
  echo 'TCP 127.0.0.1:8100 127.0.0.1:50123 ESTABLISHED 11'
  echo 'TCP [::]:18100 [::]:0 LISTENING 22'
  echo 'TCP [::]:8100 [::]:0 ABHÖREN 33'
}
port_owner 8100"""
        result = subprocess.run([git_bash(), "-c", command], cwd=SCRIPT.parent, capture_output=True, check=True)
        self.assertEqual(result.stdout.strip(), b"33")

    @unittest.skipUnless(os.name == "nt", "verify-lab uses Git Bash on Windows")
    def test_redirected_var_is_rejected_before_writing(self):
        bash = git_bash()
        with tempfile.TemporaryDirectory() as root:
            scripts = Path(root) / ".claude/skills/verify-lab/scripts"
            scripts.mkdir(parents=True)
            shutil.copy(SCRIPT.parent / "env.sh", scripts)
            target = Path(root) / "other"
            target.mkdir()
            link = Path(root) / "backend/var"
            link.parent.mkdir()
            subprocess.run(["cmd.exe", "/c", "mklink", "/J", link, target], capture_output=True, check=True)
            try:
                result = subprocess.run([bash, "-c", "source env.sh && check_state_path"], cwd=scripts,
                                        env=dict(os.environ, PYTHON=sys.executable), capture_output=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(b"resolves outside", result.stderr)
                self.assertEqual(list(target.iterdir()), [])
                (target / "verify").mkdir()
                (target / "verify/run").write_text(RUN + "\n", newline="\n")
                for name in ("query.sh", "doctor.sh"):
                    shutil.copy(SCRIPT.parent / name, scripts)
                    result = subprocess.run([bash, name], cwd=scripts, env=dict(os.environ, PYTHON=sys.executable),
                                            capture_output=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(b"resolves outside", result.stderr)
            finally:
                link.rmdir()

    @unittest.skipUnless(os.name == "nt", "verify-lab uses Git Bash on Windows")
    def test_cleanup_with_current_id_cannot_enter_another_cleanup(self):
        bash = git_bash()
        with tempfile.TemporaryDirectory() as root:
            scripts = Path(root) / ".claude/skills/verify-lab/scripts"
            scripts.mkdir(parents=True)
            self.enterContext(patch.dict(os.environ, {"PYTHON": sys.executable}))
            for name in ("cleanup.sh", "env.sh", "owner.ps1"):
                shutil.copy(SCRIPT.parent / name, scripts)
            state = Path(root) / "backend/var/verify"
            state.mkdir(parents=True)
            (state / "run").write_text(RUN + "\n", newline="\n")
            state.with_suffix(".lock").mkdir()
            result = subprocess.run([bash, "cleanup.sh", RUN], cwd=scripts, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"busy", result.stderr)
            self.assertTrue((state / "run").exists())
            self.assertTrue(state.with_suffix(".lock").exists())

            # A partial cleanup can lose its inner run file while an open profile blocks removal.
            state.with_suffix(".lock").rmdir()
            state.with_suffix(".finished").write_text(RUN + "\n", newline="\n")
            (state / "run").unlink()
            (state / "profile").touch()
            stale = subprocess.run([bash, "cleanup.sh", "0" * 16], cwd=scripts, capture_output=True)
            self.assertNotEqual(stale.returncode, 0)
            self.assertTrue((state / "profile").exists())
            retry = subprocess.run([bash, "cleanup.sh", RUN], cwd=scripts, capture_output=True)
            self.assertEqual(retry.returncode, 0, retry.stderr)
            self.assertFalse(state.exists())
            self.assertFalse(state.with_suffix(".finished").exists())

            # An interrupted publication must not leave an empty marker that prevents retry.
            with (scripts / "env.sh").open("a", newline="\n") as env:
                env.write("\nreserve_ports() { :; }\nport_owner() { :; }\n"
                          "if [[ -n ${FAIL_SWEEP:-} ]]; then\n"
                          "  port_owner() { [[ ! -e $STATE/stopped ]]; }\n"
                          "  verify_process() { if [[ $1 == backend && $3 == stop ]]; then touch \"$STATE/stopped\"; fi; }\n"
                          "fi\n"
                          "if [[ -n ${BLOCK_RENAME:-} ]]; then mv() { return 1; }; fi\n")
            state.mkdir()
            (state / "run").write_text(RUN + "\n", newline="\n")
            for failure in ("FAIL_SWEEP", "BLOCK_RENAME"):
                interrupted = subprocess.run([bash, "cleanup.sh", RUN], cwd=scripts, capture_output=True,
                                             env={**os.environ, failure: "1"})
                self.assertNotEqual(interrupted.returncode, 0)
                self.assertTrue((state / "run").exists())
                self.assertFalse((state / "released").exists())
            retry = subprocess.run([bash, "cleanup.sh", RUN], cwd=scripts, capture_output=True)
            self.assertEqual(retry.returncode, 0, retry.stderr)
            self.assertFalse(state.exists())

            # Another checkout owns the ports after this run failed during preparation.
            with (scripts / "env.sh").open("a", newline="\n") as env:
                env.write("\nport_owner() { echo 1; }\n")
            state.mkdir()
            (state / "run").write_text(RUN + "\n", newline="\n")
            refused = subprocess.run([bash, "cleanup.sh", RUN], cwd=scripts, capture_output=True)
            self.assertNotEqual(refused.returncode, 0)
            (state / "preparing").write_text(RUN + "\n", newline="\n")
            clean = subprocess.run([bash, "cleanup.sh", RUN], cwd=scripts, capture_output=True)
            self.assertEqual(clean.returncode, 0, clean.stderr)
            self.assertFalse(state.exists())
            state.mkdir()
            (state / "run").write_text(RUN + "\n", newline="\n")
            (state / "released").write_text("0" * 16 + "\n", newline="\n")
            wrong = subprocess.run([bash, "cleanup.sh", RUN], cwd=scripts, capture_output=True)
            self.assertNotEqual(wrong.returncode, 0)
            (state / "released").write_text(RUN + "\n", newline="\n")
            retry = subprocess.run([bash, "cleanup.sh", RUN], cwd=scripts, capture_output=True)
            self.assertEqual(retry.returncode, 0, retry.stderr)
            self.assertFalse(state.exists())

    @unittest.skipUnless(os.name == "nt", "verify-lab uses Git Bash on Windows")
    def test_unconfirmed_spawn_is_not_treated_as_an_idle_port(self):
        bash = git_bash()
        with tempfile.TemporaryDirectory() as root:
            command = 'source env.sh && STATE="$TEST_STATE" && verify_process backend ""'
            env = dict(os.environ, TEST_STATE=root)
            idle = subprocess.run([bash, "-c", command], cwd=SCRIPT.parent, env=env)
            self.assertEqual(idle.returncode, 0)
            (Path(root) / "backend.winpid").write_text("starting\n", newline="\n")
            pending = subprocess.run([bash, "-c", command], cwd=SCRIPT.parent, env=env)
            self.assertNotEqual(pending.returncode, 0)


class VerificationDatabaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        (self.state / "run").write_text(RUN)
        self.db = MagicMock()
        self.settings = {"HOST": "localhost", "PORT": "5432", "USER": "test"}
        self.db.connection.settings_dict = self.settings
        self.cursor = self.db.connection.cursor.return_value.__enter__.return_value
        self.cursor.fetchone.return_value = (123,)
        self.cluster = 12345
        self.monitor = True
        self.cursor.fetchone.side_effect = self.reply

    def reply(self):
        sql = self.cursor.execute.call_args.args[0]
        if "pg_try_advisory_lock" in sql:
            return (True,)
        if "has_function_privilege" in sql:
            return (self.monitor,)
        if "system_identifier" in sql or "pg_postmaster_start_time" in sql:
            return (self.cluster,)
        return DEFAULT

    def run_script(self, action, run=RUN):
        env = {"VERIFY_STATE": str(self.state), "VERIFY_ACTION": action, "VERIFY_RUN": run}
        with patch.dict(os.environ, env), patch.dict(sys.modules, {"django.db": self.db}):
            runpy.run_path(str(SCRIPT))

    def test_only_the_database_created_by_this_run_can_be_dropped(self):
        self.run_script("create")
        self.cursor.execute.assert_any_call(f'CREATE DATABASE "lab_verify_{RUN}"')
        self.run_script("check")
        self.run_script("drop")
        self.cursor.execute.assert_called_with(f'DROP DATABASE "lab_verify_{RUN}"')
        self.cursor.fetchone.return_value = None
        self.run_script("cleanup")
        self.run_script("drop")
        self.assertEqual(sum("DROP" in c.args[0] for c in self.cursor.execute.call_args_list), 1)
        with self.assertRaises(SystemExit):
            self.run_script("check")
        self.cursor.fetchone.return_value = (999,)
        with self.assertRaises(SystemExit):
            self.run_script("drop")

    def test_unknown_create_result_preserves_state_and_never_drops_an_unverified_database(self):
        with patch.object(self.cursor, "fetchone", side_effect=[(True,), (True,), (self.cluster,), ConnectionError]):
            with self.assertRaises(ConnectionError):
                self.run_script("create")
        with patch.object(self.cursor, "fetchone", return_value=(False,)):
            with self.assertRaisesRegex(SystemExit, "in progress"):
                self.run_script("cleanup")
            self.cursor.execute.assert_called_with("SELECT pg_try_advisory_lock(hashtextextended(%s, 0))", ["lab_verify_" + RUN])
        with self.assertRaises(SystemExit):
            self.run_script("cleanup")
        with self.assertRaises(SystemExit):
            self.run_script("drop")
        self.assertEqual(json.loads((self.state / "database.json").read_text())[-1], "creating")
        self.cursor.fetchone.return_value = None
        self.run_script("cleanup")
        self.run_script("drop")
        self.assertFalse(any("DROP" in c.args[0] for c in self.cursor.execute.call_args_list))

    def test_missing_ready_database_does_not_count_as_completed_cleanup(self):
        self.run_script("create")
        self.cursor.fetchone.return_value = None
        with self.assertRaises(SystemExit):
            self.run_script("cleanup")

    def test_different_postgres_at_same_endpoint_cannot_finish_or_repeat_a_drop(self):
        for self.monitor in (True, False):
            self.cursor.fetchone.return_value = (123,)
            self.run_script("create")
            self.run_script("drop")
            self.cluster += 1
            for row in (None, (123,)):
                self.cursor.fetchone.return_value = row
                with self.assertRaisesRegex(SystemExit, "PostgreSQL instance"):
                    self.run_script("drop")
            self.assertEqual(sum("DROP" in c.args[0] for c in self.cursor.execute.call_args_list), 1)
            self.assertEqual(json.loads((self.state / "database.json").read_text())[-1], "dropping")
            (self.state / "database.json").unlink()
            self.cursor.reset_mock()

    def test_failed_launch_changed_database_and_stale_run_never_drop(self):
        with self.assertRaises(FileNotFoundError):
            self.run_script("drop")
        self.run_script("create")
        with self.assertRaises(SystemExit):
            self.run_script("drop", "0" * 16)
        self.settings["PORT"] = "5433"
        with self.assertRaises(SystemExit):
            self.run_script("drop")
        self.settings["PORT"] = "5432"
        self.cursor.fetchone.return_value = (456,)
        with self.assertRaises(SystemExit):
            self.run_script("drop")
        self.assertFalse(any("DROP" in call.args[0] for call in self.cursor.execute.call_args_list))
        self.assertTrue((self.state / "database.json").exists())

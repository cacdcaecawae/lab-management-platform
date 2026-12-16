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
        self.cursor.fetchone.side_effect = lambda: (True,) if "pg_try_advisory_lock" in self.cursor.execute.call_args.args[0] else DEFAULT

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
        with patch.object(self.cursor, "fetchone", side_effect=[(True,), ConnectionError]):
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

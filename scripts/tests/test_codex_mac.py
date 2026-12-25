"""frontend/public/codex-mac.sh: runs it in a terminal with stand-ins for macOS commands. No network, no real key."""
import os
import pty
import stat
import tempfile
import termios
import time
import tomllib
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "frontend/public/codex-mac.sh"
SITE = "https://phase.invalid:8443"
KEY = "test_sample-" + "k" * 31
MARK = {"x-openai-actor-authorization": "local-image-extension"}


class CodexMac(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.config = self.home / ".codex/config.toml"
        (self.home / "bin").mkdir()
        for name, body in {"open": 'echo "OPENED $*"', "pgrep": 'test -e "$HOME/running"', "pkill": "exit 1"}.items():
            path = self.home / "bin" / name
            path.write_text(f"#!/bin/sh\n{body}\n")
            path.chmod(0o755)

    def run_script(self, typed=KEY, site=SITE):
        env = {"HOME": str(self.home), "PATH": f"{self.home}/bin:{os.environ['PATH']}", "LC_ALL": "C.UTF-8"}
        pid, terminal = pty.fork()
        if not pid:
            # As the page does it: the script comes through a pipe, the key from the terminal.
            os.execve("/bin/bash", ["bash", "-c", 'cat "$1" | bash -s "$2"', "x", str(SCRIPT), site], env)
        output, asked = b"", False
        while True:
            try:
                data = os.read(terminal, 4096)
            except OSError:
                break
            if not data:
                break
            output += data
            if not asked and "密钥：".encode() in output:
                asked = True
                while termios.tcgetattr(terminal)[3] & termios.ECHO:  # `read -s` turns it off just after the prompt
                    time.sleep(0.01)
                os.write(terminal, typed.encode() + b"\n")
        os.close(terminal)
        return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), output.decode()

    def provider(self):
        data = tomllib.loads(self.config.read_text())
        self.assertEqual(data["model_provider"], "phase")
        phase = data["model_providers"]["phase"]
        self.assertEqual((phase["base_url"], phase["wire_api"], phase["http_headers"]), (SITE + "/codex/v1", "responses", MARK))
        self.assertIs(phase["supports_standalone_web_search"], True)
        self.assertNotIn("env_key", phase)
        return data, phase

    def test_first_setup_then_a_new_key(self):
        code, output = self.run_script(" " + KEY + " ")
        self.assertEqual(code, 0, output)
        self.assertIn("OPENED -a ChatGPT", output)
        self.assertNotIn(KEY, output)
        self.assertEqual(self.provider()[1]["experimental_bearer_token"], KEY)
        self.assertEqual(stat.S_IMODE(self.config.stat().st_mode), 0o600)
        first = self.config.read_text()
        self.assertEqual(self.run_script(KEY[::-1])[0], 0)
        self.assertEqual(self.config.read_text(), first.replace(KEY, KEY[::-1]))
        self.assertEqual(sorted(p.name for p in self.config.parent.iterdir()), ["config.toml", "config.toml.phase.bak"])

    def test_keeps_everything_else(self):
        self.config.parent.mkdir()
        self.config.write_text('# mine\nmodel = "gpt-6.3-astra"\nmodel_provider = "openai"\n\n[mcp_servers.lab]\ncommand = "lab"\n\n'
                               '[model_providers."phase"]  # added in ChatGPT\nname = "Phase"\nbase_url = "https://old.invalid/codex/v1"\n'
                               'wire_api = "responses"\nenv_key = "PHASE_CODEX_KEY"\nsupports_websockets = true\n\n'
                               '[model_providers.phase.http_headers]\nold = "1"\n\n[model_providers.other]\nname = "Other"\nenv_key = "OTHER"')
        before = self.config.read_text()
        self.assertEqual(self.run_script()[0], 0)
        data, phase = self.provider()
        self.assertTrue(phase["supports_websockets"])
        self.assertEqual(data["model"], "gpt-6.3-astra")
        self.assertEqual(data["mcp_servers"], {"lab": {"command": "lab"}})
        self.assertEqual(data["model_providers"]["other"], {"name": "Other", "env_key": "OTHER"})
        self.assertIn("# mine", self.config.read_text())
        self.assertEqual((self.config.parent / "config.toml.phase.bak").read_text(), before)

    def test_recognises_every_spelling_of_the_table(self):
        self.config.parent.mkdir()
        for header in ("[model_providers.'phase']", '["model_providers"."phase"]', "[ model_providers . phase ]\r"):
            self.config.write_text(header + '\nname = "Phase"\nenv_key = "PHASE_CODEX_KEY"\n', newline="")
            self.assertEqual(self.run_script()[0], 0)
            self.provider()

    def test_refuses_without_touching_anything(self):
        self.config.parent.mkdir()
        self.config.write_text('model = "x"\n')
        for typed, site in ((KEY[1:], SITE), ("", SITE), ("密钥：" + KEY, SITE), (KEY, "http://phase.invalid"), (KEY, "")):
            code, output = self.run_script(typed, site)
            self.assertEqual(code, 1, output)
            self.assertNotIn("OPENED", output)
        (self.home / "running").touch()
        self.assertIn("⌘ Q", self.run_script()[1])
        (self.home / "running").unlink()
        self.assertEqual(self.config.read_text(), 'model = "x"\n')
        for text in ('model_providers = { phase = { name = "Phase" } }\n', '[model_providers]\nphase.name = "Phase"\n',
                     "[model_providers]\n'phase' = { name = 'Phase' }\n"):
            self.config.write_text(text)
            self.assertEqual(self.run_script()[0], 1)
            self.assertEqual(self.config.read_text(), text)


if __name__ == "__main__":
    unittest.main()

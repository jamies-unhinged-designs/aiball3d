# SPDX-License-Identifier: GPL-3.0-or-later
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]


class SetupTests(unittest.TestCase):
    def run_setup(self, config, *args):
        cmd = [sys.executable, "-S", "-B", str(ROOT / "setup_codex.py")]
        if config is not None:
            cmd.extend(["--config", str(config)])
        cmd.extend(args)
        return subprocess.run(cmd, capture_output=True, text=True, timeout=10)

    def test_preserves_config_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "config.toml"
            original = '# settings\n[mcp_servers.existing]\ncommand = "example"\n'
            config.write_text(original, encoding="utf-8")
            res = self.run_setup(config)
            self.assertEqual(res.returncode, 0, res.stderr)
            first = config.read_bytes()
            parsed = tomllib.loads(first.decode())
            self.assertEqual(parsed["mcp_servers"]["existing"]["command"], "example")
            self.assertIn("astra_blender_bridge", parsed["mcp_servers"])
            backups = list(config.parent.glob("*backup*"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_text(), original)
            self.assertEqual(self.run_setup(config).returncode, 0)
            self.assertEqual(first, config.read_bytes())

    def test_conflicting_entry_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "config.toml"
            config.write_text('[mcp_servers.astra_blender_bridge]\ncommand = "other"\n', encoding="utf-8")
            original = config.read_bytes()
            self.assertNotEqual(self.run_setup(config).returncode, 0)
            self.assertEqual(original, config.read_bytes())

    def test_check_does_not_write(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "config.toml"
            self.assertEqual(self.run_setup(config, "--check").returncode, 0)
            self.assertFalse(config.exists())

    def test_recovery_requires_explicit_valid_executable_and_preserves_config(self):
        with tempfile.TemporaryDirectory(prefix="aiball setup ") as folder:
            config = Path(folder) / "config.toml"
            executable = Path(folder) / ("blender.exe" if sys.platform == "win32" else "blender")
            self.assertNotEqual(self.run_setup(config, "--enable-recovery", str(executable)).returncode, 0)
            self.assertFalse(config.exists())
            executable.touch(mode=0o700)
            args = ("--port", "8767", "--enable-recovery", str(executable))
            self.assertEqual(self.run_setup(config, *args, "--check").returncode, 0)
            self.assertFalse(config.exists())
            self.assertEqual(self.run_setup(config, *args).returncode, 0)
            entry = tomllib.loads(config.read_text())["mcp_servers"]["astra_blender_bridge"]
            self.assertEqual(entry["args"][1:], list(args))
            self.assertEqual(self.run_setup(config, *args).returncode, 0)
            self.assertEqual(self.run_setup(config, "--remove").returncode, 0)

    def test_codex_remove_owned_only_and_preserves_unrelated(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "config.toml"
            original = '# top comment\n[mcp_servers.existing]\ncommand = "example"\nargs = ["--flag"]\n'
            config.write_text(original, encoding="utf-8")
            self.assertEqual(self.run_setup(config).returncode, 0)

            rem = self.run_setup(config, "--remove")
            self.assertEqual(rem.returncode, 0, rem.stderr)
            parsed = tomllib.loads(config.read_text(encoding="utf-8"))
            self.assertEqual(parsed["mcp_servers"]["existing"]["command"], "example")
            self.assertNotIn("astra_blender_bridge", parsed["mcp_servers"])

            # Removing again when absent exits cleanly without error.
            rem2 = self.run_setup(config, "--uninstall")
            self.assertEqual(rem2.returncode, 0, rem2.stderr)

    def test_codex_refuses_removing_unowned_entry(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "config.toml"
            config.write_text('[mcp_servers.astra_blender_bridge]\ncommand = "custom_server"\n', encoding="utf-8")
            original = config.read_bytes()
            rem = self.run_setup(config, "--remove")
            self.assertNotEqual(rem.returncode, 0)
            self.assertEqual(config.read_bytes(), original)

    def test_claude_code_add_idempotent_conflict_and_remove(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "claude.json"
            original = {
                "theme": "dark",
                "mcpServers": {
                    "other_tool": {"command": "other", "args": ["run"]},
                },
            }
            config.write_text(json.dumps(original, indent=2), encoding="utf-8")

            add_res = self.run_setup(config, "--client", "claude-code", "--port", "8768")
            self.assertEqual(add_res.returncode, 0, add_res.stderr)
            data = json.loads(config.read_text(encoding="utf-8"))
            self.assertEqual(data["theme"], "dark")
            self.assertEqual(data["mcpServers"]["other_tool"], {"command": "other", "args": ["run"]})
            entry = data["mcpServers"]["astra_blender_bridge"]
            self.assertTrue(Path(entry["args"][0]).name == "mcp_server.py")
            self.assertEqual(entry["args"][1:], ["--port", "8768"])

            # Idempotent re-run.
            self.assertEqual(self.run_setup(config, "--client", "claude-code", "--port", "8768").returncode, 0)

            # Different port refuses overwrite.
            self.assertNotEqual(self.run_setup(config, "--client", "claude-code", "--port", "8769").returncode, 0)

            # Safe removal removes only owned entry.
            rem_res = self.run_setup(config, "--client", "claude-code", "--remove")
            self.assertEqual(rem_res.returncode, 0, rem_res.stderr)
            after = json.loads(config.read_text(encoding="utf-8"))
            self.assertEqual(after["theme"], "dark")
            self.assertIn("other_tool", after["mcpServers"])
            self.assertNotIn("astra_blender_bridge", after["mcpServers"])

            # Unowned entry is not removed.
            after["mcpServers"]["astra_blender_bridge"] = {"command": "custom", "args": []}
            config.write_text(json.dumps(after), encoding="utf-8")
            self.assertNotEqual(self.run_setup(config, "--client", "claude-code", "--remove").returncode, 0)

    def test_generic_prints_detected_paths_without_writing(self):
        with tempfile.TemporaryDirectory() as folder:
            unused = Path(folder) / "should_not_exist"
            res = self.run_setup(unused, "--client", "generic", "--port", "8771")
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertFalse(unused.exists())
            self.assertIn(str((ROOT / "mcp_server.py").resolve()), res.stdout)
            self.assertIn("--port", res.stdout)
            self.assertIn("8771", res.stdout)

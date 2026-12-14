import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ModelSelectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="whispertype-model-test-")
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        engine = root / "engine"
        engine.write_text('#!/usr/bin/env python3\nimport json, os\nprint(json.dumps({"backend": os.environ.get("WHISPERTYPE_BACKEND"), "model": os.environ.get("WHISPERTYPE_CLOUD_MODEL"), "language": os.environ.get("WHISPERTYPE_LANGUAGE")}))\n')
        engine.chmod(0o700)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("WHISPERTYPE_")}
        self.env.update(XDG_RUNTIME_DIR=str(root / "run"), WHISPERTYPE_ENGINE=str(engine), WHISPERTYPE_AUTO_BACKENDS="codex")

    def run_cli(self, *args, input=None):
        return subprocess.run([str(ROOT / "whispertype"), *args], input=input,
                              capture_output=True, text=True, env=self.env, timeout=5)

    def test_picker_has_only_online_profiles(self):
        result = self.run_cli("models", input="6\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        output = result.stdout + result.stderr
        self.assertIn("Auto · fastest available online backend", output)
        self.assertIn("Codex", output)
        self.assertNotIn("Farsi", output)
        self.assertNotIn("local GPU", output)
        self.assertIn("Whisper Large v3 Turbo · OpenRouter", output)
        self.assertNotIn('"backend"', result.stdout)

    def test_start_without_a_selection_uses_auto(self):
        result = self.run_cli("start")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["backend"], "codex")

    def test_menu_accepts_auto_without_renumbering_existing_profiles(self):
        result = self.run_cli("menu", input="A\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout.splitlines()[-1])["backend"], "codex")

    def test_named_auto_uses_configured_order(self):
        result = self.run_cli("model", "auto")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["backend"], "codex")

    def test_named_slash_and_numbered_selection_agree(self):
        for args, answer in [(("model", "codex"), None), (("/model", "codex"), None),
                             (("models",), "2\n"), (("2",), None)]:
            with self.subTest(args=args):
                result = self.run_cli(*args, input=answer)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout.splitlines()[-1])["backend"], "codex")

    def test_all_selectors_change_the_same_running_session(self):
        # Stand in for the microphone while exercising the real launcher and switch channel.
        engine = Path(self.env["WHISPERTYPE_ENGINE"])
        engine.write_text("""#!/usr/bin/env python3
import json, os, signal
from pathlib import Path
from engine_selection import accept_selections

def select(backend, model):
    state = Path(os.environ["WHISPERTYPE_STATE_DIR"]) / "engine.json"
    state.write_text(json.dumps({"backend": backend, "model": model}))
    return backend

with accept_selections(select, "openrouter", os.environ["WHISPERTYPE_CLOUD_MODEL"]):
    signal.pause()
""")
        self.env["PYTHONPATH"] = str(ROOT / "Linux")
        started = self.run_cli("3", "--background")
        self.assertEqual(started.returncode, 0, started.stderr)
        self.addCleanup(self.run_cli, "stop")
        initial = json.loads(self.run_cli("status", "--json").stdout)
        self.assertEqual(initial["backend"], "openrouter")
        for args, answer, expected in [
            (("2",), None, "codex"),
            (("menu",), "1\n6\n", "openrouter"),
            (("codex",), None, "codex"),
            (("/model", "whisper"), None, "openrouter"),
            (("model", "codex", "--background"), None, "codex"),
        ]:
            with self.subTest(args=args):
                result = self.run_cli(*args, input=answer)
                self.assertEqual(result.returncode, 0, result.stderr)
                state = json.loads(self.run_cli("status", "--json").stdout)
                self.assertEqual(state["pid"], initial["pid"])
                self.assertEqual(state["backend"], expected)

    def test_medium_is_refused_because_it_is_local(self):
        result = self.run_cli("model", "medium")
        self.assertEqual(result.returncode, 2)
        self.assertIn("Local Whisper transcription is disabled", result.stderr)
        self.assertNotIn('"backend"', result.stdout)

    def test_background_start_fails_when_engine_exits_before_ready(self):
        engine = Path(self.temp.name) / "failing-engine"
        engine.write_text('#!/bin/sh\necho "sign-in unavailable" >&2\nexit 1\n')
        engine.chmod(0o700)
        self.env["WHISPERTYPE_ENGINE"] = str(engine)
        result = self.run_cli("start", "--background")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("sign-in unavailable", result.stderr)
        status = self.run_cli("status", "--json")
        self.assertFalse(json.loads(status.stdout)["running"])

    def test_menu_reopens_after_engine_startup_failure(self):
        engine = Path(self.temp.name) / "failing-engine"
        engine.write_text('#!/bin/sh\necho "sign-in unavailable" >&2\nexit 1\n')
        engine.chmod(0o700)
        self.env["WHISPERTYPE_ENGINE"] = str(engine)
        result = self.run_cli("menu", input="2\n6\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("sign-in unavailable", result.stderr)
        self.assertGreaterEqual(result.stderr.count("1) Parakeet · OpenRouter"), 2)

    def test_vc_opens_controls_even_with_backend_configured(self):
        alias = Path(self.temp.name) / "vc"
        alias.symlink_to(ROOT / "whispertype")
        self.env["WHISPERTYPE_BACKEND"] = "codex"
        result = subprocess.run([str(alias)], input="6\n", capture_output=True,
                                text=True, env=self.env, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Stop dictation", result.stderr)
        self.assertNotIn('"backend"', result.stdout)

    def test_vc_2_starts_codex(self):
        alias = Path(self.temp.name) / "vc"
        alias.symlink_to(ROOT / "whispertype")
        result = subprocess.run([str(alias), "2"], capture_output=True,
                                text=True, env=self.env, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["backend"], "codex")

    def test_numbered_online_profiles_match_menu_order(self):
        for number, backend, model in [("1", "openrouter", "nvidia/parakeet-tdt-0.6b-v3"),
                                       ("3", "openrouter", "openai/whisper-large-v3-turbo")]:
            for args, answer in [((number,), None), (("menu",), number + "\n")]:
                with self.subTest(number=number, args=args):
                    result = self.run_cli(*args, input=answer)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    actual = json.loads(result.stdout.splitlines()[-1])
                    self.assertEqual(actual, {"backend": backend, "model": model, "language": None})

    def test_local_numbered_profiles_are_refused(self):
        for number in ("4", "5"):
            with self.subTest(number=number):
                result = self.run_cli(number)
                self.assertEqual(result.returncode, 2)
                self.assertIn("local transcription is disabled", result.stderr)
                self.assertNotIn('"backend"', result.stdout)

    def test_named_whisper_selects_openrouter_turbo(self):
        for name in ("whisper", "turbo"):
            result = self.run_cli("model", name)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), {
                "backend": "openrouter", "model": "openai/whisper-large-v3-turbo", "language": None})

    def test_unknown_model_is_rejected_without_starting_an_engine(self):
        result = self.run_cli("model", "not-a-model")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("codex", result.stderr)
        self.assertNotIn('"backend"', result.stdout)


if __name__ == "__main__":
    unittest.main()

from pathlib import Path
import json
import unittest
import builder_loopx


class Harness(unittest.TestCase):
    run_dir = Path("run")
    work = Path("app")

    def test_worker_profiles(self):
        for arm in ("plain", "turn", "heartbeat"):
            env = builder_loopx.settings(
                arm, self.run_dir, self.work, self.run_dir, "model", "high"
            )
            self.assertEqual(env["LOOPX_EXECUTION_MODE"], arm)
            self.assertEqual(env["LOOPX_CODEX_SANDBOX"], "workspace-write")
            self.assertEqual(
                bool(json.loads(env["LOOPX_VALIDATION_COMMAND_JSON"])), arm == "turn"
            )
            self.assertNotIn("OPENAI_API_KEY", env)

    def test_cumulative_usage(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "sessions"
            folder.mkdir()
            self.assertIsNone(builder_loopx.usage(root))

            def event(n):
                return (
                    json.dumps(
                        dict(
                            type="event_msg",
                            payload=dict(
                                type="token_count",
                                info=dict(
                                    total_token_usage=dict(
                                        input_tokens=n,
                                        cached_input_tokens=1,
                                        output_tokens=2,
                                    )
                                ),
                            ),
                        )
                    )
                    + "\n"
                )

            (folder / "a.jsonl").write_text(event(10) + event(20))
            (folder / "b.jsonl").write_text(event(5))
            self.assertEqual(
                builder_loopx.usage(root),
                dict(
                    input_tokens=25,
                    cached_input_tokens=2,
                    output_tokens=4,
                    tool_calls=0,
                    sessions=2,
                ),
            )
            (folder / "b.jsonl").write_text("incomplete")
            self.assertIsNone(builder_loopx.usage(root))

    def test_heartbeat_scope(self):
        import os
        import subprocess

        shim = Path(builder_loopx.__file__).with_name("heartbeat_codex.sh")
        env = dict(
            os.environ,
            BUILDER_CODEX="echo",
            LOOPX_TURN="w1",
            LOOPX_WAKE_LOG_DIR="logs",
            LOOPX_CODEX_CONTEXT_DIR="context",
        )

        def command(*args):
            return subprocess.check_output(
                ["sh", shim, *args], env=env, text=True
            ).split()

        self.assertEqual(command("--version"), ["--version"])
        args = command("exec", "--sandbox", "workspace-write", "-")
        self.assertEqual(
            [args[i + 1] for i, x in enumerate(args) if x == "--add-dir"],
            ["context", "logs/w1/decisions"],
        )
        self.assertEqual(args[-3:], ["--sandbox", "workspace-write", "-"])

    def test_seeded_entry(self):
        from unittest.mock import patch

        for arm in ("plain", "turn", "heartbeat"):
            env = builder_loopx.settings(
                arm, self.run_dir, self.work, self.run_dir, "model", "high"
            )
            with patch("subprocess.check_output", return_value=b'{"ok":true}') as call:
                builder_loopx.bootstrap(env)
                self.assertEqual(call.call_count, 0 if arm == "plain" else 3)
                for item in call.call_args_list:
                    args = item.args[0]
                    self.assertIn("--registry", args)
                    self.assertIn("--runtime-root", args)
                    if "bootstrap" in args:
                        self.assertIn("--no-global-sync", args)

    def test_exit_zero_without_delivery_and_login_cleanup(self):
        import tempfile
        from types import SimpleNamespace
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = SimpleNamespace(
                source=root / "loopx",
                revision="pin",
                workspace=root / "work",
                run=root / "run",
                arm="plain",
                auth=root / "login",
                model="example",
                effort="high",
                seconds=2,
            )
            args.auth.write_text("test")
            with (
                patch("shutil.which", return_value="command"),
                patch("subprocess.check_output", side_effect=["pin", "", "version"]),
                patch("subprocess.run"),
                patch("subprocess.Popen") as start,
                patch.object(builder_loopx.build, "cases", return_value=[]),
            ):
                worker = start.return_value.__enter__.return_value
                worker.poll.return_value = worker.returncode = 0
                with self.assertRaisesRegex(RuntimeError, "no timely final"):
                    builder_loopx.execute(args)
            self.assertFalse((args.run / "state/profile/auth.json").is_symlink())
            self.assertEqual(args.auth.read_text(), "test")
            self.assertFalse((args.run / "final").exists())

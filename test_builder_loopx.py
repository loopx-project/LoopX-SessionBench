from pathlib import Path
import json
import os
import sys
from unittest.mock import patch
from types import SimpleNamespace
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

    def test_route_across_resumed_contexts(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "sessions"
            directory.mkdir()
            wanted = ("selected", "high")

            def context(model, effort):
                return (
                    json.dumps(
                        dict(
                            type="turn_context",
                            payload=dict(model=model, effort=effort),
                        )
                    )
                    + "\n"
                )

            counts = dict(input_tokens=20, cached_input_tokens=10, output_tokens=2)
            tokens = json.dumps(
                dict(
                    type="event_msg",
                    payload=dict(
                        type="token_count", info=dict(total_token_usage=counts)
                    ),
                )
            )
            for observations, ok in [
                ("", False),
                (context(*wanted), True),
                (context("different", "high") + context(*wanted), False),
                (context(*wanted) + context("selected", "low"), False),
            ]:
                (directory / "a.jsonl").write_text(observations + tokens)
                self.assertIs(
                    builder_loopx.usage(Path(tmp), wanted)["route_matches"], ok
                )

    def test_heartbeat_scope(self):
        import subprocess

        shim = Path(builder_loopx.__file__).with_name("heartbeat_codex.sh")
        env = dict(
            os.environ,
            BUILDER_CODEX="echo",
            LOOPX_EXECUTION_MODE="heartbeat",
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
        env["LOOPX_TASK_STAGE"] = "plan"
        self.assertNotIn(
            "--add-dir", command("exec", "--sandbox", "workspace-write", "-")
        )

    def test_seeded_entry(self):

        for arm in ("plain", "turn", "heartbeat"):
            env = builder_loopx.settings(
                arm, self.run_dir, self.work, self.run_dir, "model", "high"
            )
            with patch("subprocess.check_output", return_value=b'{"ok":true}') as call:
                env["LOOPX_TASK_ENTRY"] = "seeded-todo"
                builder_loopx.bootstrap(env, 3)
                self.assertEqual(call.call_count, 0 if arm == "plain" else 3)
                for item in call.call_args_list:
                    args = item.args[0]
                    self.assertIn("--registry", args)
                    self.assertIn("--runtime-root", args)
                    if "bootstrap" in args:
                        self.assertIn("--no-global-sync", args)

    def test_api_requires_a_scoped_endpoint_and_login(self):
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = SimpleNamespace(
                source=root / "loopx",
                revision="pin",
                workspace=root / "work",
                run=root / "run",
                arm="plain",
                auth=None,
                model="example",
                effort="high",
            )
            for url, key in [
                ("https://example.invalid", ""),
                ("http://example.invalid", "example"),
                ("http://127.0.0.1.example.invalid", "example"),
                ("https://user@example.invalid", "example"),
            ]:
                with (
                    patch.dict(os.environ, OPENAI_BASE_URL=url, OPENAI_API_KEY=key),
                    patch("shutil.which", return_value="command"),
                    patch("subprocess.check_output", side_effect=["pin", ""]),
                ):
                    with self.assertRaisesRegex(ValueError, "endpoint"):
                        builder_loopx.execute(args)
            self.assertFalse(args.run.exists())

    def test_exit_zero_without_delivery_and_login_cleanup(self):
        import tempfile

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

            def plain(env, args):
                env.update(
                    LOOPX_TASK_ENTRY="seeded-todo",
                    LOOPX_BENCHMARK_WORKLOAD_CLASS="routine_smoke",
                    LOOPX_ITERATION_CONTEXT="fresh",
                    LOOPX_CONTEXT_DELIVERY="off",
                )
                return 0, 6

            args.allow_frontier_model = []
            args.turn_timeout = None
            with (
                patch("shutil.which", return_value="command"),
                patch("subprocess.check_output", side_effect=["pin", "", "version"]),
                patch("subprocess.run"),
                patch.object(builder_loopx, "configure", side_effect=plain),
                patch.object(builder_loopx, "launch", return_value=(None, 0)),
                patch.object(sys, "path", sys.path[:]),
                patch.object(builder_loopx.build, "cases", return_value=[]),
            ):
                with self.assertRaisesRegex(RuntimeError, "no timely final"):
                    builder_loopx.execute(args)
            self.assertFalse((args.run / "state/profile/auth.json").is_symlink())
            self.assertEqual(args.auth.read_text(), "test")
            self.assertFalse((args.run / "final").exists())


@unittest.skipUnless(os.getenv("SESSIONBENCH_LOOPX"), "requires LoopX source")
class SharedRunner(unittest.TestCase):
    def setUp(self):
        from tempfile import TemporaryDirectory

        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = Path(os.environ["SESSIONBENCH_LOOPX"]).resolve()
        paths = patch.object(sys, "path", [str(self.source), *sys.path])
        paths.start()
        self.addCleanup(paths.stop)

    def profile(self, arm, **overrides):
        args = SimpleNamespace(
            arm=arm,
            task_entry=None,
            allow_frontier_model=[],
            workload_class=None,
            iteration_context=None,
            context_delivery=None,
            replan_after_turns=None,
            turn_timeout=None,
            seconds=1200,
        )
        vars(args).update(overrides)
        env = builder_loopx.settings(
            arm, self.source, self.root, self.root, "model", "high"
        )
        env["LOOPX_CLI"] = "loopx"
        reserve, replan = builder_loopx.configure(env, args)
        return env, reserve, replan

    def test_qualification_is_a_separate_opt_in(self):
        from benchmark.runtime import codex

        env, _, _ = self.profile("turn")
        self.assertEqual(
            env[codex.LOOPX_BENCHMARK_WORKLOAD_CLASS_ENV],
            codex.resolve_benchmark_workload_class(None, env={}),
        )
        with self.assertRaisesRegex(ValueError, "unrecognized_non_frontier_model"):
            self.profile("turn", workload_class="systems_reasoning")
        env, _, _ = self.profile(
            "turn", workload_class="systems_reasoning", allow_frontier_model=["model"]
        )
        self.assertEqual(env["MODEL_NAME"], "model")
        self.assertEqual(codex.parse_frontier_allowlist_env(env), ("model",))

    def test_defaults_and_overrides(self):
        from benchmark.runtime.codex import Execution, DEFAULT_REPLAN_AFTER_TURNS
        from benchmark.runtime.scheduler import phase_work_reserve

        for arm in ("plain", "turn", "heartbeat"):
            env, reserve, replan = self.profile(arm)
            expected = Execution(
                mode=arm, validation_command=("check",) if arm == "turn" else ()
            )
            self.assertEqual(env["LOOPX_TASK_ENTRY"], expected.task_entry)
            self.assertEqual(env["LOOPX_ITERATION_CONTEXT"], expected.context)
            self.assertEqual(env["LOOPX_CONTEXT_DELIVERY"], expected.context_delivery)
            self.assertEqual(reserve, phase_work_reserve(arm))
            self.assertEqual(replan, DEFAULT_REPLAN_AFTER_TURNS)
            with patch("subprocess.check_output", return_value=b'{"ok":true}') as run:
                builder_loopx.bootstrap(env, replan)
                self.assertEqual(run.call_count, 2 if arm != "plain" else 0)
        env, _, n = self.profile(
            "heartbeat",
            task_entry="seeded-todo",
            iteration_context="fresh",
            replan_after_turns=2,
            context_delivery="off",
        )
        self.assertEqual(
            (
                env["LOOPX_TASK_ENTRY"],
                env["LOOPX_ITERATION_CONTEXT"],
                env["LOOPX_CONTEXT_DELIVERY"],
                n,
            ),
            ("seeded-todo", "fresh", "off", 2),
        )
        for arm, kwargs in [
            ("plain", dict(task_entry="loopx-planned")),
            ("turn", dict(context_delivery="on")),
            ("heartbeat", dict(turn_timeout=1100)),
            ("turn", dict(seconds=0)),
        ]:
            with self.assertRaises(ValueError):
                self.profile(arm, **kwargs)

    def write_plan(self, env, status="ready", verified=True, mismatched=False):
        plan = dict(status=status, state_readback_verified=verified, todo_ids=["one"])
        Path(env["LOOPX_PLANNING_RESULT"]).write_text(json.dumps(plan))
        receipt = Path(env["LOOPX_WAKE_LOG_DIR"]) / "wake-test" / "receipt.json"
        receipt.parent.mkdir(parents=True, exist_ok=True)
        receipt.write_text(json.dumps(dict(planning={} if mismatched else plan)))

    def test_real_dispatch_and_shared_deadline(self):
        from unittest.mock import Mock

        trial = Mock(work=self.root, run=self.root)
        trial.left.return_value = 900
        for arm in ("turn", "heartbeat", "plain"):
            env, reserve, _ = self.profile(arm)

            def plan(*args, **kwargs):
                child = kwargs["env"]
                self.assertEqual(child["LOOPX_TASK_STAGE"], "plan")
                self.assertEqual(float(child["LOOPX_PHASE_DEADLINE_EPOCH"]), 1900)
                self.assertEqual(child["LOOPX_CODEX_TURN_TIMEOUT_SEC"], "120")
                self.assertEqual(
                    child["LOOPX_PHASE_DEADLINE_EPOCH"],
                    env["LOOPX_PHASE_DEADLINE_EPOCH"],
                )
                self.write_plan(child)

            with (
                patch("time.time", return_value=1000),
                patch("subprocess.run", side_effect=plan) as run,
                patch("subprocess.Popen") as start,
            ):
                builder_loopx.launch(trial, env, self.root, reserve, 120, None)
                cmd = start.call_args.args[0]
                self.assertNotIn("LOOPX_TASK_STAGE", env)
                self.assertEqual(
                    float(env["LOOPX_PHASE_DEADLINE_EPOCH"]) - reserve, 1900
                )
                self.assertEqual(env["LOOPX_CODEX_TURN_TIMEOUT_SEC"], "120")
                self.assertEqual(run.called, arm != "plain")
                if arm == "plain":
                    self.assertIn("benchmark.runtime.worker", cmd)
                else:
                    self.assertIn("--wake-cmd", cmd)
                    self.assertIn(
                        "benchmark.runtime.worker", cmd[cmd.index("--wake-cmd") + 1]
                    )
                    self.assertEqual("--wake-host-failure" in cmd, arm == "heartbeat")

    def test_only_a_sealed_final_stops_new_wakes(self):
        import subprocess
        from unittest.mock import Mock

        run = self.root / "operator's run"
        run.mkdir()
        trial = Mock(run=run, work=self.root)
        trial.left.return_value = 900
        for arm in ("turn", "heartbeat"):
            env, reserve, _ = self.profile(arm, task_entry="seeded-todo")
            with (
                patch("subprocess.Popen") as start,
                patch.object(sys, "executable", "true"),
            ):
                builder_loopx.launch(trial, env, self.root, reserve, None, None)
            cmd = start.call_args.args[0]
            wake = ["sh", "-c", cmd[cmd.index("--wake-cmd") + 1]]
            stop = int(cmd[cmd.index("--wake-stop-exit-code") + 1])
            (run / "checkpoint.mjs").touch()
            (self.root / "final.mjs").touch()
            self.assertEqual(subprocess.run(wake).returncode, 0)
            (run / "final.mjs").touch()
            self.assertEqual(subprocess.run(wake).returncode, stop)
            (run / "final.mjs").unlink()

    def test_unverified_or_blocked_plan_stops(self):
        from unittest.mock import Mock

        trial = Mock(work=self.root, run=self.root)
        trial.left.return_value = 600
        env, reserve, _ = self.profile("turn")
        for status, verified, mismatched in (
            ("ready", True, True),
            ("blocked", True, False),
            ("ready", False, False),
            ("unknown", True, False),
        ):

            def plan(*args, **kwargs):
                self.write_plan(kwargs["env"], status, verified, mismatched)

            with (
                patch("subprocess.run", side_effect=plan),
                patch("subprocess.Popen") as start,
            ):
                with self.assertRaises(RuntimeError):
                    builder_loopx.launch(trial, env, self.root, reserve, None, None)
                start.assert_not_called()

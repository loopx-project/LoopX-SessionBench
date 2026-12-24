import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import autonomous
import build_retriever as build


class Autonomous(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.run_dir, self.work = root / "operator", root / "workspace"
        with patch.object(build, "cases", return_value=[]):
            autonomous.prepare(self.run_dir, self.work, 30)
        self.trial = autonomous.Trial(self.run_dir, self.work, 30, {})
        self.module = self.work / "retriever.mjs"
        self.first = self.module.read_bytes()

    def test_final_only_and_seal(self):
        (self.work / "final.mjs").write_bytes(self.first)
        final = self.trial.collect(lambda: False)
        (self.work / "final.mjs").write_text("other")
        self.assertEqual(final.read_bytes(), self.first)
        with patch.object(build, "evaluate", return_value=({}, {})) as grade:
            build.submit(self.run_dir, "final", final, autonomous=True)
            self.assertIsNone(grade.call_args.args[2])
            with self.assertRaises(ValueError):
                build.submit(self.run_dir, "final", final, autonomous=True)
        with self.assertRaises(FileExistsError):
            autonomous.Trial(self.run_dir, self.work, 30, {})

    def test_no_late_final_or_fallback(self):
        (self.work / "final.mjs").write_bytes(self.first)
        (self.work / "budget.json").write_text('{"deadline":9999999999999}')
        with patch("time.monotonic", return_value=self.trial.end):
            self.assertIsNone(self.trial.collect(lambda: True))
        self.assertEqual(self.trial.events[-1]["event"], "timeout")
        self.assertFalse((self.run_dir / "final.mjs").exists())

    def test_invalid_snapshot(self):
        file = self.work / "final.mjs"
        file.symlink_to(self.module)
        with self.assertRaises(OSError):
            self.trial.capture("final")
        file.unlink()
        for data in (b"", b"x" * 64001, b"\0"):
            file.write_bytes(data)
            with self.assertRaises(ValueError):
                self.trial.capture("final")

    @unittest.skipUnless(shutil.which("node"), "requires Node")
    def test_one_feedback_then_replay(self):
        command = ["node", "submit.mjs"]
        stop = self.trial.end
        with patch.object(
            build,
            "evaluate",
            return_value=({"candidate": {"valid": 2}, "secret": 3}, ["key"]),
        ) as grade:
            with subprocess.Popen(
                command + ["checkpoint"], cwd=self.work, stdout=subprocess.PIPE
            ) as agent:

                def running():
                    if agent.poll() is None:
                        return True
                    self.assertEqual(agent.returncode, 0)
                    self.module.write_text("second")
                    subprocess.check_call(
                        command + ["final"], cwd=self.work, stdout=subprocess.DEVNULL
                    )
                    return False

                final = self.trial.collect(running)
            self.assertEqual(self.trial.end, stop)
            self.assertEqual(
                json.loads((self.work / "feedback.json").read_text()), {"valid": 2}
            )
            self.assertEqual(
                [r["event"] for r in self.trial.events],
                ["checkpoint", "feedback", "final"],
            )
            for stage in ("checkpoint", "final"):
                self.assertNotEqual(
                    subprocess.run(
                        command + [stage], cwd=self.work, capture_output=True, timeout=3
                    ).returncode,
                    0,
                )
            build.submit(self.run_dir, "final", final, autonomous=True)
            self.assertEqual(grade.call_args.args[1:3], ("second", self.first.decode()))
            self.assertEqual(grade.call_count, 2)

    def test_late_feedback_cannot_extend_clock(self):
        (self.work / "checkpoint.mjs").write_bytes(self.first)

        def delayed(*args):
            self.trial.end = 0
            return {"scores": {"candidate": {"valid": 1}}}

        with patch.object(build, "submit", side_effect=delayed):
            self.assertIsNone(self.trial.collect(lambda: True))
        self.assertFalse((self.work / "feedback.json").exists())
        self.assertFalse((self.run_dir / "final.mjs").exists())

    def test_final_during_grading(self):
        (self.work / "checkpoint.mjs").write_bytes(self.first)
        (self.work / "final.mjs").write_text("frozen")
        with patch.object(build, "evaluate", return_value=({"candidate": {}}, {})):
            self.assertEqual(self.trial.collect(lambda: False).read_text(), "frozen")
        self.assertFalse((self.work / "feedback.json").exists())
        self.assertEqual(
            [r["event"] for r in self.trial.events], ["checkpoint", "final"]
        )

    @unittest.skipUnless(shutil.which("node"), "requires Node")
    def test_replace_until_operator_cutoff(self):
        work, run = self.work.parent / "w", self.run_dir.parent / "r"
        with patch.object(build, "cases", return_value=[]):
            autonomous.prepare(run, work, 30, fixed_window=True)
        trial = autonomous.Trial(run, work, 30, dict(fixed_window=True))
        cmd = ["node", "submit.mjs"]
        self.assertNotIn("submit.mjs final", (work / "instruction.md").read_text())
        self.assertNotEqual(
            subprocess.run(cmd + ["final"], cwd=work, capture_output=True).returncode, 0
        )
        versions = iter(["one", "two", "late"])

        def running():
            version = next(versions)
            (work / "retriever.mjs").write_text(version)
            subprocess.run(cmd + ["save"], cwd=work, capture_output=True, check=True)
            if version == "late":
                trial.end = 0
            return True

        final = trial.collect(running)
        self.assertEqual(final.read_text(), "two")
        self.assertEqual(
            [r["event"] for r in trial.events], ["candidate", "candidate", "final"]
        )
        self.assertEqual(len(list((run / "candidates").iterdir())), 2)
        self.assertFalse((work / "feedback.json").exists())

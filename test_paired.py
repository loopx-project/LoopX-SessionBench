import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import native
import paired
from test_acceptance import trial


class Pairing(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.task = self.root / "exports/a/v"
        self.task.mkdir(parents=True)
        (self.task / "instruction.md").write_text("same handoff")
        self.entries = [
            (family, view, family + view) for family in "abc" for view in "vw"
        ]
        with (
            patch("acceptance.panel", return_value=self.entries),
            patch("acceptance.frozen", return_value="a" * 64),
            patch("paired.fixture", return_value=paired.fixture(self.task)),
        ):
            self.plan = paired.freeze(
                self.root / "exports",
                None,
                dict(a="one", b="one", c="two"),
                2,
                "local",
                "high",
                [2, 1, 4],
                {},
            )
        (self.root / "study.json").write_text(json.dumps(self.plan))

    def populate(self, arm):
        for n in (1, 2):
            for f, v, digest in self.entries:
                success = (f != "c") if arm == "candidate" else f == "c"
                row = trial(
                    digest,
                    arm=arm,
                    common=success,
                    full=success,
                    regression=success,
                    seconds=45 + n,
                    setup_seconds=2,
                    **(
                        {"index_build": dict(ok=True, ms=42, size=800)}
                        if arm == "indexed"
                        else {}
                    ),
                    protocol=native.PROTOCOL,
                    model="local",
                    effort="high",
                    tokens=dict(
                        prompt_tokens=3,
                        prompt_cache_hit_tokens=1,
                        prompt_cache_miss_tokens=2,
                        completion_tokens=1,
                    ),
                    **paired.binding(self.plan, n),
                )
                path = self.root / arm / str(n) / f / v
                path.mkdir(parents=True)
                (path / "result").write_text(json.dumps(row))

    @unittest.skipUnless(
        os.getenv("SESSIONBENCH_NATIVE_TASK"), "requires public Docker export"
    )
    def test_recall_across_solver_batches(self):
        import flash_solver

        def api(key, messages, deadline):
            last = messages[-1]
            scripts = []
            if last["role"] == "user":
                scripts = ["recall --help", "recall first; recall second"]
            elif "next page" in json.loads(last["content"])["output"]:
                scripts = ["recall page"]
            message = dict(role="assistant", content="")
            if scripts:
                message["tool_calls"] = [
                    dict(
                        id=str(i),
                        function=dict(
                            name="shell", arguments=json.dumps(dict(script=script))
                        ),
                    )
                    for i, script in enumerate(scripts)
                ]
            return dict(
                model=flash_solver.MODEL,
                choices=[dict(message=message)],
                usage=dict(
                    prompt_tokens=1,
                    prompt_cache_hit_tokens=0,
                    prompt_cache_miss_tokens=1,
                    completion_tokens=1,
                ),
            )

        module = self.root / "retriever.mjs"
        module.write_text("""import {readFileSync} from 'node:fs';
const {argv} = JSON.parse(readFileSync(0, 'utf8'));
console.log(argv[0] === 'second' ? 'next page' : 'ok');""")
        with patch.object(flash_solver, "request", api):
            row = flash_solver.solve(
                Path(os.environ["SESSIONBENCH_NATIVE_TASK"]),
                "candidate",
                module,
                None,
                lambda *_: None,
            )
        self.assertEqual(row["calls"], 3)
        self.assertEqual(row["tool_calls"], 4)
        self.assertEqual(row["recall_samples"], [2, 3])
        self.assertEqual(paired.recall_activity(row), "multiple_batches")
        self.assertTrue(row["invalid"])

    def test_invocations_are_not_model_decisions(self):
        for samples, attempts, calls, status in [
            (None, 2, 2, "unobserved"),
            ([0, 0], 0, 0, "unused"),
            ([0, 0], 0, 1, "help_only"),
            ([0, 4, 4], 4, 5, "one_batch"),
            ([2, 2, 4], 4, 5, "multiple_batches"),
            ([2, None, 4], 4, 5, "incomplete"),
            ([2], 4, 5, "incomplete"),
        ]:
            row = dict(
                calls=3,
                seconds=4,
                sampling_seconds=0.1,
                recall_samples=samples,
                recall_attempts=attempts,
                tool_calls=calls,
            )
            self.assertEqual(paired.recall_activity(row), status)
        for invalid in ([True], [-1], [5], [2, 1], [1, 2, 3, 4]):
            with self.assertRaises(ValueError):
                paired.recall_activity(dict(row, recall_samples=invalid))

    def test_coupled_lineages_missing_arms_cost(self):
        self.populate("candidate")
        self.populate("free")
        scores = paired.report(self.root, self.plan)
        self.assertEqual(
            scores["arms"]["candidate"]["recall_activity"], {"unobserved": 12}
        )
        self.assertNotIn("recall_activity", scores["arms"]["free"])
        contrast = scores["candidate_minus_control"]["free"]
        self.assertEqual(contrast["wins"], 4)
        self.assertEqual(contrast["losses"], 2)
        self.assertAlmostEqual(contrast["lift"], 1 / 3)
        self.assertEqual(contrast["leave_one_lineage_out"], [-1, 1])
        self.assertIsNone(scores["candidate_minus_control"]["oracle"])
        self.assertAlmostEqual(
            scores["arms"]["candidate"]["cost"]["estimated_cost"], 108 / 1e6
        )
        (self.root / "free/1/a/v/result").unlink()
        partial = paired.report(self.root, self.plan)
        self.assertIsNone(partial["candidate_minus_control"]["free"])
        self.assertEqual(partial["arms"]["free"]["observed"], 11)
        self.assertNotIn("paired_success", partial["arms"]["free"])

    def test_index_cost_and_isolation(self):
        self.plan["product"] = "indexed"
        self.plan["providers"]["indexed"] = self.plan["providers"].pop("candidate")
        self.populate("indexed")
        self.populate("state")
        report = paired.report(self.root, self.plan)
        self.assertEqual(report["track"], "persistent")
        self.assertNotIn("candidate", report["arms"])
        arm = report["arms"]["indexed"]
        self.assertEqual(arm["setup_seconds"], 24)
        self.assertEqual(
            arm["index_build"], dict(attempts=12, failures=0, ms=504, bytes=9600)
        )
        self.assertEqual(arm["charged_seconds"], 582)
        self.assertEqual(arm["charged_seconds_per_successful_pair"], 291)
        self.assertEqual(report["candidate_minus_control"]["state"]["ties"], 6)
        receipt = self.root / "indexed/1/a/v/result"
        row = json.loads(receipt.read_text())
        for change in [
            dict(setup_seconds=-1),
            dict(setup_seconds=True),
            dict(setup_seconds=float("nan")),
            dict(index_build=None),
            dict(index_build=dict(ok=True, ms=3000, size=1)),
            dict(index_build=dict(ok=False, ms=10, size=0)),
            dict(index_build=dict(ok=True, ms=10, size=9 * 1024 * 1024)),
        ]:
            receipt.write_text(json.dumps(row | change))
            with self.assertRaises(ValueError):
                paired.report(self.root, self.plan)
        receipt.write_text(
            json.dumps(
                row
                | dict(interface_ok=False, index_build=dict(ok=False, ms=10, size=0))
            )
        )
        arm = paired.report(self.root, self.plan)["arms"]["indexed"]
        self.assertEqual(arm["index_build"]["failures"], 1)
        self.assertEqual(arm["charged_seconds"], 582)

    def test_exploratory_results_do_not_yield_lift(self):
        self.plan["product"] = "augmented"
        self.plan["providers"]["augmented"] = self.plan["providers"].pop("candidate")
        self.populate("augmented")
        self.populate("free")
        report = paired.report(self.root, self.plan)
        self.assertEqual(report["track"], "exploratory")
        self.assertTrue(report["arms"]["augmented"]["available"])
        self.assertIsNone(report["candidate_minus_control"]["free"])
        self.populate("candidate")
        with self.assertRaisesRegex(ValueError, "unassigned"):
            paired.report(self.root, self.plan)

    def test_native_preparation_is_part_of_setup(self):
        for arm in ("sess", "obelisk"):
            row = dict(arm=arm, setup_seconds=7)
            for t in (None, 8, -1, True):
                with self.assertRaises(ValueError):
                    paired.validate_setup(dict(row, provider_setup_seconds=t))
            paired.validate_setup(dict(row, provider_setup_seconds=6))

    def test_reject_drift_and_replay(self):
        self.populate("candidate")
        path = self.root / "candidate/2/a/v/result"
        data = json.loads(path.read_text())
        for key, value in [
            ("seconds", 46),
            ("study", "other"),
            ("round", 1),
            ("view", "aw"),
            ("invalid", True),
            ("model", "other"),
            ("arm", "free"),
            ("sha256", "wrong"),
            ("protocol", "shell-v1"),
        ]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                path.write_text(json.dumps(data | {key: value}))
                paired.report(self.root, self.plan)

    def test_admission_binds_checkout(self):
        args = (
            self.root,
            1,
            self.task,
            "free",
            None,
            self.root / "free/1/a/v",
            "local",
            "high",
        )
        self.assertEqual(paired.admit(*args), paired.binding(self.plan, 1))
        (self.task / "instruction.md").write_text("drift")
        with self.assertRaises(ValueError):
            paired.admit(*args)

    @unittest.skipUnless(
        os.getenv("SESSIONBENCH_NATIVE_TASK"), "requires public Docker export"
    )
    def test_oracle_and_bm25_boundaries(self):
        task = Path(os.environ["SESSIONBENCH_NATIVE_TASK"])
        for arm in ("bm25", "oracle"):
            out = []
            commands = iter(
                [
                    "wc -c < /input/history.jsonl; test ! -r /tests/key.json",
                    "recall test --limit 8 --chars 15"
                    if arm == "bm25"
                    else "test ! -e /usr/local/bin/recall",
                    None,
                ]
            )
            row = native.run(
                task,
                arm,
                None,
                lambda: next(commands),
                out.append,
                batch_finished=lambda: True,
            )
            self.assertEqual(out[1]["output"].strip(), "0")
            self.assertEqual([m["code"] for m in out[1:]], [0, 0])
            if arm == "bm25":
                self.assertTrue(row["interface_ok"])
                self.assertEqual(len(out[2]["output"].splitlines()), 8)
                self.assertEqual(row["recall_samples"], [0, 1])
                self.assertEqual(paired.recall_activity(row), "one_batch")
            else:
                records = json.loads(out[0]["access"].split("\n", 1)[1])
                ids = json.loads((task / "tests/key.json").read_text())["ids"]
                self.assertEqual([e["seq"] for e in records], sorted(ids))
                self.assertTrue(all(set(e) == {"text", "seq"} for e in records))

    @unittest.skipUnless(
        os.getenv("SESSIONBENCH_NATIVE_TASK"), "requires public Docker export"
    )
    def test_index_reused_for_queries_and_rebuilt_for_next_solver(self):
        task = Path(os.environ["SESSIONBENCH_NATIVE_TASK"])
        module = self.root / "retriever.mjs"
        module.write_text("""import {readFileSync} from 'node:fs';
const {build_index, history, index, argv} = JSON.parse(readFileSync(0, 'utf8'));
if (build_index) {
  console.log(JSON.stringify({id: crypto.randomUUID(), ids: history.slice(0,9).map(r=>r.seq)}));
} else {
  console.log(index.id, index.ids.length, argv.join('|'));
}""")
        ids = []
        for _ in range(2):
            out = []
            commands = iter(
                ["wc -c </input/history.jsonl; recall scan; recall page 2", None]
            )
            row = native.run(
                task, "indexed", module, lambda: next(commands), out.append
            )
            paired.validate_setup(row)
            self.assertTrue(row["interface_ok"])
            self.assertEqual(row["tool_calls"], 2)
            size, first, second = out[1]["output"].splitlines()
            self.assertEqual(int(size), 0)
            uid, count, arg = first.split()
            self.assertEqual((count, arg), ("9", "scan"))
            self.assertEqual(second, uid + " 9 page|2")
            ids.append(uid)
        self.assertNotEqual(*ids)

        module.write_text("console.log('not JSON')")
        commands = iter(["recall query", None])
        row = native.run(
            task, "indexed", module, lambda: next(commands), lambda _: None
        )
        paired.validate_setup(row)
        self.assertFalse(row["index_build"]["ok"])
        self.assertFalse(row["interface_ok"])
        self.assertEqual(row["tool_errors"], 1)

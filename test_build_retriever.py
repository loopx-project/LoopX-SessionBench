import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import build_retriever as challenge


class Challenge(unittest.TestCase):
    def test_groups(self):
        rows = challenge.groups()
        for r in rows:
            self.assertEqual(
                len({x["stage"] for x in rows if x["family"] == r["family"]}), 1
            )
        self.assertEqual(
            {r["stage"] for r in rows if r["family"] == "current-cup"}, {"final"}
        )
        with TemporaryDirectory() as tmp, patch.object(challenge, "ROOT", Path(tmp)):
            (Path(tmp) / "groups.json").write_text(
                json.dumps(dict(develop=["a"], checkpoint=["a"], final=[]))
            )
            with self.assertRaisesRegex(ValueError, "repeated family"):
                challenge.groups()

    def test_submission_order_and_isolation(self):
        with (
            TemporaryDirectory() as tmp,
            patch.object(
                challenge, "evaluate", return_value=({"aggregate": 0}, ["secret"])
            ) as evaluate,
        ):
            run = Path(tmp) / "run"
            challenge.init(run)
            work = run / "workspace"
            data = json.loads((work / "develop.json").read_text())
            self.assertEqual(
                [e["input"] for e in data],
                [d for _, d, _ in challenge.cases("develop")],
            )
            self.assertEqual(
                set(work.iterdir()),
                {
                    work / f
                    for f in (
                        "develop.json",
                        "instruction.md",
                        "retriever.mjs",
                        "check.mjs",
                    )
                },
            )
            module = work / "retriever.mjs"
            with self.assertRaises(ValueError):
                challenge.submit(run, "final", module)
            packet = challenge.submit(run, "checkpoint", module)
            self.assertNotIn("secret", str(packet))
            with self.assertRaises(ValueError):
                challenge.submit(run, "checkpoint", module)
            module.write_text("throw Error()")
            with self.assertRaises(ValueError):
                challenge.submit(run, "checkpoint", module)
            with patch.object(challenge, "fingerprint", return_value="changed"):
                with self.assertRaises(ValueError):
                    challenge.submit(run, "final", module)
            last = challenge.submit(run, "final", module)
            self.assertNotEqual(packet["sha256"], last["sha256"])
            self.assertEqual(evaluate.call_count, 2)

    def test_family_weight_and_invalid_outputs(self):
        row, data, gold = next(challenge.cases("final"))
        for ids in [None, [True], [1, 1], [0], {}, [1, 2, 3, 4, 5, 6]]:
            self.assertFalse(challenge.score(row, data, gold, ids)["valid"])
        good = challenge.score(
            row, data, gold, [m["seq"] for m in challenge.bench.evidence(gold)]
        )
        bad = dict(good, complete=False, recall=0)
        scores = challenge.summary([good, bad, dict(good, family="another")])
        self.assertEqual(scores["family_recall"], 0.75)
        self.assertEqual(scores["complete_families"], 1)

    @unittest.skipUnless(
        os.getenv("SESSIONBENCH_BUILD_TEST"), "requires local Node Docker image"
    )
    def test_matches_development_file_entrypoint(self):
        source = """
import { pathToFileURL } from 'node:url';
import { readFileSync } from 'node:fs';
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  console.log(JSON.stringify([JSON.parse(readFileSync(0, 'utf8')).seq]));
}
"""
        self.assertEqual(challenge.run_module(source, {"seq": 11}), [11])

    @unittest.skipUnless(
        os.getenv("SESSIONBENCH_BUILD_TEST"), "requires local Node Docker image"
    )
    def test_sandbox(self):
        self.assertEqual(challenge.run_module("console.log('[2]')", {}), [2])
        for code in [
            "throw Error()",
            "console.log('a'.repeat(10000))",
            "console.log('invalid')",
        ]:
            self.assertIsNone(challenge.run_module(code, {}))

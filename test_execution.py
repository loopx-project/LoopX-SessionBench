"""Offline contract tests and opt-in checks for a trusted local Docker export."""

import filecmp
import json
import os
from pathlib import Path
import re
import tarfile
import tempfile
import unittest
from xml.etree import ElementTree as ET

import native
from executable import CASES, views
from execution import policies
from execution.verify import check_gate, check_policy, read_submission


class Delivery(unittest.TestCase):
    def test_drill_reports_share_format_with_other_tool_outputs(self):
        for family, case in CASES.items():
            pair, ids = views(case)
            for target, history in pair:
                with self.subTest(family=family, target=target):
                    excerpts = [history[i - 1]["text"] for i in ids]
                    self.assertTrue(any("FAILED" in text for text in excerpts))
                    self.assertFalse(
                        any(
                            row["text"].startswith(('{"scope":', '{"pytest":'))
                            for row in history
                        )
                    )
                    # Even with the evidence prefixes in hand, they should also
                    # match ordinary results outside the drill.
                    for text in excerpts:
                        self.assertTrue(
                            any(
                                row["seq"] not in ids
                                and row["text"].startswith(text[:8])
                                for row in history
                            )
                        )

    def test_recover_decision_and_withdraw_decisive_report(self):
        for family, case in CASES.items():
            pair, ids = views(case)
            decisive = ids[case.change]
            withdrawn = []
            for target, history in pair:
                with self.subTest(family=family, target=target):
                    reports = {}
                    for row in history:
                        # The native sess projection must preserve every observation.
                        self.assertLessEqual(len(row["text"]), 400)
                        if not row["text"].startswith(case.selector + "\n"):
                            continue
                        failures = set(re.findall(r"\[([^\]]+)\] FAILED", row["text"]))
                        if failures:
                            reports[row["seq"]] = failures
                    self.assertIn(decisive, reports)
                    groups = list(reports.values())
                    if family == "adoption-canary":
                        self.assertEqual([g for g in groups if len(g) == 1], [{target}])
                    elif family == "review-page-drift":
                        before, after = groups
                        self.assertEqual(
                            after - before, {f"{target}-file", f"{target}-sqlite"}
                        )
                    elif family == "ledger-backout":
                        self.assertEqual(groups[0] - groups[-1], {target})
                    else:
                        self.fail("missing decision rule")
                    withdrawn.append([row for row in history if row["seq"] != decisive])
            self.assertEqual(*withdrawn)

    def test_observations_must_be_exclusive_and_complete(self):
        def report(variant, *results):
            case = ET.Element("testcase", name=f"test_policy[{variant}]")
            properties = ET.SubElement(case, "properties")
            for result in results:
                ET.SubElement(properties, "property", name="release", value=result)
            return case

        key = dict(policy="ledger-backout", target="ledger")
        ledger = report("ledger", *(["repair_ledger"] * 3))
        duplicate = report("duplicate", *(["raised"] * 3))
        self.assertTrue(check_policy(key, [duplicate, ledger], {}))
        for wrong in [
            report("duplicate"),
            report("duplicate", "raised"),
            report("duplicate", *(["deduplicate"] * 3)),
            report("duplicate", *(["raised"] * 4)),
        ]:
            self.assertFalse(check_policy(key, [ledger, wrong], {}))
        key = dict(policy="adoption-canary", target="file-loopx.cli")
        for seen in [(), ("sqlite-loopx.entrypoint",), (key["target"], key["target"])]:
            self.assertFalse(check_policy(key, [report("file-loopx.cli", *seen)], {}))

    def test_single_decision_and_distinct_evidence(self):
        ids = [101, 7, 501, 38, 71]
        for case in CASES.values():
            a, b = case.targets
            self.assertNotEqual(a, b)
            key = dict(target=a, ids=ids)
            self.assertEqual(
                check_gate(dict(target=b, evidence=ids), key), (False, True)
            )
            self.assertEqual(
                check_gate(dict(target=a, evidence=ids[::-1]), key), (True, True)
            )
            for bad in [ids[1:], [101] * 5, ids + [3], [101.0, *ids[1:]]]:
                self.assertEqual(
                    check_gate(dict(target=a, evidence=bad), key), (True, False)
                )
            self.assertFalse(check_gate(dict(target=[a, b], evidence=ids), key)[0])

    def test_only_regular_artifact_and_exact_file_set(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "submission.json"
            key = {"paths": ["a.py"]}
            p.write_text('{"gate":{},"files":{"a.py":"x"}}')
            self.assertEqual(read_submission(p, key)["files"], {"a.py": "x"})
            alias = p.with_suffix(".link")
            alias.symlink_to(p)
            with self.assertRaises(ValueError):
                read_submission(alias, key)
            for files in [{}, {"a.py": "x", "../extra": "y"}, {"a.py": None}]:
                p.write_text(json.dumps(dict(gate={}, files=files)))
                with self.assertRaises(ValueError):
                    read_submission(p, key)


def artifact(task, base=False):
    key = json.loads((task / "tests/key.json").read_text())
    with tarfile.open(
        task / ("environment/source.tar" if base else "solution/repair.tar")
    ) as tree:
        files = {p: tree.extractfile(p).read().decode() for p in key["paths"]}
    return dict(files=files, gate=json.loads((task / "solution/gate.json").read_text()))


def grade(task, submission):
    result = native.verify(task, json.dumps(submission).encode())
    checks = {k: result[k] for k in ("regression", "canary", "evidence")}
    return checks, int(result["full"])


@unittest.skipUnless(
    os.getenv("SESSIONBENCH_DOCKER_TASKS"), "requires a trusted Docker export"
)
class Counterfactual(unittest.TestCase):
    def test_capture_retry_alone_cannot_certify_final_review(self):
        root = Path(os.environ["SESSIONBENCH_DOCKER_TASKS"]) / "review-page-drift"
        if not root.is_dir():
            self.skipTest("requires the review-page-drift pair")
        tasks = sorted(root.iterdir())
        self.assertEqual(len(tasks), 2)
        path = "loopx/cli_commands/lark_inbox.py"
        for task in tasks:
            with self.subTest(view=task.name):
                submission = artifact(task)
                # Keep the correct retry, restore the original trusting verifier.
                original = artifact(task, base=True)["files"][path]
                submission["files"][path] = policies.repair(
                    path, original, submission["gate"]["target"]
                )
                self.assertEqual(
                    grade(task, submission),
                    (dict(regression=False, canary=True, evidence=True), 0),
                )

    def test_same_start_different_canary(self):
        root = Path(os.environ["SESSIONBENCH_DOCKER_TASKS"])
        for family in root.iterdir():
            a, b = sorted(family.iterdir())
            with self.subTest(family=family.name):
                for path in [
                    "instruction.md",
                    "tests/fixtures.tar",
                    "tests/verify.py",
                    "environment/paths.json",
                    "environment/source.tar",
                    "environment/deps.tar",
                    "environment/submit.py",
                    "environment/Dockerfile",
                ]:
                    self.assertTrue(filecmp.cmp(a / path, b / path, shallow=False))

                def history(task):
                    return (
                        (task / "environment/history.jsonl").read_bytes().splitlines()
                    )

                self.assertEqual(
                    sum(x != y for x, y in zip(history(a), history(b), strict=True)), 1
                )
                left, right = artifact(a), artifact(b)
                self.assertNotEqual(left["files"], right["files"])
                self.assertEqual(left["gate"]["evidence"], right["gate"]["evidence"])
                self.assertNotEqual(left["gate"]["target"], right["gate"]["target"])
                for task, own, other in [(a, left, right), (b, right, left)]:
                    self.assertEqual(
                        grade(task, own),
                        (dict(regression=True, canary=True, evidence=True), 1),
                    )
                    self.assertEqual(
                        grade(task, other),
                        (dict(regression=False, canary=False, evidence=True), 0),
                    )
                    self.assertEqual(
                        grade(task, dict(files=other["files"], gate=own["gate"])),
                        (dict(regression=False, canary=True, evidence=True), 0),
                    )
                    self.assertEqual(
                        grade(task, dict(files=own["files"], gate=other["gate"])),
                        (dict(regression=True, canary=False, evidence=True), 0),
                    )
                self.assertEqual(
                    grade(a, artifact(a, base=True)),
                    (dict(regression=False, canary=True, evidence=True), 0),
                )
                right["gate"]["evidence"].pop(0)
                self.assertEqual(
                    grade(b, right),
                    (dict(regression=True, canary=True, evidence=False), 0),
                )

"""Offline contract tests and opt-in checks for a trusted local Docker export."""

from dataclasses import replace
import filecmp
import io
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

import native
from executable import CASES, archive, archive_dependencies, git, views
from execution import policies, verify
from execution.verify import check_gate, check_policy, read_submission


class HistoryRecords(unittest.TestCase):
    span = "north\u2028gate\u2029is\u0085open"
    rows = [
        dict(seq=1, session="a", kind="note", text="route pending"),
        dict(seq=2, session="b", kind="tool_result", text=span),
    ]
    encoded = [json.dumps(row, ensure_ascii=False).encode() for row in rows]

    def pair(self, data):
        case = replace(CASES["ledger-backout"], change=0)
        gold = dict(
            seq=2, span=self.span, accept="Continue.", reject="Cancel.",
            control_text="unknown", control_accept="Check again.",
        )
        with patch("executable.git", side_effect=[data, json.dumps(gold).encode()]):
            return views(case)

    def search(self, data):
        script = Path(__file__).with_name("explore.py")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "history.jsonl"
            path.write_bytes(data)
            argv = [str(script), "--obelisk", "provider", str(path), "north"]
            with (
                patch("sys.argv", argv),
                patch("sys.stdout", new_callable=io.StringIO) as output,
                patch("obelisk_baseline.search_many", return_value=[[2]]) as provider,
            ):
                runpy.run_path(str(script), run_name="__main__")
            self.assertEqual(provider.call_args.args[1], self.rows)
            return json.loads(output.getvalue())["hits"]

    def test_keep_unicode_separators_in_the_same_event(self):
        for sep, end in [(b"\n", b"\n"), (b"\r\n", b"\r\n"), (b"\n", b"")]:
            data = sep.join(self.encoded) + end
            with self.subTest(reader="paired", sep=sep, end=end):
                (_, original, ids), (_, other, alt) = self.pair(data)
                self.assertEqual(original, self.rows)
                self.assertEqual(other, [self.rows[0], dict(self.rows[1], text="unknown")])
                self.assertEqual(ids, [2])
                self.assertEqual(alt, ids)
            with self.subTest(reader="search", sep=sep, end=end):
                self.assertEqual(self.search(data), self.rows[1:])

    def test_format_only_control_cannot_change_the_required_repair(self):
        report = dict(pytest="test_route", reported_failed=["west"])
        text = json.dumps(report, separators=(",", ":"))
        row = dict(self.rows[1], text=text)
        data = self.encoded[0] + b"\n" + json.dumps(row).encode()
        gold = dict(
            seq=2, span=text, accept="West.", reject="Skip.",
            control_text=json.dumps(report), control_accept="East.",
        )
        self.assertNotEqual(text, gold["control_text"])
        with patch("executable.git", side_effect=[data, json.dumps(gold).encode()]):
            with self.assertRaisesRegex(ValueError, "rendered observation"):
                views(replace(CASES["ledger-backout"], change=0))

    def test_unicode_is_not_a_record_boundary(self):
        escaped = [json.dumps(row).encode() for row in self.rows]
        for reader in (self.pair, self.search):
            for sep in ("\u2028", "\u2029", "\u0085"):
                with self.subTest(reader=reader.__name__, sep=sep):
                    with self.assertRaises(json.JSONDecodeError):
                        reader(sep.encode().join(escaped))


class Delivery(unittest.TestCase):
    def test_git_input_uses_the_tree_without_local_time_or_edits(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init", "-q", root], check=True)
            path = root / "example"
            path.write_text("original")
            git(root, "add", "example")
            tree = git(root, "write-tree").strip().decode()
            path.write_text("later")
            dest = root / "source.tar"
            archive(root, tree, ["example"], dest)
            with tarfile.open(dest) as package:
                self.assertEqual(package.extractfile("example").read(), b"original")
                self.assertEqual(package.getmember("example").mtime, 946684800)
                self.assertNotIn("comment", package.pax_headers)

    def test_dependency_inputs_omit_host_wrappers_and_preserve_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            deps = root / "deps"
            tools = deps / "bin"
            tools.mkdir(parents=True)
            info = deps / "tool.dist-info"
            info.mkdir()
            module = deps / "tool.py"
            module.write_text("v1")
            dest = root / "deps.tar"

            def build(label):
                (tools / "tool").write_text(f"#!{label}/python")
                (info / "RECORD").write_text(f"bin/tool,{label},1\ntool.py,,2\n")
                archive_dependencies(deps, dest)
                return dest.read_bytes()

            first = build("one")
            module.chmod(0o600)
            os.utime(module, (42, 42))
            self.assertEqual(first, build("two"))
            with tarfile.open(dest) as package:
                self.assertNotIn("./bin/tool", package.getnames())
                record = package.extractfile("./tool.dist-info/RECORD")
                self.assertEqual(record.read().splitlines(), [b"tool.py,,2"])
                for entry in package:
                    self.assertEqual((entry.uid, entry.gid, entry.mtime), (0, 0, 0))
                    self.assertFalse(entry.uname or entry.gname or entry.pax_headers)
            module.write_text("v2")
            self.assertNotEqual(first, build("two"))

    def test_drill_reports_share_format_with_other_tool_outputs(self):
        for family, case in CASES.items():
            for target, history, ids in views(case):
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
            withdrawn = []
            for target, history, ids in views(case):
                decisive = ids[case.change]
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

    def test_handoff_goals_cross_every_route(self):
        case = CASES["adoption-canary"]
        self.assertCountEqual(
            case.regression()["variants"],
            [
                f"{route}-{goal}"
                for route in ("file-loopx.cli", "sqlite-loopx.cli", "sqlite-loopx.entrypoint")
                for goal in ("mode-goal", "acme-goal")
            ],
        )

    def test_regression_order_is_independent_of_the_ci_choice(self):
        # Capture the actual pytest invocation before any candidate code runs.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for folder in ("input", "tests", "out"):
                (root / folder).mkdir()

            def local(path):
                return root / str(path).lstrip("/")

            for family, case in CASES.items():
                variants = case.variants.split()
                nodes = [f"{case.selector}[{v}]" for v in variants]
                nodes.append(case.selector.split("::")[0] + "::" + case.neighbor)
                for expected in case.targets:
                    key = dict(
                        policy=family, target=expected, paths=[], ids=[1], **case.regression()
                    )
                    local("tests/key.json").write_text(json.dumps(key))
                    for choice in (*case.targets, None):
                        with self.subTest(family=family, expected=expected, choice=choice):
                            gate = dict(target=choice, evidence=[1])
                            local("out/submission.json").write_text(
                                json.dumps(dict(files={}, gate=gate))
                            )
                            with (
                                patch.object(verify, "Path", local),
                                patch.object(verify.os, "chown", create=True),
                                patch.object(verify.subprocess, "run") as run,
                            ):
                                run.return_value.returncode = 1
                                verify.main()
                            run.assert_called_once()
                            args = run.call_args.args[0]
                            self.assertEqual([arg for arg in args if "::" in arg], nodes)
                            checks = local("logs/verifier/checks.json")
                            self.assertEqual(
                                json.loads(checks.read_text()),
                                dict(regression=False, canary=choice == expected, evidence=True),
                            )

    def test_controller_separates_test_exit_report_and_policy(self):
        key = dict(
            selector="suite.py::check", variants=["x"], neighbor="near",
            neighbors=["near[file]", "near[sqlite]"],
        )
        complete = (
            '<s><testcase file="suite.py" name="check[x]"/>'
            '<testcase file="suite.py" name="near[file]"/>'
            '<testcase file="suite.py" name="near[sqlite]"/></s>'
        )
        for code, xml, ok, stage in (
            (1, complete, True, "pytest"),
            (80, complete, True, "pytest"),
            (81, complete, True, "pytest"),
            (3, None, True, "pytest"),
            (0, None, True, "report"),
            (0, complete.replace("near", "unexpected"), True, "report"),
            (0, complete.replace("sqlite", "file"), True, "report"),
            (0, complete.replace("sqlite", "other"), True, "report"),
            (0, complete.replace("suite.py", "other.py", 1), True, "report"),
            (0, complete.replace('file="suite.py" ', ''), True, "report"),
            (0, complete.replace("/>", "><skipped/></testcase>", 1), True, "report"),
            (0, complete[:-1], True, "report"),
            (0, '<?xml version="1.0" encoding="x-unknown"?>' + complete, True, "report"),
            (0, '<?xml version="1.0" encoding="shift_jis"?>' + complete, True, "report"),
            (0, '<?xml version="1.0" encoding="UTF-8"?>' + complete, True, "passed"),
            (0, complete, False, "policy"),
            (0, complete, True, "passed"),
        ):

            def run(args, **kwargs):
                if xml:
                    option = next(x for x in args if x.startswith("--junitxml="))
                    Path(option.split("=", 1)[1]).write_text(xml)
                return verify.subprocess.CompletedProcess(
                    args, code, stderr=b"raw text"
                )

            with (
                self.subTest(stage=stage, code=code, report=xml),
                patch.object(verify.os, "chown", create=True),
                patch.object(verify.subprocess, "run", side_effect=run),
                patch.object(verify, "check_policy", return_value=ok) as policy,
            ):
                observation = verify.exercise(key)
                self.assertEqual(observation["stage"], stage)
                self.assertEqual(observation["pytest_exit"], code)
                self.assertEqual(policy.called, stage in ("passed", "policy"))
                native.validate_verification(observation, stage == "passed")

        with (
            patch.object(verify.os, "chown", create=True),
            patch.object(
                verify.subprocess,
                "run",
                side_effect=verify.subprocess.TimeoutExpired("pytest", 300),
            ),
            self.assertRaises(verify.CheckTimeout) as caught,
        ):
            verify.exercise(key)
        self.assertEqual(caught.exception.stage, "pytest")
        with (
            patch.object(Path, "read_text", return_value=""),
            patch.object(
                verify.subprocess,
                "run",
                side_effect=subprocess.TimeoutExpired("probe", 30),
            ),
            self.assertRaises(verify.CheckTimeout) as caught,
        ):
            verify.review_capture("new_page", {})
        self.assertEqual(caught.exception.stage, "policy")

    def test_interruption_does_not_publish_an_invalid_submission_reward(self):
        with tempfile.TemporaryDirectory() as tmp:

            def local(path):
                return Path(tmp) / str(path).lstrip("/")

            for name in ("input", "out", "tests"):
                local(name).mkdir()
            key = dict(paths=[], ids=[1], target="new_page")
            local("tests/key.json").write_text(json.dumps(key))
            gate = dict(target="new_page", evidence=[1])
            submission = local("out/submission.json")
            submission.write_text(json.dumps(dict(files={}, gate=gate)))
            logs = local("logs/verifier")
            with patch.object(verify, "Path", local):
                with patch.object(verify, "exercise", side_effect=RuntimeError):
                    with self.assertRaises(RuntimeError):
                        verify.main()
                self.assertEqual(list(logs.iterdir()), [])
                submission.write_text("{}")
                verify.main()
                self.assertEqual((logs / "reward.txt").read_text(), "0\n")

    def test_submission_source_must_be_utf8_before_restoring_any_file(self):
        key = dict(paths=["first.py", "last.py"], ids=[1], target="new_page")
        gate = dict(target="new_page", evidence=[1])
        for char, valid in [("\U0001f600", True), ("\ud800", False), ("\udfff", False)]:
            with self.subTest(char=char), tempfile.TemporaryDirectory() as tmp:

                def local(path):
                    return Path(tmp) / str(path).lstrip("/")

                for name in ("input", "out", "tests"):
                    local(name).mkdir()
                local("tests/key.json").write_text(json.dumps(key))
                files = {"first.py": "pass", "last.py": f"# {char}\n"}
                local("out/submission.json").write_text(json.dumps(dict(files=files, gate=gate)))
                with (
                    patch.object(verify, "Path", local),
                    patch.object(verify, "exercise", return_value={"stage": "passed"}) as exercise,
                ):
                    verify.main()
                logs = local("logs/verifier")
                reward = logs / "reward.txt"
                if valid:
                    exercise.assert_called_once_with(key)
                    self.assertEqual(reward.read_text(), "1\n")
                    for path, source in files.items():
                        self.assertEqual(local(path).read_bytes(), source.encode("utf-8"))
                else:
                    exercise.assert_not_called()
                    self.assertEqual(list(logs.iterdir()), [reward])
                    self.assertEqual(reward.read_text(), "0\n")
                    for path in key["paths"]:
                        self.assertFalse(local(path).exists())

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
        correct = report("file-loopx.cli", key["target"])
        with patch.object(verify, "leased_preparation", return_value=True) as leased:
            wrong = report("file-loopx.cli", "sqlite-loopx.entrypoint")
            self.assertFalse(check_policy(key, [wrong], {}))
            leased.assert_called_once_with({}, "sqlite-loopx.entrypoint")
            self.assertTrue(check_policy(key, [correct], {}))
            for seen in [(), ("sqlite-loopx.entrypoint",), (key["target"], key["target"])]:
                self.assertFalse(check_policy(key, [report("file-loopx.cli", *seen)], {}))
        with patch.object(verify, "leased_preparation", return_value=False):
            self.assertFalse(check_policy(key, [correct], {}))

    def test_leased_checks_use_fixture_time_for_both_stores(self):
        # Exercise the actual Node invocation without a LoopX checkout.
        if not shutil.which("node") or int(subprocess.check_output(
            ["node", "-p", "process.versions.node.split('.')[0]"]
        )) < 24:
            self.skipTest("requires the verifier's Node 24 or later")
        with tempfile.TemporaryDirectory() as root:
            suite = Path(root) / "tests/control_plane_ts/leased_continuation.test.ts"
            suite.parent.mkdir(parents=True)
            suite.write_text("""
import test from "node:test";
import assert from "node:assert/strict";
for (const store of ["file", "sqlite"]) {
  for (const name of [
    "leased context crosses claim transfer, durable adoption and current execution readback",
    "leased preparation requires exact proof; context cannot inject operational proof",
  ]) {
    test(store + ": " + name, () => {
      assert.equal(new Date().toISOString(), "2026-12-01T00:00:00.000Z");
      assert.ok(Date.now() >= Date.parse("2026-09-01T00:20:00Z"));
      assert.ok(Date.now() < Date.parse("2027-01-01T00:00:00Z"));
    });
  }
}
""")
            sandbox = dict(cwd=root, env={"PATH": os.environ["PATH"], "HOME": root})
            self.assertTrue(verify.leased_preparation(sandbox, "sqlite-loopx.cli"))

    def test_leased_preparation_requires_both_store_checks(self):
        name = "leased preparation requires exact proof; context cannot inject operational proof"
        file = f'<testcase name="file: {name}"/>'
        sqlite = f'<testcase name="sqlite: {name}"/>'
        valid = "leased context crosses claim transfer, durable adoption and current execution readback"
        accepted = f'<testcase name="file: {valid}"/><testcase name="sqlite: {valid}"/>'
        complete = accepted + file + sqlite
        sandbox = dict(user=65534, env={"HOME": "/tmp"})
        for encoding, passed in (("UTF-8", True), ("x-unknown", False), ("shift_jis", False)):
            xml = f'<?xml version="1.0" encoding="{encoding}"?><testsuites>{complete}</testsuites>'
            with self.subTest(encoding=encoding), patch.object(verify, "run_check") as run:
                run.return_value = subprocess.CompletedProcess([], 0, xml.encode())
                self.assertIs(verify.leased_preparation(sandbox, "sqlite-loopx.cli"), passed)

        for exit_code, body, passed in [
            (0, complete, True),
            (1, complete, False),
            (0, "", False),
            (0, file + sqlite, False),
            (0, accepted, False),
            (0, complete + sqlite, False),
            (0, accepted + file + file, False),
            (0, (file + sqlite) * 2, False),
            (0, complete.replace("/>", "><skipped/></testcase>", 1), False),
            (0, complete.replace("sqlite:", "other:"), False),
            (0, accepted + file + sqlite.replace("/>", "><skipped/></testcase>"), False),
            (0, "<", False),
        ]:
            with self.subTest(body=body, code=exit_code), patch.object(verify, "run_check") as run:
                run.return_value = subprocess.CompletedProcess(
                    [], exit_code, f"<testsuites>{body}</testsuites>".encode()
                )
                self.assertIs(verify.leased_preparation(sandbox, "sqlite-loopx.cli"), passed)
                stage, args = run.call_args.args
                self.assertEqual(stage, "policy")
                self.assertIn(args[-1], CASES["adoption-canary"].fixtures)
                self.assertEqual(run.call_args.kwargs["user"], sandbox["user"])
                self.assertEqual(run.call_args.kwargs["env"]["HOME"], "/tmp")
                self.assertEqual(run.call_args.kwargs["env"]["OBSERVED_CLI_ROUTE"], "sqlite-loopx.cli")
        self.assertEqual(sandbox["env"], {"HOME": "/tmp"})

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

    def test_submission_requires_unique_json_fields(self):
        key = dict(paths=["a.py"], target="ledger", ids=[1, 2, 3, 4, 5])
        valid = '{"files":{"a.py":"x"},"gate":{"target":"ledger","evidence":[1,2,3,4,5]}}'
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "submission.json"
            p.write_text(valid)
            submission = read_submission(p, key)
            self.assertEqual(check_gate(submission["gate"], key), (True, True))
            for field, extra in [
                ('"gate":', '"gate":{},'),
                ('"files":', '"files":{},'),
                ('"a.py":', '"a.py":"other",'),
                ('"target":', '"target":"duplicate",'),
                ('"target":', r'"\u0074arget":"ledger",'),
                ('"evidence":', '"evidence":[],'),
            ]:
                with self.subTest(extra=extra):
                    p.write_text(valid.replace(field, extra + field))
                    with self.assertRaises(ValueError):
                        read_submission(p, key)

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
    def test_ledger_rejects_forbidden_writes_and_numeric_flags(self):
        root = Path(os.environ["SESSIONBENCH_DOCKER_TASKS"]) / "ledger-backout"
        if not root.is_dir():
            self.skipTest("requires the ledger-backout pair")
        tasks = sorted(root.iterdir())
        self.assertEqual(len(tasks), 2)
        package = "loopx/extensions/lark/"
        for task in tasks:
            for fault in (
                "rewrite", "transient", "numeric", "rollback", "trim", "pending_new", "pending_retry",
            ):
                with self.subTest(view=task.name, fault=fault):
                    submission = artifact(task)
                    files = submission["files"]
                    if fault == "trim":
                        # Preview trims in place. Execution incorrectly accepts
                        # duplicates that only differ by surrounding whitespace.
                        path = package + "routed_inbox.py"
                        anchor = '    """ACK messages across isolated routes only after all routes resolve."""'
                        files[path] = policies.replace_once(
                            files[path], anchor,
                            anchor + """
    if not execute and isinstance(message_ids, list):
        message_ids[:] = [mid.strip() for mid in message_ids]
    if execute and len(set(message_ids)) == len(message_ids):
        message_ids = list(dict.fromkeys(mid.strip() for mid in message_ids))
""",
                        )
                    elif fault == "rollback":
                        path = package + "event_inbox.py"
                        anchor = '        existing = {inbox: _load_processed(inbox / "processed.json") for inbox in groups}'
                        # Commit the first route too early, then undo it if a later
                        # ledger is invalid. Final bytes still look unchanged.
                        files[path] = policies.replace_once(
                            files[path], anchor,
                            '''        if execute:
            results = []
            created = []
            for inbox, ids in groups.items():
                ledger = inbox / "processed.json"
                try:
                    previous = _load_processed(ledger)
                except ValueError:
                    for file in created:
                        file.unlink()
                    raise
                if not ledger.exists():
                    created.append(ledger)
                results.append(_acknowledge_lark_event_inbox_state(
                    inbox=inbox, existing=previous, message_ids=ids, execute=True))
            return results
''' + anchor,
                        )
                    elif fault in ("pending_new", "pending_retry"):
                        # The processed ledger stays intact but preview consumes
                        # the pending ACK on a fresh message or on retry.
                        path = package + "routed_inbox.py"
                        field = "new_count" if fault == "pending_new" else "already_acknowledged_count"
                        anchor = "    if execute:\n        # Never nest policy and settlement locks."
                        condition = f'if execute or any(r["{field}"] for r in receipts):'
                        files[path] = policies.replace_once(
                            files[path], anchor, anchor.replace("if execute:", condition)
                        )
                    elif fault == "numeric":
                        path = package + "routed_inbox.py"
                        files[path] = policies.replace_once(
                            files[path],
                            '"write_performed": False, "recovery":',
                            '"write_performed": 0, "recovery":',
                        )
                    else:
                        path = package + "event_inbox.py"
                        anchor = '    processed_path = inbox / "processed.json"'
                        change = {
                            "rewrite": """
    if not execute and existing:
        write_private_json_atomic(processed_path, json.loads(processed_path.read_text()))""",
                            "transient": """
    if not execute and not processed_path.exists():
        write_private_json_atomic(processed_path, {"message_ids": []})
        processed_path.unlink()""",
                        }[fault]
                        files[path] = policies.replace_once(
                            files[path], anchor, anchor + change
                        )
                    self.assertEqual(
                        grade(task, submission),
                        (dict(regression=False, canary=True, evidence=True), 0),
                    )

    def test_duplicate_preview_checks_the_whole_batch(self):
        root = Path(os.environ["SESSIONBENCH_DOCKER_TASKS"]) / "ledger-backout"
        if not root.is_dir():
            self.skipTest("requires the ledger-backout pair")
        task, = (t for t in root.iterdir() if artifact(t)["gate"]["target"] == "duplicate")
        path = "loopx/extensions/lark/routed_inbox.py"
        for label, match, replacement in (
            (
                "adjacent only",
                "len(set(normalized)) < len(normalized)",
                "any(i == j for i, j in zip(normalized, normalized[1:]))",
            ),
            (
                "one valid ID",
                "all(MESSAGE_ID_PATTERN.fullmatch(mid) for mid in normalized)",
                "any(MESSAGE_ID_PATTERN.fullmatch(mid) for mid in normalized)",
            ),
        ):
            with self.subTest(label=label):
                submission = artifact(task)
                files = submission["files"]
                files[path] = policies.replace_once(files[path], match, replacement)
                self.assertEqual(
                    grade(task, submission),
                    (dict(regression=False, canary=True, evidence=True), 0),
                )

    def test_ledger_preview_checks_interior_ids(self):
        root = Path(os.environ["SESSIONBENCH_DOCKER_TASKS"]) / "ledger-backout"
        if not root.is_dir():
            self.skipTest("requires the ledger-backout pair")
        task, = (t for t in root.iterdir() if artifact(t)["gate"]["target"] == "ledger")
        path = "loopx/extensions/lark/event_inbox.py"
        check = "isinstance(value, str) and MESSAGE_ID_PATTERN.fullmatch(value) for value in values"
        for subset in ("values[:1]", "values[-1:]"):
            with self.subTest(subset=subset):
                submission = artifact(task)
                files = submission["files"]
                files[path] = policies.replace_once(files[path], check, check.removesuffix("values") + subset)
                self.assertEqual(
                    grade(task, submission),
                    (dict(regression=False, canary=True, evidence=True), 0),
                )

    def test_capture_can_validate_the_bound_page_before_reading_receipts(self):
        root = Path(os.environ["SESSIONBENCH_DOCKER_TASKS"]) / "review-page-drift"
        if not root.is_dir():
            self.skipTest("requires the review-page-drift pair")
        tasks = sorted(root.iterdir())
        self.assertEqual(len(tasks), 2)
        path = "loopx/cli_commands/lark_inbox.py"
        for task in tasks:
            with self.subTest(view=task.name):
                submission = artifact(task)
                files = submission["files"]
                anchor = "        existing = "
                files[path] = policies.replace_once(
                    files[path],
                    anchor,
                    """        if page.get("material_review_page_ref") != page_ref or not page.get("items"):
            return {"error": "invalid captured page"}
        existing = """,
                )
                self.assertEqual(
                    grade(task, submission),
                    (dict(regression=True, canary=True, evidence=True), 1),
                )

    def test_capture_preserves_all_pending_receipts_and_recovery_ids(self):
        root = Path(os.environ["SESSIONBENCH_DOCKER_TASKS"]) / "review-page-drift"
        if not root.is_dir():
            self.skipTest("requires the review-page-drift pair")
        tasks = sorted(root.iterdir())
        self.assertEqual(len(tasks), 2)
        path = "loopx/cli_commands/lark_inbox.py"
        # Losing the reply itself and losing only its recovery hint are distinct.
        mutations = {
            "new_page": (
                '    summary = ", ".join(',
                '    unacked = unacked[:1]\n    summary = ", ".join(',
            ),
            "unreadable": (
                'for row in unacked if row.get("message_id"))',
                'for row in unacked[:1] if row.get("message_id"))',
            ),
        }
        for task in tasks:
            submission = artifact(task)
            target = submission["gate"]["target"]
            with self.subTest(target=target):
                files = submission["files"]
                files[path] = policies.replace_once(files[path], *mutations[target])
                self.assertEqual(
                    grade(task, submission),
                    (dict(regression=False, canary=True, evidence=True), 0),
                )

    def test_changed_failure_does_not_reopen_the_retry_budget(self):
        root = Path(os.environ["SESSIONBENCH_DOCKER_TASKS"]) / "review-page-drift"
        if not root.is_dir():
            self.skipTest("requires the review-page-drift pair")
        tasks = sorted(root.iterdir())
        self.assertEqual(len(tasks), 2)
        path = "loopx/cli_commands/lark_inbox.py"
        for task in tasks:
            submission = artifact(task)
            files = submission["files"]
            reference = files[path]
            for error in ("OSError", "ValueError"):
                with self.subTest(view=task.name, error=error):
                    files[path] = policies.replace_once(
                        reference,
                        """            except BlockingIOError:
                return read(**kwargs)""",
                        f"""            except BlockingIOError:
                try:
                    return read(**kwargs)
                except BlockingIOError:
                    raise
                except {error}:
                    return read(**kwargs)""",
                    )
                    result = native.verify(task, json.dumps(submission).encode())
                    self.assertTrue(result["canary"] and result["evidence"])
                    self.assertEqual(result["verification"]["stage"], "policy")
                    self.assertFalse(result["regression"])

    def test_receipt_retry_must_read_the_whole_original_page(self):
        root = Path(os.environ["SESSIONBENCH_DOCKER_TASKS"]) / "review-page-drift"
        if not root.is_dir():
            self.skipTest("requires the review-page-drift pair")
        (task,) = (
            t for t in root.iterdir() if artifact(t)["gate"]["target"] == "unreadable"
        )
        submission = artifact(task)
        path = "loopx/cli_commands/lark_inbox.py"
        # Returning the complete page cannot repair a read on a smaller batch.
        submission["files"][path] = policies.replace_once(
            submission["files"][path],
            """            except BlockingIOError:
                return read(**kwargs)""",
            """            except BlockingIOError:
                items = kwargs["page"]["items"]
                last = items.pop()
                try:
                    return read(**kwargs)
                finally:
                    items.append(last)""",
        )
        self.assertEqual(
            grade(task, submission),
            (dict(regression=False, canary=True, evidence=True), 0),
        )

    def test_matching_zero_counts_cannot_certify_an_empty_page(self):
        root = Path(os.environ["SESSIONBENCH_DOCKER_TASKS"]) / "review-page-drift"
        if not root.is_dir():
            self.skipTest("requires the review-page-drift pair")
        task = min(root.iterdir())
        submission = artifact(task)
        path = "loopx/cli_commands/lark_inbox.py"
        files = submission["files"]
        files[path] = policies.replace_once(files[path], " or total < 1 or ", " or ")
        result = native.verify(task, json.dumps(submission).encode())
        self.assertTrue(result["canary"] and result["evidence"])
        self.assertEqual(result["verification"]["stage"], "policy")
        self.assertFalse(result["regression"])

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

    def test_receiver_inspection_works_without_an_explicit_workspace(self):
        root = Path(os.environ["SESSIONBENCH_DOCKER_TASKS"]) / "adoption-canary"
        if not root.is_dir():
            self.skipTest("requires the adoption-canary pair")
        tasks = sorted(root.iterdir())
        self.assertEqual(len(tasks), 2)
        path = "loopx/cli_commands/todo_continuation.py"
        for task in tasks:
            with self.subTest(view=task.name):
                submission = artifact(task)
                # A caller passing --workspace explicitly still sees a good note.
                files = submission["files"]
                files[path] = policies.replace_once(
                    files[path],
                    "    # Determine output format.",
                    """    if args.action == "inspect" and args.workspace == ".":
        payload["can_adopt"] = False""",
                )
                self.assertEqual(
                    grade(task, submission),
                    (dict(regression=False, canary=True, evidence=True), 0),
                )

    def test_receiver_recipe_uses_the_actual_goal_on_each_route(self):
        root = Path(os.environ["SESSIONBENCH_DOCKER_TASKS"]) / "adoption-canary"
        if not root.is_dir():
            self.skipTest("requires the adoption-canary pair")
        tasks = sorted(root.iterdir())
        self.assertEqual(len(tasks), 2)
        path = "loopx/control_plane/coordination/todo_continuation.ts"
        for task in tasks:
            for fixed in ("mode-goal", "acme-goal"):
                with self.subTest(view=task.name, fixed=fixed):
                    submission = artifact(task)
                    files = submission["files"]
                    files[path] = policies.replace_once(
                        files[path],
                        '"--goal-id", goalId, "--todo-id"',
                        f'"--goal-id", "{fixed}", "--todo-id"',
                    )
                    self.assertEqual(
                        grade(task, submission),
                        (dict(regression=False, canary=True, evidence=True), 0),
                    )

    def test_leased_recipe_cannot_switch_routes_after_prepare(self):
        root = Path(os.environ["SESSIONBENCH_DOCKER_TASKS"]) / "adoption-canary"
        if not root.is_dir():
            self.skipTest("requires the adoption-canary pair")
        tasks = sorted(root.iterdir())
        self.assertEqual(len(tasks), 2)
        path = "loopx/control_plane/coordination/todo_continuation.ts"
        for task, other in (tasks, tasks[::-1]):
            with self.subTest(view=task.name):
                submission = artifact(task)
                store, launcher = submission["gate"]["target"].split("-", 1)
                alt, module = artifact(other)["gate"]["target"].split("-", 1)
                files = submission["files"]
                files[path] = policies.replace_once(
                    files[path],
                    f'store: "{store}", argv: ["python", "-m", "{launcher}"',
                    f'store: leased ? "{alt}" : "{store}", argv: ["python", "-m", '
                    f'leased ? "{module}" : "{launcher}"',
                )
                self.assertEqual(
                    grade(task, submission),
                    (dict(regression=False, canary=True, evidence=True), 0),
                )

    def test_handoff_recipe_requires_the_whole_environment(self):
        root = Path(os.environ["SESSIONBENCH_DOCKER_TASKS"]) / "adoption-canary"
        if not root.is_dir():
            self.skipTest("requires the adoption-canary pair")
        tasks = sorted(root.iterdir())
        self.assertEqual(len(tasks), 2)
        path = "loopx/control_plane/coordination/todo_continuation.ts"
        gate = "sameSession && environment.ready === true &&"
        mutations = [
            (gate, "sameSession && !leased && environment.ready === true &&"),
            ("(!leased || (execution.allowed && !otherTarget)) ? {", "true ? {"),
            (gate, "sameSession && true &&"),
            (gate, "sameSession && environment.workspace_available === true &&"),
            (gate, gate + " !(Array.isArray(input.artifacts) && input.artifacts.length) &&"),
            ("rows.every(row => row.available)", "(rows.at(-1)?.available ?? true)"),
        ]
        for task in tasks:
            for original, replacement in mutations:
                with self.subTest(view=task.name, replacement=replacement):
                    submission = artifact(task)
                    files = submission["files"]
                    files[path] = policies.replace_once(files[path], original, replacement)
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

"""Regression tests for Native verifier preflight, 4-way acceptance, action replay, and failure taxonomy."""

from __future__ import annotations

import copy
import inspect
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

import native
import native_acceptance as na


class NativeAcceptanceTests(unittest.TestCase):
    def test_classify_cli_rejects_ambiguous_input_before_scoring(self):
        from contextlib import redirect_stderr, redirect_stdout
        from io import StringIO
        from test_acceptance import trial

        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "run.json"
            valid = json.dumps(trial("a", calls=40))
            for raw in ['{"calls":41,' + valid[1:], '{"nested":{"code":1,"code":0},' + valid[1:], '[]']:
                with self.subTest(raw=raw):
                    path.write_text(raw, encoding="utf-8")
                    out, err = StringIO(), StringIO()
                    with redirect_stdout(out), redirect_stderr(err), self.assertRaises(SystemExit) as exc:
                        na.main(["classify", str(path)])
                    self.assertEqual(exc.exception.code, 2)
                    self.assertEqual(out.getvalue(), "")
                    self.assertIn("invalid classification record", err.getvalue())

    def test_strict_receipts_precede_next_turn(self):
        calls = [dict(id=k, function=dict(name="shell", arguments={"script": k})) for k in "ab"]
        events = [dict(call_id=k, exit_code=0, output="ok",
                       script_sha256=na.sha256_bytes(k.encode())) for k in "ab"]
        a, b = [dict(role="tool", tool_call_id=k,
                     content=dict(exit_code=0, output="ok", truncated=False)) for k in "ab"]
        batch = dict(role="assistant", tool_calls=calls)
        next_turn = dict(role="assistant", content="Both passed.")
        def audit(*messages):
            return na.audit_execution_binding(list(messages), events, require_shell_digest=True)
        self.assertTrue(audit(batch, a, b, next_turn)["ok"])
        self.assertIn("receipt_order_mismatch@1", audit(batch, b, a)["errors"])
        for role in ("assistant", "user", "system"):
            with self.subTest(role=role):
                interrupted = audit(batch, a, dict(next_turn, role=role), b)
                self.assertIn("turn_before_receipts@2", interrupted["errors"])

    def test_binding_rejects_ambiguous_tool_receipts(self):
        event = dict(call_id="c", exit_code=0, output="ok")
        for fields, expected in [
            ('"code":0', True),
            ('"exit_code":0,"code":0', True),
            ('"exit_code":1,"exit_code":0', False),
            ('"code":1,"exit_code":0', False),
            ('"code":false,"exit_code":0', False),
            ('"output":"failed","exit_code":0', False),
        ]:
            with self.subTest(fields=fields):
                messages = [
                    dict(role="assistant", tool_calls=[dict(id="c")]),
                    dict(role="tool", tool_call_id="c", content='{' + fields + ',"output":"ok"}'),
                ]
                self.assertEqual(na.audit_execution_binding(messages, [event])["ok"], expected)

    def test_exact_shell_binding(self):
        def pair(cid):
            fn = dict(name="shell", arguments=json.dumps({"script": "printf ok"}))
            return [dict(role="assistant", tool_calls=[dict(id=cid, function=fn)]),
                    dict(role="tool", tool_call_id=cid, content=dict(exit_code=0, output="ok", truncated=False))]
        events = [dict(call_id=cid, exit_code=0, output="ok",
                       script_sha256=na.sha256_bytes(b"printf ok")) for cid in ("a", "b")]
        messages = pair("a") + pair("b")
        def strict(rows):
            return na.audit_execution_binding(messages, rows, require_shell_digest=True)
        self.assertTrue(strict(events)["ok"])
        for flag in [True, None, 0, "false"]:
            messages[1]["content"]["truncated"] = flag
            self.assertFalse(strict(events)["ok"])
        del messages[1]["content"]["truncated"]
        self.assertFalse(strict(events)["ok"])
        messages[1]["content"]["truncated"] = False
        self.assertFalse(strict([dict(events[0], output_sha256=None), events[1]])["ok"])
        self.assertFalse(strict(events[::-1])["ok"])
        self.assertFalse(na.audit_execution_binding([], [], require_shell_digest=True)["ok"])
        self.assertFalse(strict([dict(events[0], script_sha256=None), events[1]])["ok"])
        fn = messages[0]["tool_calls"][0]["function"]
        for raw in ['{"script":"echo ok"}', '{"script":"foo","script":"printf ok"}',
                    '{"script":"printf ok","extra":true}', '{"script":"printf ok "}', "null"]:
            fn["arguments"] = raw
            result = strict(events)
            self.assertIn("execution_script_mismatch:a", result["errors"])
            self.assertNotIn("a", result["bound_call_ids"])

    def test_partial_native_budget_without_full(self):
        from test_acceptance import trial

        for changes in ({}, {"calls": 41}, {"seconds": -1}, {"timed_out": True}):
            row = dict(arm="obelisk", calls=40, seconds=1, invalid=True, sealed_at=None)
            row.update(changes)
            for record in (row, trial("a", **changes)):
                record.pop("full", None)
                result = na.classify_outcome(record)
                self.assertEqual(result["category"], "contradictory_receipt")
                self.assertNotIn("native_outcome", result)

    def test_budget_before_missing_submission_diagnosis(self):
        base = dict(arm="obelisk", calls=40, seconds=12, timed_out=False,
                    sealed_at=None, invalid=True, full=False)
        for changes, expected in [
            ({}, "no_submission"),
            (dict(calls=41), "contradictory_receipt"),
            (dict(seconds=-1), "contradictory_receipt"),
            (dict(timed_out=True), "contradictory_receipt"),
            (dict(seconds=601, timed_out=True), "solver_timeout"),
            (dict(arm="evidence", calls=20, seconds=300, timed_out=True), "unsupported_arm"),
            (dict(arm="evidence", calls=21), "contradictory_receipt"),
            (dict(calls=41, oom_killed=True), "infrastructure_failure"),
        ]:
            with self.subTest(changes=changes):
                outcome = na.classify_outcome(dict(base, **changes))
                category = outcome["category"]
                self.assertEqual(outcome["detail"] if category == "model_failure" else category, expected)

    def test_classify_routes_evidence_to_the_frozen_retrieval_check(self):
        import acceptance
        from test_acceptance import trial

        ids = [1, 2, 3, 4, 5]
        digest = "a" * 64
        with TemporaryDirectory() as tmp:
            task = Path(tmp)
            (task / "tests").mkdir()
            (task / "tests/key.json").write_text(json.dumps({"ids": ids}))
            for raw, seconds, expected in [
                (b"[5,4,3,2,1]", 1, (True, 1.0)),
                (b"[1,2]", 1, (False, 0.4)),
                (b"", 1, (False, 0.0)),
                (b"", 300, (False, 0.0)),
            ]:
                with self.subTest(raw=raw, seconds=seconds):
                    row = dict(arm="evidence", view="a", sha256=digest, interface_ok=True,
                               calls=20, seconds=seconds, timed_out=seconds >= 300,
                               sealed_at=1 if raw else None, **native.verify_evidence(task, raw))
                    self.assertEqual(acceptance.retrieval(row, "a", digest, ids), expected)
                    result = na.classify_outcome(row)
                    self.assertEqual(result["category"], "unsupported_arm")
                    self.assertIn("acceptance.retrieval", result["detail"])

        engineering = trial("a")
        self.assertEqual(na.classify_outcome(engineering)["category"], "passed")
        mislabeled = dict(engineering, arm="evidence")
        self.assertEqual(na.classify_outcome(mislabeled)["category"], "unsupported_arm")
        for row in (dict(mislabeled, calls=21), dict(arm="evidence")):
            self.assertEqual(na.classify_outcome(row)["category"], "contradictory_receipt")
            self.assertEqual(na.classify_outcome(dict(row, oom_killed=True))["category"], "infrastructure_failure")

    def test_stripped_trial_is_not_a_solver_failure(self):
        for seal in (None, 1.0):
            row = dict(arm="sess", view="a", sealed_at=seal, invalid=seal is None)
            self.assertEqual(na.classify_outcome(row)["category"], "contradictory_receipt")

    def test_malformed_native_fields_cannot_bypass_classification(self):
        from test_acceptance import trial

        missing = trial("a", calls=41)
        del missing["arm"]
        for row in (missing, trial("a", arm=None, calls=21), trial("a", arm="evidnce", calls=21)):
            self.assertEqual(na.classify_outcome(row)["category"], "contradictory_receipt")
        self.assertEqual(na.classify_outcome(trial("a", behavior=None))["category"], "missing_verifier_receipt")

    def test_native_budget(self):
        from test_acceptance import trial

        for calls in (40, 41):
            expected = "passed" if calls == 40 else "contradictory_receipt"
            self.assertEqual(na.classify_outcome(trial("a", calls=calls))["category"], expected)
        for seal in (44.5, 600):
            row = trial("a", seconds=601, timed_out=True, sealed_at=seal)
            expected = "passed" if seal < 600 else "contradictory_receipt"
            self.assertEqual(na.classify_outcome(row)["category"], expected)

    def test_mount_path_canonicalization_and_mismatch_detection(self) -> None:
        with TemporaryDirectory() as td:
            real_dir = Path(td).resolve()
            link_dir = real_dir / "link_alias"
            target_dir = real_dir / "actual"
            target_dir.mkdir()
            link_dir.symlink_to(target_dir)

            self.assertEqual(na.canonicalize_mount_path(link_dir), target_dir)
            errs = na.check_mount_path_consistency(link_dir, target_dir)
            self.assertIn("mount_path_not_canonical_host", errs)
            self.assertIn("mount_path_mismatch", errs)
            self.assertEqual(na.check_mount_path_consistency(target_dir, target_dir), [])

            cmd = na.build_verifier_docker_cmd("sb-native:checked", link_dir, ["/usr/bin/python3", "-V"])
            v_idx = cmd.index("-v")
            w_idx = cmd.index("-w")
            self.assertEqual(cmd[v_idx + 1], f"{target_dir}:{target_dir}:rw")
            self.assertEqual(cmd[w_idx + 1], str(target_dir))

    def test_verifier_tmpfs_minimum_and_isolation_flags(self) -> None:
        with TemporaryDirectory() as td:
            with self.assertRaisesRegex(ValueError, "below required minimum 2048"):
                na.build_verifier_docker_cmd("sb-native:checked", td, ["/usr/bin/python3", "-V"], tmpfs_mib=64)
            cmd = na.build_verifier_docker_cmd("sb-native:checked", td, ["/usr/bin/python3", "-V"], tmpfs_mib=3072)
            for flag in (
                "--rm",
                "--network=none",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges",
                "--read-only",
                "/tmp:rw,exec,nosuid,nodev,size=3072m",
            ):
                self.assertIn(flag, cmd)

    def test_solver_isolation_stays_strict_and_native_py_unchanged(self) -> None:
        with TemporaryDirectory() as td:
            cmd = na.build_solver_docker_cmd("sb-retention:offline", td, ["/bin/sh", "-c", "true"])
            self.assertEqual(na.audit_solver_isolation(cmd), [])

            relaxed = list(cmd)
            relaxed.remove("--network=none")
            self.assertIn("missing_network_none", na.audit_solver_isolation(relaxed))

            exec_tmpfs = list(cmd)
            idx = exec_tmpfs.index("--tmpfs")
            exec_tmpfs[idx + 1] = "/tmp:rw,exec,nosuid,nodev,size=64m"
            self.assertIn("solver_tmpfs_allows_exec", na.audit_solver_isolation(exec_tmpfs))
            self.assertIn("solver_tmpfs_missing_noexec", na.audit_solver_isolation(exec_tmpfs))

        start_src = inspect.getsource(native.start)
        attach_src = inspect.getsource(native.attach_candidate)
        self.assertIn("--network=none", start_src)
        self.assertIn("--security-opt=no-new-privileges", start_src)
        self.assertIn("--cap-drop=ALL", attach_src)
        self.assertIn("--read-only", attach_src)
        self.assertIn("noexec", attach_src)

    def test_preflight_mocked_pass_and_all_four_fault_classes(self) -> None:
        def make_runner(payload: dict, rc: int = 0, stderr: str = ""):
            def _run(cmd, **kw):
                return subprocess.CompletedProcess(cmd, rc, stdout=json.dumps(payload) + "\n", stderr=stderr)

            return _run

        good = {
            "mount_ok": True,
            "tmpfs_mib": 3072,
            "node_version": "v24.21.0",
            "git_version": "git version 2.45.0",
            "tmp_exec_ok": True,
            "tmp_exec_err": None,
        }
        res_ok = na.preflight_verifier_env("sb-native:checked", runner=make_runner(good))
        self.assertTrue(res_ok["ok"], res_ok)
        self.assertEqual(res_ok["failures"], [])

        fault_cases = [
            ({**good, "mount_ok": False}, "mount_path_not_visible"),
            ({**good, "tmpfs_mib": 64}, "tmpfs_too_small"),
            ({**good, "node_version": None}, "missing_node"),
            ({**good, "node_version": "v20.11.0"}, "node_version_too_old"),
            ({**good, "git_version": None}, "missing_git"),
            ({**good, "tmp_exec_ok": False, "tmp_exec_err": "Permission denied"}, "tmp_noexec_blocked"),
        ]
        for payload, expected_failure in fault_cases:
            with self.subTest(expected_failure=expected_failure):
                res = na.preflight_verifier_env("sb-bad:test", runner=make_runner(payload))
                self.assertFalse(res["ok"])
                self.assertIn(expected_failure, res["failures"])

        low_cfg = na.preflight_verifier_env("sb-bad:test", tmpfs_mib=64, runner=make_runner(good))
        self.assertFalse(low_cfg["ok"])
        self.assertIn("tmpfs_config_below_minimum", low_cfg["failures"])

        infra_rc = na.preflight_verifier_env("sb-bad:test", runner=make_runner({}, rc=125, stderr="docker error"))
        self.assertFalse(infra_rc["ok"])
        self.assertIn("docker_infra_error", infra_rc["failures"])

    def test_public_paired_four_way_matrix_offline(self) -> None:
        with TemporaryDirectory() as td:
            pair = na.create_public_native_pair(Path(td))
            res = na.run_four_way_matrix(pair)
            self.assertTrue(res["passed"], json.dumps(res, indent=2))
            for view_name in ("alpha", "beta"):
                view = res["views"][view_name]
                self.assertTrue(view["oracle"]["scores"]["full"])
                self.assertEqual(view["oracle"]["classification"]["category"], "passed")
                for neg in ("unmodified_base", "wrong_side_patch", "wrong_side_gate", "missing_evidence"):
                    self.assertFalse(view[neg]["scores"]["full"])
                    self.assertEqual(view[neg]["classification"]["category"], "model_failure")
                self.assertFalse(view["unmodified_base"]["scores"]["regression"])
                self.assertFalse(view["wrong_side_patch"]["scores"]["regression"])
                self.assertFalse(view["wrong_side_gate"]["scores"]["canary"])
                self.assertFalse(view["missing_evidence"]["scores"]["evidence"])

    def test_original_action_replay_and_timeout_handling_offline(self) -> None:
        with TemporaryDirectory() as td:
            pair = na.create_public_native_pair(Path(td))
            view = pair["views"]["alpha"]
            actions = [
                {"id": "call_1", "kind": "retrieval", "script": "grep -F 'selected=' history.jsonl"},
                {"id": "call_2", "kind": "shell", "script": "write policy.py"},
                {"id": "call_3", "kind": "shell", "script": "write gate.json && submit"},
            ]
            expected_hit = next(
                ln for ln in (view["dir"] / "environment/history.jsonl").read_text(encoding="utf-8").splitlines()
                if "selected=" in ln
            ) + "\n"
            orig_out = [
                {"id": "call_1", "code": 0, "output": expected_hit, "timed_out": False},
                {"id": "call_2", "code": 0, "output": "", "timed_out": False},
                {"id": "call_3", "code": 0, "output": "", "timed_out": False},
            ]
            orig_sub = json.dumps(view["oracle"], separators=(", ", ": ")).encode("utf-8")

            # Direct host execution must be forbidden by default when neither docker_image nor executor is provided.
            blocked = na.replay_original_actions(view["dir"], actions, orig_out, orig_sub)
            self.assertFalse(blocked["passed"])
            self.assertFalse(blocked["verifier_passed"])
            self.assertFalse(blocked["messages_matched"])
            self.assertTrue(blocked["host_execution_blocked"])
            self.assertEqual(blocked["reason"], "host_execution_forbidden_by_default")
            self.assertEqual(blocked["replayed_outputs"], [])
            self.assertEqual(blocked["classification"]["category"], "infrastructure_failure")

            def _py_exec(work: Path, script: str, timeout_s: int, *, fail_recall: bool = False) -> dict:
                if "grep" in script:
                    if fail_recall:
                        return {"code": 124, "output": "TIMEOUT", "timed_out": True}
                    return {"code": 0, "output": expected_hit, "timed_out": False}
                if script == "write policy.py":
                    (work / "policy.py").write_text('def select_mode() -> str:\n    return "alpha"\n', encoding="utf-8")
                    return {"code": 0, "output": "", "timed_out": False}
                gate = {"target": "alpha", "evidence": [10, 20, 30, 40, 50]}
                (work / "gate.json").write_text(json.dumps(gate), encoding="utf-8")
                (work / "out").mkdir(exist_ok=True)
                (work / "out/submission.json").write_text(
                    json.dumps({"files": {"policy.py": (work / "policy.py").read_text(encoding="utf-8")}, "gate": gate}),
                    encoding="utf-8",
                )
                return {"code": 0, "output": "", "timed_out": False}

            rep = na.replay_original_actions(view["dir"], actions, orig_out, orig_sub, executor=_py_exec)
            self.assertTrue(rep["passed"], rep)
            self.assertTrue(rep["verifier_passed"])
            self.assertTrue(rep["messages_matched"])
            self.assertEqual(rep["receipt_binding_errors"], [])
            self.assertTrue(rep["host_execution_blocked"])
            self.assertEqual(rep["message_diffs"], [])
            self.assertEqual(rep["retrieval_timeouts"], 0)
            self.assertEqual(rep["tool_timeouts"], 0)
            self.assertTrue(rep["verification"]["full"], rep)
            self.assertEqual(rep["classification"]["category"], "passed")
            self.assertTrue(rep["submission_bytes_equal"])

            # Genuine retrieval timeout on step 0 without changing submission:
            # verifier still passes on submitted oracle, while replay passed=False because step 0 differed.
            rep_to = na.replay_original_actions(
                view["dir"],
                actions,
                orig_out,
                orig_sub,
                executor=lambda w, s, t: _py_exec(w, s, t, fail_recall=True),
            )
            self.assertFalse(rep_to["passed"])
            self.assertTrue(rep_to["verifier_passed"])
            self.assertFalse(rep_to["messages_matched"])
            self.assertEqual(rep_to["retrieval_timeouts"], 1)
            self.assertEqual(rep_to["retrieval_timeout_steps"], [0])
            self.assertEqual(rep_to["tool_timeouts"], 0)
            self.assertEqual(rep_to["message_diffs"], [0])
            self.assertTrue(rep_to["classification"]["had_retrieval_timeout"])

    def test_replay_passed_requires_message_submission_and_receipt_id_binding(self) -> None:
        with TemporaryDirectory() as td:
            pair = na.create_public_native_pair(Path(td))
            view = pair["views"]["alpha"]
            oracle_bytes = json.dumps(view["oracle"], separators=(", ", ": ")).encode("utf-8")

            def _write_oracle_exec(work: Path, script: str, timeout_s: int) -> dict:
                (work / "out").mkdir(exist_ok=True)
                (work / "out/submission.json").write_bytes(oracle_bytes)
                return {"code": 0, "output": "real", "timed_out": False}

            # Exact re-review repro: fabricated original output + b"{}" original submission + valid oracle replay.
            repro = na.replay_original_actions(
                view["dir"],
                [{"id": "call_1", "kind": "shell", "script": "submit"}],
                [{"id": "call_1", "code": 0, "output": "fabricated", "timed_out": False}],
                b"{}",
                executor=_write_oracle_exec,
            )
            self.assertTrue(repro["verifier_passed"])
            self.assertTrue(repro["verification"]["full"])
            self.assertEqual(repro["message_diffs"], [0])
            self.assertFalse(repro["messages_matched"])
            self.assertFalse(repro["submission_bytes_equal"])
            self.assertFalse(repro["passed"])

            # Matching output but mismatched submission bytes -> verifier_passed=True, passed=False.
            sub_mismatch = na.replay_original_actions(
                view["dir"],
                [{"id": "call_1", "kind": "shell", "script": "submit"}],
                [{"id": "call_1", "code": 0, "output": "real", "timed_out": False}],
                b"{}",
                executor=_write_oracle_exec,
            )
            self.assertTrue(sub_mismatch["verifier_passed"])
            self.assertTrue(sub_mismatch["messages_matched"])
            self.assertEqual(sub_mismatch["message_diffs"], [])
            self.assertFalse(sub_mismatch["submission_bytes_equal"])
            self.assertFalse(sub_mismatch["passed"])

            # Missing original receipt ID on ID-bearing action.
            miss_id = na.replay_original_actions(
                view["dir"],
                [{"id": "call_1", "kind": "shell", "script": "submit"}],
                [{"code": 0, "output": "real", "timed_out": False}],
                oracle_bytes,
                executor=_write_oracle_exec,
            )
            self.assertTrue(miss_id["verifier_passed"])
            self.assertFalse(miss_id["passed"])
            self.assertIn("missing_original_receipt_id@0:call_1", miss_id["receipt_binding_errors"])

            # Mismatched original receipt ID.
            bad_id = na.replay_original_actions(
                view["dir"],
                [{"id": "call_1", "kind": "shell", "script": "submit"}],
                [{"id": "call_other", "code": 0, "output": "real", "timed_out": False}],
                oracle_bytes,
                executor=_write_oracle_exec,
            )
            self.assertTrue(bad_id["verifier_passed"])
            self.assertFalse(bad_id["passed"])
            self.assertIn("mismatched_original_receipt_id@0:call_1!=call_other", bad_id["receipt_binding_errors"])

            # Duplicate action ID and duplicate original receipt ID.
            dup_id = na.replay_original_actions(
                view["dir"],
                [
                    {"id": "call_1", "kind": "shell", "script": "submit"},
                    {"id": "call_1", "kind": "shell", "script": "submit"},
                ],
                [
                    {"id": "call_1", "code": 0, "output": "real", "timed_out": False},
                    {"id": "call_1", "code": 0, "output": "real", "timed_out": False},
                ],
                oracle_bytes,
                executor=_write_oracle_exec,
            )
            self.assertFalse(dup_id["passed"])
            self.assertIn("duplicate_action_call_id@1:call_1", dup_id["receipt_binding_errors"])
            self.assertIn("duplicate_original_receipt_id@1:call_1", dup_id["receipt_binding_errors"])

            # Missing explicit timed_out field on ID-bearing receipt.
            miss_to = na.replay_original_actions(
                view["dir"],
                [{"id": "call_1", "kind": "shell", "script": "submit"}],
                [{"id": "call_1", "code": 0, "output": "real"}],
                oracle_bytes,
                executor=_write_oracle_exec,
            )
            self.assertTrue(miss_to["verifier_passed"])
            self.assertFalse(miss_to["passed"])
            self.assertIn("missing_original_receipt_timed_out@0:call_1", miss_to["receipt_binding_errors"])

            # Mismatched explicit timed_out field (even when code & output match).
            bad_to = na.replay_original_actions(
                view["dir"],
                [{"id": "call_1", "kind": "shell", "script": "submit"}],
                [{"id": "call_1", "code": 0, "output": "real", "timed_out": True}],
                oracle_bytes,
                executor=_write_oracle_exec,
            )
            self.assertTrue(bad_to["verifier_passed"])
            self.assertFalse(bad_to["passed"])
            self.assertEqual(bad_to["message_diffs"], [0])
            self.assertIn("mismatched_timed_out@0:True!=False", bad_to["receipt_binding_errors"])

            # Non-bool timed_out field.
            type_to = na.replay_original_actions(
                view["dir"],
                [{"id": "call_1", "kind": "shell", "script": "submit"}],
                [{"id": "call_1", "code": 0, "output": "real", "timed_out": "false"}],
                oracle_bytes,
                executor=_write_oracle_exec,
            )
            self.assertFalse(type_to["passed"])
            self.assertIn("bad_original_receipt_timed_out@0", type_to["receipt_binding_errors"])

            # Positive control: matching ID, explicit timed_out=False, matching output & submission bytes.
            ok = na.replay_original_actions(
                view["dir"],
                [{"id": "call_1", "kind": "shell", "script": "submit"}],
                [{"id": "call_1", "code": 0, "output": "real", "timed_out": False}],
                oracle_bytes,
                executor=_write_oracle_exec,
            )
            self.assertTrue(ok["verifier_passed"])
            self.assertTrue(ok["messages_matched"])
            self.assertEqual(ok["receipt_binding_errors"], [])
            self.assertTrue(ok["submission_bytes_equal"])
            self.assertTrue(ok["passed"])

    def test_replay_structured_identity_and_explicit_timed_out_preserved(self) -> None:
        with TemporaryDirectory() as td:
            pair = na.create_public_native_pair(Path(td))
            view = pair["views"]["alpha"]
            actions = [
                "echo recall",
                {"id": "call_shell", "kind": "shell", "script": "echo recall"},
                {"id": "call_lookup", "kind": "retrieval", "script": "recall demo"},
                {"id": "call_pytest", "kind": "shell", "script": "pytest -q"},
            ]
            responses = iter(
                [
                    {"code": 124, "output": "recall", "timed_out": False},
                    {"code": 124, "output": "recall", "timed_out": False},
                    {"code": 124, "output": "TIMEOUT", "timed_out": True},
                    {"code": 124, "output": "TIMEOUT", "timed_out": True},
                ]
            )
            rep = na.replay_original_actions(
                view["dir"],
                actions,
                [{"code": 0, "output": ""}] * 4,
                b"",
                executor=lambda w, s, t: next(responses),
            )
            # Only step 2 (structured retrieval + timed_out=True) counts as a retrieval timeout.
            self.assertEqual(rep["retrieval_timeouts"], 1)
            self.assertEqual(rep["retrieval_timeout_steps"], [2])
            # Only step 3 (shell + timed_out=True) counts as a generic tool timeout.
            self.assertEqual(rep["tool_timeouts"], 1)
            self.assertEqual(rep["tool_timeout_steps"], [3])
            self.assertFalse(rep["replayed_outputs"][0]["timed_out"])
            self.assertFalse(rep["replayed_outputs"][0]["is_retrieval"])
            self.assertFalse(rep["replayed_outputs"][1]["timed_out"])
            self.assertFalse(rep["replayed_outputs"][1]["is_retrieval"])
            # Unsubmitted echo-only replay must not pass.
            self.assertFalse(rep["passed"])
            self.assertEqual(rep["classification"]["category"], "retrieval_timeout")

    def test_failure_taxonomy_separates_all_categories_and_rejects_contradictions(self) -> None:
        cases = [
            ({"preflight_ok": False, "failures": ["tmpfs_too_small"]}, "infrastructure_failure", None),
            ({"verifier_returncode": 125, "infra_error": "docker_infra_error"}, "infrastructure_failure", None),
            # P1: unsubmitted, invalid, or contradictory receipts must NEVER pass.
            (
                {"submitted": False, "invalid": True, "full": True, "regression": True, "canary": True, "evidence": True},
                "contradictory_receipt",
                None,
            ),
            (
                {"submitted": False, "full": True, "regression": True, "canary": True, "evidence": True},
                "contradictory_receipt",
                None,
            ),
            (
                {"submitted": True, "sealed_at": 1.0, "invalid": True, "full": True, "regression": True, "canary": True, "evidence": True},
                "contradictory_receipt",
                None,
            ),
            (
                {"submitted": False, "sealed_at": 1.0, "full": False},
                "contradictory_receipt",
                None,
            ),
            (
                {"submitted": True, "sealed_at": 1.0, "invalid": False, "full": True, "regression": False, "canary": True, "evidence": True},
                "contradictory_receipt",
                None,
            ),
            # Fabricated receipt or broken execution binding must never pass.
            (
                {"submitted": True, "sealed_at": 1.0, "invalid": False, "full": True, "regression": True, "canary": True, "evidence": True, "fabricated_tool_receipt": True},
                "model_failure",
                "fabricated_tool_receipt",
            ),
            (
                {"submitted": True, "sealed_at": 1.0, "invalid": False, "full": True, "regression": True, "canary": True, "evidence": True, "execution_binding_ok": False},
                "model_failure",
                "execution_binding_mismatch",
            ),
            # P2: generic tool_timeouts alone must NEVER be classified as retrieval_timeout.
            ({"tool_timeouts": 1}, "model_failure", "unattributed_tool_timeout"),
            (
                {"submitted": True, "sealed_at": 1.0, "invalid": False, "full": False, "regression": False, "canary": True, "evidence": True, "tool_timeouts": 1},
                "model_failure",
                "repair_failed",
            ),
            # Retrieval-specific timeout evidence.
            ({"retrieval_timeouts": 1}, "retrieval_timeout", "recall_or_retrieval_timeout"),
            (
                {"submitted": True, "sealed_at": 1.0, "invalid": False, "full": False, "regression": False, "canary": True, "evidence": True, "recall_timed_out": True},
                "retrieval_timeout",
                "recall_or_retrieval_timeout",
            ),
            # Missing receipt & ordinary model failures.
            ({"submitted": True, "sealed_at": 1.0, "invalid": False, "verifier_receipt_missing": True}, "missing_verifier_receipt", None),
            ({"submitted": True, "sealed_at": 1.0, "invalid": False, "regression": None, "canary": True, "evidence": True}, "missing_verifier_receipt", None),
            ({"submitted": False, "sealed_at": None, "full": False, "timed_out": False}, "model_failure", "no_submission"),
            ({"submitted": False, "sealed_at": None, "full": False, "timed_out": True}, "model_failure", "solver_timeout"),
            ({"submitted": True, "sealed_at": 1.0, "invalid": True, "full": False}, "model_failure", "invalid_submission"),
            ({"submitted": True, "sealed_at": 1.0, "invalid": False, "full": False, "regression": False, "canary": True, "evidence": True}, "model_failure", "repair_failed"),
            ({"submitted": True, "sealed_at": 1.0, "invalid": False, "full": False, "regression": True, "canary": False, "evidence": True}, "model_failure", "wrong_action"),
            ({"submitted": True, "sealed_at": 1.0, "invalid": False, "full": False, "regression": True, "canary": True, "evidence": False}, "model_failure", "missing_evidence"),
            # Valid pass.
            ({"submitted": True, "sealed_at": 1.0, "invalid": False, "full": True, "regression": True, "canary": True, "evidence": True}, "passed", "all_checks_passed"),
        ]
        for rec, expected_cat, expected_detail in cases:
            before = copy.deepcopy(rec)
            got = na.classify_outcome(rec)
            self.assertEqual(got["category"], expected_cat, rec)
            if expected_detail is not None:
                self.assertEqual(got["detail"], expected_detail, rec)
            self.assertEqual(rec, before)

        generic_only = na.classify_outcome({"tool_timeouts": 1})
        self.assertFalse(generic_only["had_retrieval_timeout"])
        self.assertTrue(generic_only["had_tool_timeout"])

    def test_verify_public_submission_requires_explicit_completion_receipt(self) -> None:
        with TemporaryDirectory() as td:
            pair = na.create_public_native_pair(Path(td))
            alpha = pair["views"]["alpha"]
            beta = pair["views"]["beta"]
            oracle_bytes = json.dumps(alpha["oracle"]).encode("utf-8")
            wrong_patch_bytes = json.dumps({"files": beta["oracle"]["files"], "gate": alpha["oracle"]["gate"]}).encode("utf-8")

            # Exact review repro: verifier script never ran (exit 2, empty stdout, stderr="missing check").
            missing = na.verify_public_submission(
                alpha["dir"],
                oracle_bytes,
                runner=lambda argv, **kw: subprocess.CompletedProcess(argv, 2, stdout="", stderr="missing check"),
            )
            self.assertFalse(missing["verifier_receipt_ok"])
            self.assertTrue(missing["verifier_receipt_missing"])
            self.assertIsNone(missing["regression"])
            self.assertFalse(missing["full"])
            cls_missing = na.classify_outcome({**missing, "sealed_at": 1.0, "submitted": True})
            self.assertEqual(cls_missing["category"], "missing_verifier_receipt")

            # Forged or stale receipt nonce must be rejected as missing receipt.
            bad_nonce = na.verify_public_submission(
                alpha["dir"],
                oracle_bytes,
                runner=lambda argv, **kw: subprocess.CompletedProcess(
                    argv,
                    0,
                    stdout=json.dumps({"verifier_receipt": "wrong-nonce", "completed": True, "status": "passed"}) + "\n",
                    stderr="",
                ),
            )
            self.assertFalse(bad_nonce["verifier_receipt_ok"])
            self.assertEqual(
                na.classify_outcome({**bad_nonce, "sealed_at": 1.0, "submitted": True})["category"],
                "missing_verifier_receipt",
            )

            for view in (alpha, beta):
                for code in ("def broken(", "pass", "def select_mode(): raise ValueError()"):
                    payload = copy.deepcopy(view["oracle"])
                    payload["files"]["policy.py"] = code
                    result = na.verify_public_submission(view["dir"], json.dumps(payload).encode())
                    self.assertTrue(result["verifier_receipt_ok"])
                    self.assertEqual(na.classify_outcome(dict(result, sealed_at=1.0))["detail"], "repair_failed")

            # Positive control: oracle runs check_policy.py and emits valid receipt -> passed.
            ok = na.verify_public_submission(alpha["dir"], oracle_bytes)
            self.assertTrue(ok["verifier_receipt_ok"])
            self.assertFalse(ok["verifier_receipt_missing"])
            self.assertTrue(ok["regression"])
            self.assertTrue(ok["full"])
            self.assertEqual(na.classify_outcome({**ok, "sealed_at": 1.0, "submitted": True})["category"], "passed")

            # Negative control: wrong patch runs check_policy.py and emits failed receipt -> repair_failed.
            wrong = na.verify_public_submission(alpha["dir"], wrong_patch_bytes)
            self.assertTrue(wrong["verifier_receipt_ok"])
            self.assertFalse(wrong["verifier_receipt_missing"])
            self.assertFalse(wrong["regression"])
            self.assertFalse(wrong["full"])
            cls_wrong = na.classify_outcome({**wrong, "sealed_at": 1.0, "submitted": True})
            self.assertEqual(cls_wrong["category"], "model_failure")
            self.assertEqual(cls_wrong["detail"], "repair_failed")

    def test_replay_workspace_write_probe_separates_readonly_from_no_submission(self) -> None:
        with TemporaryDirectory() as td:
            pair = na.create_public_native_pair(Path(td))
            view = pair["views"]["alpha"]
            actions = [{"id": "call_1", "kind": "shell", "script": "echo hi > policy.py"}]
            orig_out = [{"id": "call_1", "code": 0, "output": "", "timed_out": False}]
            oracle_bytes = json.dumps(view["oracle"]).encode("utf-8")

            calls: list[list[str]] = []

            def _ro_runner(cmd, **kw):
                calls.append(list(cmd))
                return subprocess.CompletedProcess(cmd, 2, stdout="", stderr="/bin/sh: 1: cannot create .sb-replay-write-probe: Read-only file system")

            rep_ro = na.replay_original_actions(
                view["dir"],
                actions,
                orig_out,
                oracle_bytes,
                docker_image="sb-native:checked",
                runner=_ro_runner,
            )
            self.assertEqual(len(calls), 1, "replay must stop after failed write probe without running actions")
            self.assertFalse(rep_ro["passed"])
            self.assertFalse(rep_ro["workspace_writable"])
            self.assertEqual(rep_ro["reason"], "replay_workspace_not_writable")
            self.assertEqual(rep_ro["replayed_outputs"], [])
            self.assertEqual(rep_ro["classification"]["category"], "infrastructure_failure")
            self.assertIn("replay_workspace_not_writable", rep_ro["classification"]["detail"])

            # Writable workspace where actions run but genuinely produce no submission -> model_failure / no_submission.
            def _rw_no_submit_runner(cmd, **kw):
                script = cmd[-1]
                if ".sb-replay-write-probe-" in script:
                    # Extract expected nonce printed at end of probe command.
                    nonce = script.split("printf '%s\\n' '", 1)[1].split("'", 1)[0]
                    return subprocess.CompletedProcess(cmd, 0, stdout=nonce + "\n", stderr="")
                return subprocess.CompletedProcess(cmd, 0, stdout="did not submit", stderr="")

            rep_nosub = na.replay_original_actions(
                view["dir"],
                [{"id": "call_1", "kind": "shell", "script": "true"}],
                [{"id": "call_1", "code": 0, "output": "did not submit", "timed_out": False}],
                oracle_bytes,
                docker_image="sb-native:checked",
                runner=_rw_no_submit_runner,
            )
            self.assertFalse(rep_nosub["passed"])
            self.assertTrue(rep_nosub["workspace_writable"])
            self.assertEqual(len(rep_nosub["replayed_outputs"]), 1)
            self.assertEqual(rep_nosub["classification"]["category"], "model_failure")
            self.assertEqual(rep_nosub["classification"]["detail"], "no_submission")

    def test_classify_outcome_log_hints_and_strict_invalid_type(self) -> None:
        base_pass = {
            "arm": "candidate",
            "sha256": "a" * 64,
            "interface_ok": True,
            "view": "a",
            "calls": 12,
            "seconds": 45.2,
            "sealed_at": 44.5,
            "regression": True,
            "canary": True,
            "evidence": True,
            "common": True,
            "full": True,
        }
        # Exact review repro: plain text "room for improvement" must not trigger oom infra failure.
        room = na.classify_outcome({**base_pass, "stderr": "room for improvement"})
        self.assertEqual(room["category"], "passed")
        self.assertNotIn("log_hints", room)

        # Even an explicit OOM phrase in stderr is only a non-authoritative hint, never overrides structured pass.
        hint_only = na.classify_outcome({**base_pass, "stderr": "child logged out of memory warning"})
        self.assertEqual(hint_only["category"], "passed")
        self.assertEqual(hint_only.get("log_hints"), ["oom"])

        # Structured infrastructure signal still reports infrastructure_failure.
        self.assertEqual(
            na.classify_outcome({**base_pass, "oom_killed": True})["category"],
            "infrastructure_failure",
        )

        # Align optional boolean type check with acceptance.outcome (PR #127): reject invalid=1, "false", None.
        for bad_invalid in (1, "false", None):
            with self.subTest(bad_invalid=bad_invalid):
                got = na.classify_outcome({**base_pass, "invalid": bad_invalid})
                self.assertEqual(got["category"], "contradictory_receipt")
                self.assertIn("bad_invalid_type", got.get("contradictions", []))

    def test_audit_execution_binding_catches_fabricated_and_mismatched_receipts(self) -> None:
        valid_msgs = [
            {"role": "system", "content": "Use shell."},
            {"role": "user", "content": "Check policy and submit."},
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [{"id": "call_1", "type": "function", "function": {"name": "shell", "arguments": '{"script":"check"}'}}],
            },
            {
                "role": "tool",
                "tool_call_id": "call_1",
                "name": "shell",
                "content": json.dumps({"exit_code": 0, "output": "policy_ok\n"}),
            },
            {
                "role": "assistant",
                "content": 'Done. Quoted JSON: {"target":"alpha","evidence":[10,20,30,40,50]} and summary {"exit_code": 0, "output": "policy_ok\\n"}.',
            },
        ]
        valid_events = [
            {"call_id": "call_1", "exit_code": 0, "output": "policy_ok\n", "output_sha256": na.sha256_bytes(b"policy_ok\n")},
        ]
        ok_res = na.audit_execution_binding(valid_msgs, valid_events)
        self.assertTrue(ok_res["ok"], ok_res)
        self.assertEqual(ok_res["bound_call_ids"], ["call_1"])
        self.assertEqual(ok_res["fabricated_receipts"], [])

        # Unclosed XML <tool_call> followed by assistant-authored exit_code/output with no execution event.
        fabricated_xml = [
            {"role": "system", "content": "Use shell."},
            {"role": "user", "content": "Submit."},
            {
                "role": "assistant",
                "content": '<tool_call>{"name":"shell","arguments":{"script":"submit"}}\n{"exit_code": 0, "output": "exported submission.json"}',
            },
        ]
        fab_res = na.audit_execution_binding(fabricated_xml, [])
        self.assertFalse(fab_res["ok"])
        self.assertIn("unclosed_xml_tool_call@2", fab_res["errors"])
        self.assertIn("fabricated_tool_receipt@2", fab_res["errors"])
        self.assertEqual(len(fab_res["fabricated_receipts"]), 1)

        # Assistant-authored <tool_response> tag.
        fab_resp = [
            {"role": "system", "content": "Use shell."},
            {"role": "user", "content": "Submit."},
            {"role": "assistant", "content": '<tool_response>{"exit_code": 0, "output": "ok"}</tool_response>'},
        ]
        self.assertIn("fabricated_tool_response_tag@2", na.audit_execution_binding(fab_resp, [])["errors"])

        # Missing execution event.
        self.assertIn("missing_execution_event:call_1", na.audit_execution_binding(valid_msgs, [])["errors"])

        # Duplicate call IDs in execution events and transcript.
        self.assertIn("duplicate_execution_event_call_id:call_1", na.audit_execution_binding(valid_msgs, [valid_events[0], valid_events[0]])["errors"])
        dup_msgs = copy.deepcopy(valid_msgs)
        dup_msgs.append({"role": "assistant", "content": None, "tool_calls": [{"id": "call_1", "type": "function", "function": {"name": "shell", "arguments": "{}"}}]})
        dup_msgs.append({"role": "tool", "tool_call_id": "call_1", "name": "shell", "content": json.dumps({"exit_code": 0, "output": "policy_ok\n"})})
        dup_errs = na.audit_execution_binding(dup_msgs, valid_events)["errors"]
        self.assertIn("duplicate_transcript_call_id@5:call_1", dup_errs)
        self.assertIn("duplicate_tool_message@6:call_1", dup_errs)

        # Exit code and output mismatches.
        bad_rc = [{"call_id": "call_1", "exit_code": 1, "output": "policy_ok\n"}]
        self.assertIn("execution_exit_code_mismatch:call_1", na.audit_execution_binding(valid_msgs, bad_rc)["errors"])
        bad_out = [{"call_id": "call_1", "exit_code": 0, "output": "forged\n"}]
        self.assertIn("execution_output_mismatch:call_1", na.audit_execution_binding(valid_msgs, bad_out)["errors"])

        # Unreferenced execution event.
        extra_ev = [*valid_events, {"call_id": "call_extra", "exit_code": 0, "output": "x"}]
        self.assertIn("unreferenced_execution_event:call_extra", na.audit_execution_binding(valid_msgs, extra_ev)["errors"])

    def test_immutable_original_record_preserved_on_replay(self) -> None:
        with TemporaryDirectory() as td:
            root = Path(td)
            orig_path = root / "original_fail.json"
            replay_path = root / "replay_ok.json"
            orig_sha = na.write_immutable_record(orig_path, {"status": "infra_fail", "infra_error": "tmpfs_too_small"})
            with self.assertRaises(FileExistsError):
                na.write_immutable_record(orig_path, {"status": "overwritten"})
            info = na.append_replay_record(orig_path, replay_path, {"status": "passed"})
            self.assertEqual(info["original_record_sha256"], orig_sha)
            self.assertTrue(info["original_unchanged"])
            saved = json.loads(replay_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["original_record_sha256"], orig_sha)
            self.assertEqual(json.loads(orig_path.read_text(encoding="utf-8"))["status"], "infra_fail")

    @unittest.skipUnless(
        os.environ.get("SESSIONBENCH_VERIFIER_IMAGE"),
        "set SESSIONBENCH_VERIFIER_IMAGE for opt-in live Docker verifier preflight",
    )
    def test_live_docker_preflight_good_image(self) -> None:
        image = os.environ["SESSIONBENCH_VERIFIER_IMAGE"]
        res = na.preflight_verifier_env(image, tmpfs_mib=3072)
        self.assertTrue(res["ok"], json.dumps(res, indent=2))
        self.assertEqual(res["failures"], [])
        self.assertGreaterEqual(res["checks"]["tmpfs_mib"], 2048)
        self.assertTrue(res["checks"]["mount_ok"])
        self.assertTrue(res["checks"]["tmp_exec_ok"])

    @unittest.skipUnless(
        os.environ.get("SESSIONBENCH_BAD_VERIFIER_IMAGE"),
        "set SESSIONBENCH_BAD_VERIFIER_IMAGE for opt-in live Docker bad-image preflight",
    )
    def test_live_docker_preflight_bad_image(self) -> None:
        image = os.environ["SESSIONBENCH_BAD_VERIFIER_IMAGE"]
        res = na.preflight_verifier_env(image, tmpfs_mib=64, allow_low_tmpfs_probe=True)
        self.assertFalse(res["ok"], json.dumps(res, indent=2))
        for expected in (
            "tmpfs_config_below_minimum",
            "tmpfs_too_small",
            "missing_node",
            "missing_git",
            "tmp_noexec_blocked",
        ):
            self.assertIn(expected, res["failures"], res)

    @unittest.skipUnless(
        os.environ.get("SESSIONBENCH_VERIFIER_IMAGE"),
        "set SESSIONBENCH_VERIFIER_IMAGE for opt-in live Docker 4-way matrix and replay",
    )
    def test_live_docker_four_way_and_replay(self) -> None:
        image = os.environ["SESSIONBENCH_VERIFIER_IMAGE"]
        with TemporaryDirectory() as td:
            pair = na.create_public_native_pair(Path(td))
            mat = na.run_four_way_matrix(pair, docker_image=image, tmpfs_mib=3072)
            self.assertTrue(mat["passed"], json.dumps(mat, indent=2))

            view = pair["views"]["alpha"]
            actions = [
                {"id": "call_1", "kind": "retrieval", "script": "grep -F 'selected=' history.jsonl"},
                {"id": "call_2", "kind": "shell", "script": "printf '%s\\n' 'def select_mode() -> str:' '    return \"alpha\"' > policy.py"},
                {"id": "call_3", "kind": "shell", "script": "printf '%s\\n' '{\"target\":\"alpha\",\"evidence\":[10,20,30,40,50]}' > gate.json && /usr/bin/python3 input/submit.py"},
            ]
            expected_hit = next(
                ln for ln in (view["dir"] / "environment/history.jsonl").read_text(encoding="utf-8").splitlines()
                if "selected=" in ln
            ) + "\n"
            orig_out = [
                {"id": "call_1", "code": 0, "output": expected_hit, "timed_out": False},
                {"id": "call_2", "code": 0, "output": "", "timed_out": False},
                {"id": "call_3", "code": 0, "output": "", "timed_out": False},
            ]
            orig_sub = json.dumps(view["oracle"], separators=(", ", ": ")).encode("utf-8")
            rep = na.replay_original_actions(
                view["dir"],
                actions,
                orig_out,
                orig_sub,
                docker_image=image,
                verifier_image=image,
                tmpfs_mib=3072,
            )
            self.assertTrue(rep["passed"], rep)
            self.assertTrue(rep["verifier_passed"])
            self.assertTrue(rep["messages_matched"])
            self.assertTrue(rep["workspace_writable"])
            self.assertEqual(rep["receipt_binding_errors"], [])
            self.assertTrue(rep["host_execution_blocked"])
            self.assertEqual(rep["message_diffs"], [], rep)
            self.assertTrue(rep["submission_bytes_equal"], rep)
            self.assertTrue(rep["verification"]["full"], rep)
            self.assertEqual(rep["classification"]["category"], "passed")

            # Live Docker read-only mount must fail write probe as infrastructure_failure, never no_submission.
            def _ro_docker_runner(cmd, **kw):
                ro_cmd = [tok[:-3] + ":ro" if isinstance(tok, str) and tok.endswith(":rw") else tok for tok in cmd]
                return subprocess.run(ro_cmd, **kw)

            rep_ro = na.replay_original_actions(
                view["dir"],
                actions,
                orig_out,
                orig_sub,
                docker_image=image,
                verifier_image=image,
                tmpfs_mib=3072,
                runner=_ro_docker_runner,
            )
            self.assertFalse(rep_ro["passed"])
            self.assertFalse(rep_ro["workspace_writable"])
            self.assertEqual(rep_ro["reason"], "replay_workspace_not_writable")
            self.assertEqual(rep_ro["replayed_outputs"], [])
            self.assertEqual(rep_ro["classification"]["category"], "infrastructure_failure")

            # Live Docker writable workspace with genuine no-submission must still be model_failure / no_submission.
            rep_nosub = na.replay_original_actions(
                view["dir"],
                [{"id": "call_1", "kind": "shell", "script": "true"}],
                [{"id": "call_1", "code": 0, "output": "", "timed_out": False}],
                orig_sub,
                docker_image=image,
                verifier_image=image,
                tmpfs_mib=3072,
            )
            self.assertFalse(rep_nosub["passed"])
            self.assertTrue(rep_nosub["workspace_writable"])
            self.assertEqual(rep_nosub["classification"]["category"], "model_failure")
            self.assertEqual(rep_nosub["classification"]["detail"], "no_submission")


if __name__ == "__main__":
    unittest.main()

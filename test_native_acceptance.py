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
            self.assertEqual(rep["receipt_binding_errors"], [])
            self.assertTrue(rep["host_execution_blocked"])
            self.assertEqual(rep["message_diffs"], [], rep)
            self.assertTrue(rep["submission_bytes_equal"], rep)
            self.assertTrue(rep["verification"]["full"], rep)
            self.assertEqual(rep["classification"]["category"], "passed")


if __name__ == "__main__":
    unittest.main()

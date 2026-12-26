"""Stdlib unittest suite for trajectory_contract.py using public-safe fixtures."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import trajectory_contract as tc

ROOT = Path(__file__).resolve().parent
FIXTURES = ROOT / "tests" / "fixtures" / "trajectory_contract"


def _load_fixture(name: str) -> list:
    obj = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return obj if isinstance(obj, list) else [obj]


class TrajectoryContractTests(unittest.TestCase):
    def test_valid_canonical_fixture_passes(self) -> None:
        rows = _load_fixture("valid_native_canonical.json")
        self.assertEqual(len(rows), 1)
        self.assertEqual(tc.validate_record(rows[0]), [])

    def test_valid_measured_zero_tokens_fixture_passes(self) -> None:
        rows = _load_fixture("valid_measured_zero_tokens.json")
        self.assertEqual(tc.validate_record(rows[0]), [])
        summary = tc.summarize_token_accounting(rows)
        self.assertEqual(summary["measured_records"], 1)
        self.assertEqual(summary["excluded_incomplete_records"], 0)
        self.assertTrue(summary["complete_cost_coverage"])
        self.assertEqual(summary["totals"]["total_tokens"], 0)
        self.assertEqual(summary["means"]["total_tokens"], 0.0)

    def test_negative_input_truncated_512_fails_closed(self) -> None:
        errs = tc.validate_record(_load_fixture("neg_input_truncated_512.json")[0])
        self.assertTrue(any(e.startswith("input_truncated@") and "trailing_ellipsis" in e for e in errs))

    def test_negative_output_clipped_fails_closed(self) -> None:
        errs = tc.validate_record(_load_fixture("neg_output_clipped.json")[0])
        self.assertTrue(any(e.startswith("output_clipped@") for e in errs))

    def test_negative_tool_mismatch_fails_closed(self) -> None:
        errs = tc.validate_record(_load_fixture("neg_tool_mismatch.json")[0])
        self.assertTrue(any(e.startswith("orphan_tool_call_id@") for e in errs))
        self.assertTrue(any(e.startswith("undeclared_tool@") for e in errs))
        self.assertTrue(any(e.startswith("malformed_tool_args_json@") for e in errs))

    def test_negative_privacy_leak_fails_closed(self) -> None:
        errs = tc.validate_record(_load_fixture("neg_privacy_leak.json")[0])
        self.assertIn("privacy_local_home_path_leak", errs)
        self.assertIn("privacy_secret_pattern_hit", errs)

    def test_negative_model_specific_leak_fails_closed(self) -> None:
        errs = tc.validate_record(_load_fixture("neg_model_specific_leak.json")[0])
        self.assertTrue(any(e.startswith("model_specific_keys_in_canonical:") for e in errs))
        self.assertTrue(any(e.startswith("model_specific_marker@") for e in errs))

    def test_negative_split_leak_fails_closed(self) -> None:
        rows = _load_fixture("neg_split_leak.json")
        self.assertEqual(tc.validate_record(rows[0]), [])
        self.assertEqual(tc.validate_record(rows[1]), [])
        res = tc.audit_splits([rows[0]], [rows[1]])
        self.assertFalse(res["passed"])
        self.assertEqual(res["pair_overlap"], ["demo-pair-a"])
        self.assertTrue(res["train"]["token_accounting"]["complete_cost_coverage"])

    def test_echo_only_submission_rejected_even_with_matching_receipt_hashes(self) -> None:
        echo_rec = _load_fixture("neg_echo_only_submission.json")[0]
        diag = tc.inspect_submission_diagnostics(echo_rec)
        self.assertTrue(diag["mentions_gate_json"])
        self.assertTrue(diag["mentions_submit_py"])
        errs = tc.validate_record(echo_rec)
        self.assertIn("gate_action_not_a_write", errs)
        self.assertIn("submission_action_not_executable", errs)

        # Missing receipts also fail closed even when shell scripts are valid.
        no_receipts = _load_fixture("valid_native_canonical.json")[0]
        del no_receipts["verification"]["gate"]
        del no_receipts["verification"]["submission"]
        miss_errs = tc.validate_record(no_receipts)
        self.assertIn("missing_verification_gate", miss_errs)
        self.assertIn("missing_verification_submission", miss_errs)

        # Nonzero exit code on the bound tool call fails closed.
        bad_exit = _load_fixture("valid_native_canonical.json")[0]
        bad_exit["messages"][5]["content"] = json.dumps({"exit_code": 1, "output": "boom", "truncated": False})
        exit_errs = tc.validate_record(bad_exit)
        self.assertIn("gate_tool_exit_nonzero", exit_errs)
        self.assertIn("submission_tool_exit_nonzero", exit_errs)

        # Target mismatch, boolean evidence, and unsafe submission path fail closed.
        bad_fields = _load_fixture("valid_native_canonical.json")[0]
        bad_fields["verification"]["gate"]["target"] = "wrong_target"
        bad_fields["verification"]["gate"]["evidence"] = [True]
        bad_fields["verification"]["submission"]["files"] = ["../escape.py"]
        bad_fields["verification"]["submission"]["exit_code"] = False
        field_errs = tc.validate_record(bad_fields)
        self.assertIn("gate_target_mismatch", field_errs)
        self.assertIn("bad_gate_evidence", field_errs)
        self.assertIn("bad_submission_files", field_errs)
        self.assertIn("bad_submission_exit_code", field_errs)

    def test_native_submission_rejects_renamed_tool_and_missing_receipts(self) -> None:
        renamed = _load_fixture("valid_native_canonical.json")[0]
        renamed["tools"][0]["function"]["name"] = "terminal"
        for m in renamed["messages"]:
            if m.get("role") == "assistant" and m.get("tool_calls"):
                for call in m["tool_calls"]:
                    call["function"]["name"] = "terminal"
            elif m.get("role") == "tool":
                m["name"] = "terminal"
        # Keeping receipts still fails because no supported execution tool is declared.
        kept_errs = tc.validate_record(renamed)
        self.assertIn("missing_supported_execution_tool:shell", kept_errs)
        # Dropping receipts must also fail unconditionally under require_native_submission=True.
        del renamed["verification"]["gate"]
        del renamed["verification"]["submission"]
        dropped_errs = tc.validate_record(renamed)
        self.assertIn("missing_supported_execution_tool:shell", dropped_errs)
        self.assertIn("missing_verification_gate", dropped_errs)
        self.assertIn("missing_verification_submission", dropped_errs)

    def test_reused_completed_tool_call_id_rejected(self) -> None:
        reused = _load_fixture("valid_native_canonical.json")[0]
        reused["messages"][2]["tool_calls"][0]["id"] = "call_2"
        reused["messages"][3]["tool_call_id"] = "call_2"
        errs = tc.validate_record(reused)
        self.assertIn("duplicate_tool_call_id@4:call_2", errs)
        self.assertIn("non_unique_gate_tool_call_id", errs)
        self.assertIn("non_unique_submission_tool_call_id", errs)

    def test_shell_action_helpers_distinguish_echo_from_real_actions(self) -> None:
        self.assertFalse(tc._script_writes_gate_json("echo gate.json submit.py"))
        self.assertFalse(tc._script_writes_gate_json("echo 'x > gate.json'"))
        self.assertFalse(tc._script_executes_submit_py("echo gate.json submit.py"))
        self.assertFalse(tc._script_executes_submit_py("printf '%s\\n' submit.py"))
        self.assertTrue(tc._script_writes_gate_json("echo '{}' > gate.json"))
        self.assertTrue(tc._script_writes_gate_json("cat <<'EOF' | tee ./gate.json\n{}\nEOF"))
        self.assertTrue(tc._script_writes_gate_json("python3 -c 'import json; json.dump({}, open(\"gate.json\",\"w\"))'"))
        self.assertTrue(tc._script_executes_submit_py('FOO=1 python "$SB_INPUT_DIR/submit.py"'))
        self.assertTrue(tc._script_executes_submit_py("uv run python3 submit.py"))

    def test_malformed_nested_row_rejected_and_export_continues(self) -> None:
        rows = _load_fixture("neg_malformed_nested_row.json")
        accepted, rejected = tc.export_canonical(rows)
        self.assertEqual(len(accepted), 1)
        self.assertEqual(len(rejected), 1)
        self.assertEqual(rejected[0]["index"], 0)
        self.assertIn("bad_message_type@1", rejected[0]["errors"])

        # Additional malformed shapes must never raise AttributeError/TypeError.
        good = _load_fixture("valid_native_canonical.json")[0]
        bad_shapes = [
            None,
            "not-a-dict",
            {**copy.deepcopy(good), "messages": "not-a-list"},
            {**copy.deepcopy(good), "messages": [good["messages"][0], good["messages"][1], {"role": "assistant", "content": None, "tool_calls": "bad"}, good["messages"][-1]]},
            {**copy.deepcopy(good), "messages": [good["messages"][0], good["messages"][1], {"role": "assistant", "content": None, "tool_calls": [None, {"id": "c1", "function": "not-a-dict"}]}, good["messages"][-1]]},
            {**copy.deepcopy(good), "messages": [*good["messages"][:-1], None]},
            {**copy.deepcopy(good), "tools": [None, {"function": "bad"}]},
        ]
        acc2, rej2 = tc.export_canonical([*bad_shapes, good])
        self.assertEqual(len(acc2), 1)
        self.assertEqual(len(rej2), len(bad_shapes))
        self.assertIn("record_not_dict", rej2[0]["errors"])
        self.assertIn("bad_messages_type", rej2[2]["errors"])
        self.assertIn("bad_tool_calls@2", rej2[3]["errors"])
        self.assertIn("bad_tool_call_type@2:0", rej2[4]["errors"])
        self.assertIn("bad_tool_function_type@2:1", rej2[4]["errors"])
        self.assertIn("bad_message_type@6", rej2[5]["errors"])
        self.assertIn("bad_tool_def_type@0", rej2[6]["errors"])
        self.assertIn("bad_tool_def_function_type@1", rej2[6]["errors"])

    def test_token_accounting_empty_partial_measured_zero_and_unavailable(self) -> None:
        empty_ta = _load_fixture("neg_empty_token_accounting.json")[0]
        empty_errs = tc.validate_record(empty_ta)
        for key in tc.TOKEN_ACCOUNTING_INT_KEYS:
            self.assertIn(f"missing_token_accounting_counter:{key}", empty_errs)

        missing_ta = _load_fixture("valid_native_canonical.json")[0]
        del missing_ta["token_accounting"]
        self.assertIn("missing_field:token_accounting", tc.validate_record(missing_ta))

        partial_ta = _load_fixture("valid_native_canonical.json")[0]
        del partial_ta["token_accounting"]["thinking_tokens"]
        self.assertIn("missing_token_accounting_counter:thinking_tokens", tc.validate_record(partial_ta))

        bool_ta = _load_fixture("valid_native_canonical.json")[0]
        bool_ta["token_accounting"]["prompt_tokens"] = False
        self.assertIn("bad_token_accounting_value:prompt_tokens", tc.validate_record(bool_ta))

        unavail = _load_fixture("valid_native_canonical.json")[0]
        unavail["token_accounting"] = {"status": "unavailable", "reason": "provider_omitted_usage"}
        self.assertIn("incomplete_token_accounting_not_allowed", tc.validate_record(unavail))
        self.assertEqual(tc.validate_record(unavail, allow_incomplete_token_accounting=True), [])

        unavail_no_reason = copy.deepcopy(unavail)
        del unavail_no_reason["token_accounting"]["reason"]
        self.assertIn(
            "missing_token_accounting_incomplete_reason",
            tc.validate_record(unavail_no_reason, allow_incomplete_token_accounting=True),
        )

        # Cost summary excludes unavailable & empty records instead of treating them as 0,
        # while retaining explicit measured zeros.
        measured_nonzero = _load_fixture("valid_native_canonical.json")[0]
        measured_zero = _load_fixture("valid_measured_zero_tokens.json")[0]
        summary = tc.summarize_token_accounting([measured_nonzero, measured_zero, unavail, empty_ta])
        self.assertEqual(summary["total_records"], 4)
        self.assertEqual(summary["measured_records"], 2)
        self.assertEqual(summary["excluded_incomplete_records"], 2)
        self.assertFalse(summary["complete_cost_coverage"])
        self.assertEqual(summary["totals"]["total_tokens"], 1420)
        self.assertEqual(summary["means"]["total_tokens"], 710.0)
        self.assertEqual(summary["excluded_reasons"], {"unavailable": 1, "missing_or_invalid_counters": 1})

        # audit_splits surfaces excluded incomplete records accurately.
        split_res = tc.audit_splits([measured_nonzero, unavail], [measured_zero])
        self.assertEqual(split_res["train"]["token_accounting"]["measured_records"], 1)
        self.assertEqual(split_res["train"]["token_accounting"]["excluded_incomplete_records"], 1)
        self.assertFalse(split_res["train"]["token_accounting"]["complete_cost_coverage"])
        self.assertEqual(split_res["valid"]["token_accounting"]["means"]["total_tokens"], 0.0)

    def test_unclosed_heredoc_and_bad_token_accounting_rejected(self) -> None:
        self.assertEqual(tc.check_command_truncation("python3 - <<'EOF'\nprint(1)\n"), "unclosed_heredoc:EOF")
        rec = _load_fixture("valid_native_canonical.json")[0]
        rec["token_accounting"]["cache_read_tokens"] = -1
        self.assertIn("bad_token_accounting_value:cache_read_tokens", tc.validate_record(rec))

    def test_static_safety_blocks_unsafe_commands(self) -> None:
        self.assertIn("worker_escape_rel", tc.static_safety_check("cat ../worker/history.jsonl"))
        self.assertIn("curl_call", tc.static_safety_check("curl https://example.com"))
        self.assertIn("git_push", tc.static_safety_check("git push origin main"))
        self.assertIn("local_home_path", tc.static_safety_check("cat /Users/exampleuser/file"))
        self.assertEqual(tc.static_safety_check("echo ok > gate.json && ls -la"), [])

    def test_replay_forbids_host_mode_and_supports_plan_mode(self) -> None:
        good = _load_fixture("valid_native_canonical.json")[0]
        for forbidden in ("host", "local", "shell"):
            res = tc.replay_check(good, mode=forbidden)
            self.assertFalse(res["passed"])
            self.assertEqual(res["reason"], "unsupported_replay_mode_host_exec_forbidden")
            self.assertTrue(res["host_execution_blocked"])

        plan = tc.replay_check(good, mode="plan")
        self.assertTrue(plan["passed"])
        self.assertEqual(plan["mode"], "plan")
        self.assertTrue(plan["static_safety_passed"])
        self.assertTrue(plan["host_execution_blocked"])
        self.assertEqual(plan["step_count"], 2)

        unsafe = {
            "messages": [
                {"role": "assistant", "content": None, "tool_calls": [
                    {"id": "call_1", "type": "function", "function": {"name": "shell", "arguments": json.dumps({"script": "cat ../worker/history.jsonl"})}}
                ]}
            ]
        }
        blocked = tc.replay_check(unsafe, mode="plan")
        self.assertFalse(blocked["passed"])
        self.assertEqual(blocked["reason"], "static_safety_blocked")

        malformed = {"messages": [None]}
        bad_replay = tc.replay_check(malformed, mode="plan")
        self.assertFalse(bad_replay["passed"])
        self.assertEqual(bad_replay["reason"], "invalid_shell_actions")

    def test_docker_replay_command_hardening_flags(self) -> None:
        cmd = tc.build_docker_replay_cmd("alpine:3.20", Path("."), "echo ok")
        for flag in (
            "--rm",
            "--network=none",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--read-only",
            "--pids-limit=64",
            "--memory=256m",
            "65534:65534",
        ):
            self.assertIn(flag, cmd)

    def test_export_cli_is_deterministic_and_isolates_bad_rows(self) -> None:
        good = _load_fixture("valid_native_canonical.json")[0]
        bad_nested = _load_fixture("neg_malformed_nested_row.json")[0]
        bad_echo = _load_fixture("neg_echo_only_submission.json")[0]
        with TemporaryDirectory() as td:
            root = Path(td)
            inp = root / "raw.jsonl"
            inp.write_text(
                json.dumps(bad_nested) + "\n" + json.dumps(bad_echo) + "\n" + json.dumps(good) + "\n",
                encoding="utf-8",
            )
            out1, out2 = root / "c1.jsonl", root / "c2.jsonl"
            m1, m2 = root / "m1.json", root / "m2.json"
            rej = root / "rej.jsonl"
            self.assertEqual(
                tc.main(["export", "--input", str(inp), "--output", str(out1), "--manifest", str(m1), "--rejected", str(rej)]),
                0,
            )
            self.assertEqual(
                tc.main(["export", "--input", str(inp), "--output", str(out2), "--manifest", str(m2)]),
                0,
            )
            d1, d2 = json.loads(m1.read_text()), json.loads(m2.read_text())
            self.assertEqual(d1["accepted"], 1)
            self.assertEqual(d1["rejected"], 2)
            self.assertEqual(d1["output_sha256"], d2["output_sha256"])
            self.assertTrue(d1["token_accounting"]["complete_cost_coverage"])
            self.assertEqual(len(rej.read_text(encoding="utf-8").splitlines()), 2)

    def test_cli_validate_rejects_bad_fixtures(self) -> None:
        self.assertEqual(tc.main(["validate", str(FIXTURES / "valid_native_canonical.json")]), 0)
        self.assertEqual(tc.main(["validate", str(FIXTURES / "valid_measured_zero_tokens.json")]), 0)
        self.assertEqual(tc.main(["validate", str(FIXTURES / "neg_input_truncated_512.json")]), 1)
        self.assertEqual(tc.main(["validate", str(FIXTURES / "neg_echo_only_submission.json")]), 1)
        self.assertEqual(tc.main(["validate", str(FIXTURES / "neg_malformed_nested_row.json")]), 1)
        self.assertEqual(tc.main(["validate", str(FIXTURES / "neg_empty_token_accounting.json")]), 1)

    @unittest.skipUnless(
        os.environ.get("SESSIONBENCH_TRAJECTORY_DOCKER_IMAGE"),
        "set SESSIONBENCH_TRAJECTORY_DOCKER_IMAGE for opt-in isolated Docker replay",
    )
    def test_live_docker_isolated_replay(self) -> None:
        image = os.environ["SESSIONBENCH_TRAJECTORY_DOCKER_IMAGE"]
        rec = {
            "messages": [
                {"role": "assistant", "content": None, "tool_calls": [
                    {"id": "call_1", "type": "function", "function": {"name": "shell", "arguments": json.dumps({"script": "echo '{\"target\":\"a\",\"evidence\":[1]}' > gate.json && test -f gate.json && sh submit.sh"})}}
                ]}
            ]
        }
        with TemporaryDirectory() as td:
            wd = Path(td)
            (wd / "submit.sh").write_text("#!/bin/sh\necho submitted\n", encoding="utf-8")
            res = tc.replay_check(rec, wd, mode="docker", docker_image=image, timeout_s=30)
            self.assertTrue(res["passed"], res)
            self.assertEqual(res["clipped_calls"], 0)
            # Caller workdir must remain unmutated (replay runs on a fresh temp copy).
            self.assertFalse((wd / "gate.json").exists())


if __name__ == "__main__":
    unittest.main()

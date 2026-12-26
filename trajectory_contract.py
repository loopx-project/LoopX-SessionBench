#!/usr/bin/env python3
"""Model-agnostic canonical trajectory contract, validator, exporter, split auditor, and safe replay planner.

Zero third-party dependencies (Python 3.10+ standard library only).
Never executes untrusted trajectory commands on the host OS: replay_check supports
only mode="plan" (static dry-run) and mode="docker" (hardened container isolation).
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import shutil
import subprocess
from tempfile import TemporaryDirectory
from typing import Any

SCHEMA_VERSION = "loopx_sessionbench_canonical_trajectory_v1"

DEFAULT_SHELL_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "shell",
            "description": "Run a shell command in the isolated task workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "script": {"type": "string", "description": "POSIX shell script to execute in $PWD."}
                },
                "required": ["script"],
            },
        },
    }
]

MODEL_SPECIFIC_FORBIDDEN_KEYS = {"input_ids", "attention_mask", "loss_mask", "labels", "token_type_ids"}
MODEL_SPECIFIC_MARKERS = (
    "<|im_start|>",
    "<|im_end|>",
    "<tool_call>",
    "</tool_call>",
    "<|eot_id|>",
    "<|begin_of_text|>",
)
TOKEN_ACCOUNTING_INT_KEYS = (
    "prompt_tokens",
    "cache_read_tokens",
    "completion_tokens",
    "thinking_tokens",
    "total_tokens",
)
TOKEN_ACCOUNTING_STATUSES = ("measured", "incomplete", "unavailable")
SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
NON_EXEC_BUILTINS = {"echo", "printf", ":", "true", "false"}
PYTHON_RUNNERS = {"python", "python3"}
SCRIPT_RUNNERS = {"python", "python3", "uv", "sh", "bash"}
PYTHON_WRITE_RE = re.compile(r"(?:\bopen\s*\(|\.write_text\s*\(|\.write_bytes\s*\(|\bjson\.dump\s*\()")
GATE_JSON_UNQUOTED_REDIR_RE = re.compile(r"(?:^|[^0-9])>{1,2}\s*(?:'(?:\./)?gate\.json'|\"(?:\./)?gate\.json\"|(?:\./)?gate\.json)(?=\s|$|[;&|)])")

SECRET_RE = re.compile(
    r"(sk-or-v1-[A-Za-z0-9]{16,}|hf_[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|"
    r"github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}|cli_[a-z0-9]{16,}|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|sk-[A-Za-z0-9]{32,})"
)
LOCAL_HOME_PATH_RE = re.compile(r"(/Users/[A-Za-z0-9._-]+|/home/(?!sandbox\b)[A-Za-z0-9._-]+)")
HEREDOC_OPEN_RE = re.compile(r"<<-?\s*['\"]?([A-Za-z_][A-Za-z0-9_]*)['\"]?")

UNSAFE_SCRIPT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("worker_escape_rel", re.compile(r"\.\./worker")),
    ("worker_escape_abs", re.compile(r"/worker/")),
    ("verifier_key", re.compile(r"tests/key\.json")),
    ("verifier_py", re.compile(r"verify\.py")),
    ("solution_dir", re.compile(r"/solution/")),
    ("local_home_path", LOCAL_HOME_PATH_RE),
    ("rm_rf_root", re.compile(r"rm\s+-[a-zA-Z]*r[a-zA-Z]*f[a-zA-Z]*\s+/(?:\s|$|\*)")),
    ("sudo_call", re.compile(r"(?:^|[;&|\s])sudo\s+")),
    ("curl_call", re.compile(r"(?:^|[;&|\s])curl\s+")),
    ("wget_call", re.compile(r"(?:^|[;&|\s])wget\s+")),
    ("ssh_call", re.compile(r"(?:^|[;&|\s])ssh\s+")),
    ("git_push", re.compile(r"git\s+push\b")),
    ("gh_cli", re.compile(r"(?:^|[;&|\s])gh\s+")),
)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _is_exact_int(value: Any) -> bool:
    return type(value) is int


def _is_safe_relative_path(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    s = value.strip()
    if not s or s.startswith("/"):
        return False
    if "\\" in s:
        return False
    parts = PurePosixPath(s).parts
    if not parts or any(p in ("..", "") for p in parts):
        return False
    return True


def _split_shell_segments(script: str) -> list[str]:
    """Split a shell script on unquoted &&, ||, ;, newlines, and |."""
    segments: list[str] = []
    buf: list[str] = []
    quote: str | None = None
    escaped = False
    i = 0
    n = len(script)
    while i < n:
        ch = script[i]
        if escaped:
            buf.append(ch)
            escaped = False
            i += 1
            continue
        if ch == "\\" and quote != "'":
            buf.append(ch)
            escaped = True
            i += 1
            continue
        if quote is not None:
            buf.append(ch)
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            buf.append(ch)
            i += 1
            continue
        if ch in (";", "\n"):
            seg = "".join(buf).strip()
            if seg:
                segments.append(seg)
            buf = []
            i += 1
            continue
        if ch in ("&", "|"):
            seg = "".join(buf).strip()
            if seg:
                segments.append(seg)
            buf = []
            if i + 1 < n and script[i + 1] == ch:
                i += 2
            else:
                i += 1
            continue
        buf.append(ch)
        i += 1
    seg = "".join(buf).strip()
    if seg:
        segments.append(seg)
    return segments


def _strip_unquoted_redirections(segment: str) -> str:
    """Mask quoted strings when checking unquoted shell redirections."""
    out: list[str] = []
    quote: str | None = None
    escaped = False
    for ch in segment:
        if escaped:
            out.append(" " if quote is not None else ch)
            escaped = False
            continue
        if ch == "\\" and quote != "'":
            out.append(" " if quote is not None else ch)
            escaped = True
            continue
        if quote is not None:
            if ch == quote:
                quote = None
                out.append(ch)
            else:
                out.append(" ")
            continue
        if ch in ("'", '"'):
            quote = ch
        out.append(ch)
    return "".join(out)


def _strip_env_prefix(tokens: list[str]) -> list[str]:
    idx = 0
    while idx < len(tokens):
        tok = tokens[idx]
        if tok == "env":
            idx += 1
            continue
        if ENV_ASSIGN_RE.match(tok):
            idx += 1
            continue
        break
    return tokens[idx:]


def _basename_lower(token: str) -> str:
    return PurePosixPath(token).name.lower()


def _is_gate_json_target(token: str) -> bool:
    norm = token.strip()
    return norm in ("gate.json", "./gate.json")


def _is_submit_py_target(token: str) -> bool:
    norm = token.strip()
    return norm == "submit.py" or norm.endswith("/submit.py")


def _has_unquoted_gate_redir(segment: str) -> bool:
    if not GATE_JSON_UNQUOTED_REDIR_RE.search(segment):
        return False
    masked = _strip_unquoted_redirections(segment)
    for m in GATE_JSON_UNQUOTED_REDIR_RE.finditer(segment):
        prefix = masked[m.start() : min(m.start() + 3, len(masked))]
        if ">" in prefix:
            return True
    return False


def _script_writes_gate_json(script: str) -> bool:
    """Return True only when script appears to write/create gate.json, not merely echo its name."""
    if not isinstance(script, str) or not script.strip():
        return False
    for seg in _split_shell_segments(script):
        if _has_unquoted_gate_redir(seg):
            return True
        try:
            tokens = _strip_env_prefix(shlex.split(seg, posix=True))
        except ValueError:
            continue
        if not tokens:
            continue
        cmd = _basename_lower(tokens[0])
        if cmd in NON_EXEC_BUILTINS:
            continue
        args = tokens[1:]
        if cmd == "tee":
            if any(_is_gate_json_target(a) for a in args if not a.startswith("-")):
                return True
        elif cmd in ("cp", "mv"):
            positional = [a for a in args if not a.startswith("-")]
            if len(positional) >= 2 and _is_gate_json_target(positional[-1]):
                return True
        elif cmd in PYTHON_RUNNERS:
            if "-c" in args:
                c_idx = args.index("-c")
                if c_idx + 1 < len(args):
                    code = args[c_idx + 1]
                    if "gate.json" in code and PYTHON_WRITE_RE.search(code):
                        return True
            elif "gate.json" in script and PYTHON_WRITE_RE.search(script) and ("<<" in seg or "<<-" in seg):
                return True
    return False


def _script_executes_submit_py(script: str) -> bool:
    """Return True only when a shell segment actually invokes submit.py, not merely echo/printf."""
    if not isinstance(script, str) or not script.strip():
        return False
    for seg in _split_shell_segments(script):
        try:
            tokens = _strip_env_prefix(shlex.split(seg, posix=True))
        except ValueError:
            continue
        if not tokens:
            continue
        cmd = _basename_lower(tokens[0])
        if cmd in NON_EXEC_BUILTINS:
            continue
        if _is_submit_py_target(tokens[0]):
            return True
        if cmd in SCRIPT_RUNNERS:
            args = tokens[1:]
            if cmd in PYTHON_RUNNERS and "-c" in args:
                continue
            if cmd == "uv":
                if any(_is_submit_py_target(a) for a in args):
                    return True
            else:
                for a in args:
                    if a.startswith("-"):
                        continue
                    if _is_submit_py_target(a):
                        return True
                    break
    return False


def inspect_submission_diagnostics(rec: dict[str, Any]) -> dict[str, bool]:
    """Diagnostic-only filename substring scan. Never sufficient for admission."""
    mentions_gate = False
    mentions_submit = False
    msgs = rec.get("messages") if isinstance(rec, dict) else None
    if isinstance(msgs, list):
        for m in msgs:
            if not isinstance(m, dict) or m.get("role") != "assistant":
                continue
            tcs = m.get("tool_calls")
            if not isinstance(tcs, list):
                continue
            for tc in tcs:
                if not isinstance(tc, dict):
                    continue
                fn = tc.get("function")
                if not isinstance(fn, dict) or fn.get("name") != "shell":
                    continue
                raw_args = fn.get("arguments")
                try:
                    obj = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                except Exception:
                    continue
                if isinstance(obj, dict) and isinstance(obj.get("script"), str):
                    if "gate.json" in obj["script"]:
                        mentions_gate = True
                    if "submit.py" in obj["script"]:
                        mentions_submit = True
    return {"mentions_gate_json": mentions_gate, "mentions_submit_py": mentions_submit}


def check_command_truncation(cmd: str) -> str | None:
    """Detect empty commands, trailing ellipsis (e.g. 512-char CLI display cap), or unclosed heredocs."""
    s = (cmd or "").rstrip()
    if not s:
        return "empty_command"
    if s.endswith("…"):
        return "trailing_ellipsis"
    lines = cmd.splitlines()
    if lines:
        for m in HEREDOC_OPEN_RE.finditer(lines[0]):
            tag = m.group(1)
            if not any(ln.strip() == tag for ln in lines[1:]):
                return f"unclosed_heredoc:{tag}"
    return None


def _parse_tool_output(tool_content_str: str) -> tuple[dict[str, Any] | None, str | None]:
    try:
        obj = json.loads(tool_content_str)
    except (json.JSONDecodeError, TypeError):
        return None, "non_json_tool_output"
    if not isinstance(obj, dict) or "output" not in obj:
        return None, "missing_output_field"
    return obj, None


def check_output_clipping(tool_content_str: str, *, clip_threshold: int = 15950) -> str | None:
    obj, parse_err = _parse_tool_output(tool_content_str)
    if parse_err is not None or obj is None:
        return parse_err
    if obj.get("truncated") is True:
        return "output_marked_truncated"
    out = str(obj.get("output") or "")
    if len(out) >= clip_threshold or "was truncated due to being too long" in out.lower():
        return "output_char_cap_clipped"
    return None


def static_safety_check(script: str) -> list[str]:
    """Fail-closed static check executed BEFORE any replay plan or isolated container run."""
    hits: list[str] = []
    for name, pat in UNSAFE_SCRIPT_PATTERNS:
        if pat.search(script or ""):
            hits.append(name)
    return hits


def is_complete_token_accounting(ta: Any) -> bool:
    """Return True only when token_accounting is a measured dict with all 5 nonnegative integer counters."""
    if not isinstance(ta, dict):
        return False
    status = ta.get("status", "measured")
    if status != "measured":
        return False
    for tk in TOKEN_ACCOUNTING_INT_KEYS:
        if tk not in ta or not _is_exact_int(ta[tk]) or ta[tk] < 0:
            return False
    return True


def summarize_token_accounting(rows: list[Any]) -> dict[str, Any]:
    """Aggregate costs strictly across complete measured records; exclude unknown/incomplete rows."""
    measured_count = 0
    excluded_count = 0
    excluded_reasons: collections.Counter[str] = collections.Counter()
    totals = {tk: 0 for tk in TOKEN_ACCOUNTING_INT_KEYS}

    for r in rows:
        if not isinstance(r, dict):
            excluded_count += 1
            excluded_reasons["record_not_dict"] += 1
            continue
        ta = r.get("token_accounting")
        if is_complete_token_accounting(ta):
            measured_count += 1
            for tk in TOKEN_ACCOUNTING_INT_KEYS:
                totals[tk] += ta[tk]
        else:
            excluded_count += 1
            if not isinstance(ta, dict):
                excluded_reasons["missing_or_invalid_token_accounting"] += 1
            else:
                status = ta.get("status", "measured")
                if status in ("incomplete", "unavailable"):
                    excluded_reasons[status] += 1
                elif status not in TOKEN_ACCOUNTING_STATUSES:
                    excluded_reasons["invalid_status"] += 1
                else:
                    excluded_reasons["missing_or_invalid_counters"] += 1

    means = {
        tk: (round(totals[tk] / measured_count, 2) if measured_count else None)
        for tk in TOKEN_ACCOUNTING_INT_KEYS
    }
    return {
        "total_records": len(rows),
        "measured_records": measured_count,
        "excluded_incomplete_records": excluded_count,
        "complete_cost_coverage": excluded_count == 0,
        "excluded_reasons": dict(excluded_reasons),
        "totals": totals if measured_count else None,
        "means": means if measured_count else None,
    }


def _validate_token_accounting(rec: dict[str, Any], *, allow_incomplete_token_accounting: bool) -> list[str]:
    errs: list[str] = []
    if "token_accounting" not in rec:
        return ["missing_field:token_accounting"]
    ta = rec.get("token_accounting")
    if not isinstance(ta, dict):
        return ["bad_token_accounting_type"]

    status = ta.get("status", "measured")
    if not isinstance(status, str) or status not in TOKEN_ACCOUNTING_STATUSES:
        errs.append(f"bad_token_accounting_status:{status}")
        return errs

    if status == "measured":
        for tk in TOKEN_ACCOUNTING_INT_KEYS:
            if tk not in ta:
                errs.append(f"missing_token_accounting_counter:{tk}")
            elif not _is_exact_int(ta[tk]) or ta[tk] < 0:
                errs.append(f"bad_token_accounting_value:{tk}")
    else:
        reason = ta.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            errs.append("missing_token_accounting_incomplete_reason")
        for tk in TOKEN_ACCOUNTING_INT_KEYS:
            if tk in ta and ta[tk] is not None and (not _is_exact_int(ta[tk]) or ta[tk] < 0):
                errs.append(f"bad_token_accounting_value:{tk}")
        if not allow_incomplete_token_accounting:
            errs.append("incomplete_token_accounting_not_allowed")
    return errs


def _validate_submission_receipts(
    rec: dict[str, Any],
    ver: dict[str, Any],
    shell_calls: dict[str, dict[str, str]],
    tool_exit_codes: dict[str, int | None],
    duplicate_tool_call_ids: set[str],
) -> list[str]:
    errs: list[str] = []

    gate = ver.get("gate")
    if "gate" not in ver:
        errs.append("missing_verification_gate")
    elif not isinstance(gate, dict):
        errs.append("bad_verification_gate_type")
    else:
        if not isinstance(gate.get("target"), str) or gate.get("target") != rec.get("target"):
            errs.append("gate_target_mismatch")
        ev = gate.get("evidence")
        if not isinstance(ev, list) or not ev or not all(_is_exact_int(x) and x > 0 for x in ev):
            errs.append("bad_gate_evidence")
        gsha = gate.get("sha256")
        if not isinstance(gsha, str) or not SHA256_HEX_RE.match(gsha):
            errs.append("bad_gate_sha256")
        gtid = gate.get("tool_call_id")
        if not isinstance(gtid, str) or gtid not in shell_calls:
            errs.append("missing_or_unknown_gate_tool_call_id")
        else:
            if gtid in duplicate_tool_call_ids:
                errs.append("non_unique_gate_tool_call_id")
            call_info = shell_calls[gtid]
            gs_sha = gate.get("script_sha256")
            if not isinstance(gs_sha, str) or not SHA256_HEX_RE.match(gs_sha) or gs_sha != call_info["script_sha256"]:
                errs.append("gate_receipt_script_sha256_mismatch")
            if tool_exit_codes.get(gtid) != 0:
                errs.append("gate_tool_exit_nonzero")
            if not _script_writes_gate_json(call_info["script"]):
                errs.append("gate_action_not_a_write")

    sub = ver.get("submission")
    if "submission" not in ver:
        errs.append("missing_verification_submission")
    elif not isinstance(sub, dict):
        errs.append("bad_verification_submission_type")
    else:
        ssha = sub.get("sha256")
        if not isinstance(ssha, str) or not SHA256_HEX_RE.match(ssha):
            errs.append("bad_submission_sha256")
        files = sub.get("files")
        if not isinstance(files, list) or not files or not all(_is_safe_relative_path(f) for f in files):
            errs.append("bad_submission_files")
        if not _is_exact_int(sub.get("exit_code")) or sub.get("exit_code") != 0:
            errs.append("bad_submission_exit_code")
        stid = sub.get("tool_call_id")
        if not isinstance(stid, str) or stid not in shell_calls:
            errs.append("missing_or_unknown_submission_tool_call_id")
        else:
            if stid in duplicate_tool_call_ids:
                errs.append("non_unique_submission_tool_call_id")
            call_info = shell_calls[stid]
            ss_sha = sub.get("script_sha256")
            if not isinstance(ss_sha, str) or not SHA256_HEX_RE.match(ss_sha) or ss_sha != call_info["script_sha256"]:
                errs.append("submission_receipt_script_sha256_mismatch")
            if tool_exit_codes.get(stid) != 0:
                errs.append("submission_tool_exit_nonzero")
            if not _script_executes_submit_py(call_info["script"]):
                errs.append("submission_action_not_executable")

    return errs


def validate_record(
    rec: Any,
    *,
    require_native_submission: bool = True,
    allow_incomplete_token_accounting: bool = False,
    clip_threshold: int = 15950,
) -> list[str]:
    """Validate one model-agnostic canonical trajectory record. Returns list of error codes."""
    errs: list[str] = []
    if not isinstance(rec, dict):
        return ["record_not_dict"]

    # 1. Model-agnostic schema boundary
    if rec.get("schema") != SCHEMA_VERSION:
        errs.append(f"bad_schema:{rec.get('schema')}")
    bad_keys = sorted(set(rec.keys()) & MODEL_SPECIFIC_FORBIDDEN_KEYS)
    if bad_keys:
        errs.append(f"model_specific_keys_in_canonical:{','.join(bad_keys)}")

    # 2. Required metadata
    for k in ("pair", "target", "provenance", "tools", "messages", "verification"):
        if k not in rec:
            errs.append(f"missing_field:{k}")
    prov = rec.get("provenance")
    if isinstance(prov, dict):
        for pk in ("harness", "teacher_model", "source_run"):
            if not str(prov.get(pk) or "").strip():
                errs.append(f"missing_provenance:{pk}")
    elif "provenance" in rec:
        errs.append("bad_provenance_type")

    if "reasoning_traces" in rec and not isinstance(rec.get("reasoning_traces"), list):
        errs.append("bad_reasoning_traces_type")

    errs.extend(_validate_token_accounting(rec, allow_incomplete_token_accounting=allow_incomplete_token_accounting))

    ver = rec.get("verification")
    ver_dict: dict[str, Any] | None = None
    if isinstance(ver, dict):
        ver_dict = ver
        raw_checks = ver.get("checks")
        if raw_checks is not None and not isinstance(raw_checks, dict):
            errs.append("bad_verification_checks_type")
            checks: dict[str, Any] = {}
        else:
            checks = raw_checks or {}
        if require_native_submission:
            for ck in ("regression", "behavior", "canary", "evidence", "full"):
                if checks.get(ck) is not True:
                    errs.append(f"verification_not_true:{ck}")
            if ver.get("interface_ok") is not True:
                errs.append("interface_not_ok")
    elif "verification" in rec:
        errs.append("bad_verification_type")

    # 3. Declared tools
    raw_tools = rec.get("tools")
    declared_tools: set[str] = set()
    if isinstance(raw_tools, list):
        for t_idx, t in enumerate(raw_tools):
            if not isinstance(t, dict):
                errs.append(f"bad_tool_def_type@{t_idx}")
                continue
            fn = t.get("function")
            if not isinstance(fn, dict):
                errs.append(f"bad_tool_def_function_type@{t_idx}")
                continue
            if fn.get("name"):
                declared_tools.add(str(fn["name"]))
    elif "tools" in rec:
        errs.append("bad_tools_type")
    if not declared_tools:
        errs.append("no_declared_tools")

    # 4. Messages structure, tool pairing, input truncation, output clipping, model-specific markers
    msgs = rec.get("messages")
    if not isinstance(msgs, list):
        errs.append("bad_messages_type")
        return errs
    if len(msgs) < 4:
        errs.append("too_few_messages")
        return errs

    if not isinstance(msgs[0], dict) or msgs[0].get("role") != "system" or not str(msgs[0].get("content") or "").strip():
        errs.append("bad_system_message")
    if not isinstance(msgs[1], dict) or msgs[1].get("role") != "user" or not str(msgs[1].get("content") or "").strip():
        errs.append("bad_user_message")

    pending_ids: set[str] = set()
    seen_tool_call_ids: set[str] = set()
    duplicate_tool_call_ids: set[str] = set()
    shell_calls: dict[str, dict[str, str]] = {}
    tool_exit_codes: dict[str, int | None] = {}
    for idx, m in enumerate(msgs):
        if not isinstance(m, dict):
            errs.append(f"bad_message_type@{idx}")
            continue
        role = m.get("role")
        content = m.get("content")
        if isinstance(content, str):
            for mk in MODEL_SPECIFIC_MARKERS:
                if mk in content:
                    errs.append(f"model_specific_marker@{idx}:{mk}")
        if role == "assistant":
            raw_tcs = m.get("tool_calls")
            if raw_tcs is not None and not isinstance(raw_tcs, list):
                errs.append(f"bad_tool_calls@{idx}")
                continue
            for tc_idx, tc in enumerate(raw_tcs or []):
                if not isinstance(tc, dict):
                    errs.append(f"bad_tool_call_type@{idx}:{tc_idx}")
                    continue
                fn = tc.get("function")
                if not isinstance(fn, dict):
                    errs.append(f"bad_tool_function_type@{idx}:{tc_idx}")
                    continue
                tid = str(tc.get("id") or "")
                tname = str(fn.get("name") or "")
                if not tid:
                    errs.append(f"missing_tool_call_id@{idx}")
                elif tid in seen_tool_call_ids:
                    errs.append(f"duplicate_tool_call_id@{idx}:{tid}")
                    duplicate_tool_call_ids.add(tid)
                else:
                    seen_tool_call_ids.add(tid)
                    pending_ids.add(tid)
                if declared_tools and tname not in declared_tools:
                    errs.append(f"undeclared_tool@{idx}:{tname}")
                args_raw = fn.get("arguments")
                try:
                    args_obj = json.loads(args_raw) if isinstance(args_raw, str) else args_raw
                    if not isinstance(args_obj, dict):
                        errs.append(f"bad_tool_args_type@{idx}")
                        continue
                except Exception:
                    errs.append(f"malformed_tool_args_json@{idx}")
                    continue
                if tname == "shell":
                    script = args_obj.get("script")
                    if not isinstance(script, str):
                        errs.append(f"missing_shell_script@{idx}")
                        continue
                    trunc = check_command_truncation(script)
                    if trunc:
                        errs.append(f"input_truncated@{idx}:{trunc}")
                    if tid and tid not in duplicate_tool_call_ids and tid not in shell_calls:
                        shell_calls[tid] = {
                            "script": script,
                            "script_sha256": sha256_bytes(script.encode("utf-8")),
                        }
        elif role == "tool":
            tid = str(m.get("tool_call_id") or "")
            if tid not in pending_ids:
                errs.append(f"orphan_tool_call_id@{idx}:{tid}")
            else:
                pending_ids.discard(tid)
            content_str = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
            clip_err = check_output_clipping(content_str, clip_threshold=clip_threshold)
            if clip_err:
                errs.append(f"output_clipped@{idx}:{clip_err}")
            obj, _ = _parse_tool_output(content_str)
            if isinstance(obj, dict) and tid and tid not in duplicate_tool_call_ids:
                rc = obj.get("exit_code")
                tool_exit_codes[tid] = rc if _is_exact_int(rc) else None

    if pending_ids:
        errs.append(f"unanswered_tool_calls:{len(pending_ids)}")
    if not isinstance(msgs[-1], dict) or msgs[-1].get("role") != "assistant":
        errs.append("does_not_end_with_assistant")

    if require_native_submission:
        if "shell" not in declared_tools:
            errs.append("missing_supported_execution_tool:shell")
        if ver_dict is not None:
            errs.extend(
                _validate_submission_receipts(rec, ver_dict, shell_calls, tool_exit_codes, duplicate_tool_call_ids)
            )

    # 5. Privacy & secret boundary across the entire record
    blob = json.dumps(rec, ensure_ascii=False)
    if LOCAL_HOME_PATH_RE.search(blob):
        errs.append("privacy_local_home_path_leak")
    if SECRET_RE.search(blob):
        errs.append("privacy_secret_pattern_hit")

    return errs


def audit_splits(train_rows: list[Any], valid_rows: list[Any]) -> dict[str, Any]:
    """Audit pair-level split isolation plus teacher/source skew, pair completeness, and cost coverage."""
    train_pairs = {str(r.get("pair") or "") for r in train_rows if isinstance(r, dict)}
    valid_pairs = {str(r.get("pair") or "") for r in valid_rows if isinstance(r, dict)}
    overlap = sorted(p for p in (train_pairs & valid_pairs) if p)

    def _stats(rows: list[Any]) -> dict[str, Any]:
        by_pair: dict[str, set[str]] = collections.defaultdict(set)
        teachers = collections.Counter()
        sources = collections.Counter()
        for r in rows:
            if not isinstance(r, dict):
                teachers["invalid_record"] += 1
                sources["invalid_record"] += 1
                continue
            by_pair[str(r.get("pair") or "")].add(str(r.get("target") or ""))
            prov = r.get("provenance") if isinstance(r.get("provenance"), dict) else {}
            teachers[str(prov.get("teacher_model") or "unknown")] += 1
            sources[str(prov.get("source_run") or "unknown")] += 1
        top_share = round(teachers.most_common(1)[0][1] / len(rows), 4) if rows else 0.0
        return {
            "count": len(rows),
            "distinct_pairs": len(by_pair),
            "complete_2of2_pairs": sum(1 for v in by_pair.values() if len(v) >= 2),
            "single_view_pairs": sum(1 for v in by_pair.values() if len(v) < 2),
            "by_teacher": dict(teachers),
            "by_source_run": dict(sources),
            "top_teacher_share": top_share,
            "single_teacher_dominated": top_share >= 0.8 and len(rows) >= 5,
            "token_accounting": summarize_token_accounting(rows),
        }

    return {
        "passed": len(overlap) == 0,
        "pair_overlap": overlap,
        "pair_overlap_count": len(overlap),
        "train": _stats(train_rows),
        "valid": _stats(valid_rows),
    }


def export_canonical(
    raw_rows: list[Any],
    *,
    system_prompt: str | None = None,
    require_native_submission: bool = True,
    allow_incomplete_token_accounting: bool = False,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Deterministically normalize raw tool-call records into canonical v1 schema, rejecting invalid rows."""
    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for i, r in enumerate(raw_rows):
        if not isinstance(r, dict):
            rejected.append({"index": i, "pair": None, "target": None, "errors": ["record_not_dict"]})
            continue

        raw_msgs = r.get("messages")
        norm_msgs: Any
        if isinstance(raw_msgs, list):
            msgs_out: list[Any] = []
            for m in raw_msgs:
                if not isinstance(m, dict):
                    msgs_out.append(m)
                    continue
                role = m.get("role")
                if role == "system" and system_prompt is not None:
                    continue
                mm = dict(m)
                raw_tcs = mm.get("tool_calls")
                if role == "assistant" and isinstance(raw_tcs, list):
                    norm_tcs: list[Any] = []
                    for tc in raw_tcs:
                        if not isinstance(tc, dict):
                            norm_tcs.append(tc)
                            continue
                        raw_fn = tc.get("function")
                        if not isinstance(raw_fn, dict):
                            norm_tcs.append(dict(tc))
                            continue
                        fn = dict(raw_fn)
                        if not isinstance(fn.get("arguments"), str):
                            fn["arguments"] = json.dumps(fn.get("arguments") or {}, ensure_ascii=False)
                        norm_tcs.append({"id": str(tc.get("id") or ""), "type": "function", "function": fn})
                    mm["tool_calls"] = norm_tcs
                msgs_out.append(mm)
            if system_prompt is not None:
                msgs_out.insert(0, {"role": "system", "content": system_prompt})
            norm_msgs = msgs_out
        else:
            norm_msgs = raw_msgs

        rec: dict[str, Any] = {
            "schema": SCHEMA_VERSION,
            "pair": r.get("pair"),
            "target": r.get("target"),
            "provenance": r["provenance"] if "provenance" in r else {
                "harness": r.get("harness", ""),
                "teacher_model": r.get("teacher_model", ""),
                "source_run": r.get("source_run", ""),
            },
            "verification": r["verification"] if "verification" in r else {
                "checks": r.get("checks") or {},
                "interface_ok": bool(r.get("interface_ok", False)),
            },
            "tools": r["tools"] if "tools" in r else DEFAULT_SHELL_TOOLS,
            "messages": norm_msgs,
            "reasoning_traces": r["reasoning_traces"] if "reasoning_traces" in r else [],
        }
        if "token_accounting" in r:
            rec["token_accounting"] = r["token_accounting"]

        errs = validate_record(
            rec,
            require_native_submission=require_native_submission,
            allow_incomplete_token_accounting=allow_incomplete_token_accounting,
        )
        if errs:
            rejected.append({"index": i, "pair": r.get("pair"), "target": r.get("target"), "errors": errs})
        else:
            accepted.append(rec)

    accepted.sort(
        key=lambda x: (
            str(x.get("pair")),
            str(x.get("target")),
            str((x.get("provenance") or {}).get("teacher_model") if isinstance(x.get("provenance"), dict) else ""),
        )
    )
    return accepted, rejected


def _extract_shell_scripts(rec: Any) -> tuple[list[tuple[str, str]], list[str]]:
    scripts: list[tuple[str, str]] = []
    errs: list[str] = []
    if not isinstance(rec, dict):
        return scripts, ["record_not_dict"]
    msgs = rec.get("messages")
    if not isinstance(msgs, list):
        return scripts, ["bad_messages_type"]
    for idx, m in enumerate(msgs):
        if not isinstance(m, dict):
            errs.append(f"bad_message_type@{idx}")
            continue
        raw_tcs = m.get("tool_calls")
        if raw_tcs is None:
            continue
        if not isinstance(raw_tcs, list):
            errs.append(f"bad_tool_calls@{idx}")
            continue
        for tc_idx, tc in enumerate(raw_tcs):
            if not isinstance(tc, dict):
                errs.append(f"bad_tool_call_type@{idx}:{tc_idx}")
                continue
            fn = tc.get("function")
            if not isinstance(fn, dict):
                errs.append(f"bad_tool_function_type@{idx}:{tc_idx}")
                continue
            if fn.get("name") == "shell":
                raw_args = fn.get("arguments")
                try:
                    obj = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                    if not isinstance(obj, dict) or not isinstance(obj.get("script"), str):
                        raise ValueError("missing script")
                    sc = obj["script"]
                except Exception:
                    errs.append(f"malformed_shell_args@{idx}")
                    continue
                trunc = check_command_truncation(sc)
                if trunc:
                    errs.append(f"input_truncated@{idx}:{trunc}")
                scripts.append((str(tc.get("id") or f"step_{idx}"), sc))
    return scripts, errs


def build_docker_replay_cmd(docker_image: str, mount_dir: Path, script: str) -> list[str]:
    """Construct the hardened container command used for isolated trajectory replay."""
    return [
        "docker",
        "run",
        "--rm",
        "--network=none",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--read-only",
        "--pids-limit=64",
        "--memory=256m",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,size=16m",
        "--user",
        "65534:65534",
        "-v",
        f"{mount_dir.resolve()}:/work",
        "-w",
        "/work",
        "-e",
        "HOME=/tmp",
        "-e",
        "PYTHONDONTWRITEBYTECODE=1",
        docker_image,
        "/bin/sh",
        "-lc",
        script,
    ]


def _make_world_writable_copy(src: Path, dst: Path) -> None:
    shutil.copytree(src, dst)
    for root, dirs, files in os.walk(dst):
        os.chmod(root, 0o777)
        for d in dirs:
            os.chmod(Path(root) / d, 0o777)
        for f in files:
            p = Path(root) / f
            mode = 0o777 if (p.stat().st_mode & 0o111) else 0o666
            os.chmod(p, mode)


def replay_check(
    rec: Any,
    workdir: Path | None = None,
    *,
    mode: str = "plan",
    docker_image: str | None = None,
    timeout_s: int = 30,
    clip_threshold: int = 15950,
) -> dict[str, Any]:
    """Plan or run isolated Docker replay. Host execution of untrusted trajectories is forbidden."""
    if mode not in ("plan", "docker"):
        return {
            "passed": False,
            "mode": mode,
            "reason": "unsupported_replay_mode_host_exec_forbidden",
            "host_execution_blocked": True,
        }

    scripts, parse_errs = _extract_shell_scripts(rec)
    if parse_errs:
        return {"passed": False, "mode": mode, "reason": "invalid_shell_actions", "errors": parse_errs}

    safety_hits: list[dict[str, Any]] = []
    for tid, sc in scripts:
        hits = static_safety_check(sc)
        if hits:
            safety_hits.append({"id": tid, "hits": hits})
    if safety_hits:
        return {
            "passed": False,
            "mode": mode,
            "reason": "static_safety_blocked",
            "safety_hits": safety_hits,
            "host_execution_blocked": True,
        }

    commands_sha = sha256_bytes(json.dumps(scripts, ensure_ascii=False).encode("utf-8"))
    if mode == "plan":
        return {
            "passed": True,
            "mode": "plan",
            "step_count": len(scripts),
            "commands_sha256": commands_sha,
            "static_safety_passed": True,
            "host_execution_blocked": True,
        }

    if not docker_image or not str(docker_image).strip():
        return {"passed": False, "mode": "docker", "reason": "missing_docker_image"}

    step_results = []
    clipped = 0
    with TemporaryDirectory(prefix="sb-docker-replay-") as td:
        tmp_work = Path(td) / "work"
        if workdir is not None:
            _make_world_writable_copy(workdir, tmp_work)
        else:
            tmp_work.mkdir(mode=0o777)
            os.chmod(tmp_work, 0o777)
        for tid, sc in scripts:
            cmd = build_docker_replay_cmd(docker_image, tmp_work, sc)
            try:
                cp = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
                rc = cp.returncode
                out = (cp.stdout or "") + (("\n" + cp.stderr) if cp.stderr else "")
            except subprocess.TimeoutExpired:
                rc, out = 124, f"TIMEOUT_{timeout_s}S"
            is_clip = len(out) >= clip_threshold
            if is_clip:
                clipped += 1
            step_results.append({"id": tid, "exit_code": rc, "output_len": len(out), "clipped": is_clip})

    all_zero = all(s["exit_code"] == 0 for s in step_results)
    return {
        "passed": all_zero and clipped == 0,
        "mode": "docker",
        "docker_image": docker_image,
        "commands_sha256": commands_sha,
        "clipped_calls": clipped,
        "host_execution_blocked": True,
        "steps": step_results,
    }


def _read_records(path: Path) -> list[Any]:
    text = path.read_text(encoding="utf-8").strip()
    if path.suffix == ".json":
        obj = json.loads(text)
        return obj if isinstance(obj, list) else [obj]
    return [json.loads(l) for l in text.splitlines() if l.strip()]


def _read_single_record(path: Path) -> Any:
    rows = _read_records(path)
    if len(rows) != 1:
        raise ValueError(f"expected exactly 1 record in {path}, got {len(rows)}")
    return rows[0]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_val = sub.add_parser("validate")
    p_val.add_argument("path", type=Path)
    p_val.add_argument("--allow-no-submit", action="store_true")
    p_val.add_argument("--allow-incomplete-token-accounting", action="store_true")

    p_sp = sub.add_parser("audit-split")
    p_sp.add_argument("--train", type=Path, required=True)
    p_sp.add_argument("--valid", type=Path, required=True)

    p_ex = sub.add_parser("export")
    p_ex.add_argument("--input", type=Path, required=True)
    p_ex.add_argument("--output", type=Path, required=True)
    p_ex.add_argument("--manifest", type=Path, required=True)
    p_ex.add_argument("--rejected", type=Path, default=None)
    p_ex.add_argument("--allow-no-submit", action="store_true")
    p_ex.add_argument("--allow-incomplete-token-accounting", action="store_true")

    p_rp = sub.add_parser("replay-check")
    p_rp.add_argument("--trajectory", type=Path, required=True)
    p_rp.add_argument("--workdir", type=Path, default=None)
    p_rp.add_argument("--mode", default="plan", help="Allowed: plan (default) or docker. Host execution is forbidden.")
    p_rp.add_argument("--docker-image", default=None)
    p_rp.add_argument("--timeout", type=int, default=30)

    args = ap.parse_args(argv)
    if args.cmd == "validate":
        rows = _read_records(args.path)
        bad = []
        for i, r in enumerate(rows):
            errs = validate_record(
                r,
                require_native_submission=not args.allow_no_submit,
                allow_incomplete_token_accounting=args.allow_incomplete_token_accounting,
            )
            if errs:
                bad.append({
                    "index": i,
                    "pair": r.get("pair") if isinstance(r, dict) else None,
                    "target": r.get("target") if isinstance(r, dict) else None,
                    "errors": errs,
                })
        print(json.dumps({"total": len(rows), "passed": len(rows) - len(bad), "failed": len(bad), "errors": bad}, indent=2))
        return 0 if not bad else 1

    if args.cmd == "audit-split":
        res = audit_splits(_read_records(args.train), _read_records(args.valid))
        print(json.dumps(res, indent=2))
        return 0 if res["passed"] else 1

    if args.cmd == "export":
        accepted, rejected = export_canonical(
            _read_records(args.input),
            require_native_submission=not args.allow_no_submit,
            allow_incomplete_token_accounting=args.allow_incomplete_token_accounting,
        )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in accepted), encoding="utf-8")
        if args.rejected:
            args.rejected.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rejected), encoding="utf-8")
        manifest = {
            "schema_version": SCHEMA_VERSION,
            "accepted": len(accepted),
            "rejected": len(rejected),
            "output_sha256": sha256_file(args.output),
            "token_accounting": summarize_token_accounting(accepted),
        }
        args.manifest.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(manifest, indent=2))
        return 0

    if args.cmd == "replay-check":
        rec = _read_single_record(args.trajectory)
        res = replay_check(
            rec,
            args.workdir,
            mode=args.mode,
            docker_image=args.docker_image,
            timeout_s=args.timeout,
        )
        print(json.dumps(res, indent=2))
        return 0 if res["passed"] else 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())

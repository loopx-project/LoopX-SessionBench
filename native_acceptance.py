#!/usr/bin/env python3
"""Native evaluation preflight, paired 4-way acceptance matrix, original-action replay, and failure taxonomy.

Zero third-party dependencies (Python 3.10+ standard library only).
Does not relax solver isolation or modify existing LoopX-SessionBench scoring entrypoints.
"""

from __future__ import annotations

import argparse
from collections import deque
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from typing import Any, Callable

import native
from bench import unique
from execution.verify import check_gate, read_submission

VERIFIER_MIN_TMPFS_MIB = 2048
VERIFIER_DEFAULT_TMPFS_MIB = 3072
SOLVER_DEFAULT_TMPFS_MIB = 64
MIN_NODE_VERSION = (24, 21, 0)

OUTCOME_CATEGORIES = (
    "passed",
    "model_failure",
    "infrastructure_failure",
    "missing_verifier_receipt",
    "retrieval_timeout",
    "contradictory_receipt",
    "unsupported_arm",
)

SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
XML_TOOL_CALL_OPEN_RE = re.compile(r"<tool_call\b[^>]*>", re.I)
XML_TOOL_CALL_CLOSE_RE = re.compile(r"</tool_call\s*>", re.I)
XML_TOOL_RESPONSE_RE = re.compile(r"</?tool_response\b[^>]*>", re.I)
RECEIPT_KEY_RE = re.compile(r'"(?:exit_code|code)"\s*:.*?"output"\s*:|"output"\s*:.*?"(?:exit_code|code)"\s*:', re.S)

STRUCTURED_INFRA_FAILURE_CODES = frozenset(
    {
        "mount_path_mismatch",
        "mount_path_not_visible",
        "mount_path_not_canonical_host",
        "mount_path_not_canonical_container",
        "mount_path_resolved_mismatch",
        "tmpfs_too_small",
        "tmpfs_config_below_minimum",
        "tmp_noexec_blocked",
        "missing_node",
        "node_version_too_old",
        "missing_git",
        "docker_infra_error",
        "replay_workspace_not_writable",
        "host_execution_forbidden_by_default",
        "enospc",
        "oom_killed",
    }
)

LOG_HINT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("oom", re.compile(r"\b(?:oom|oom-?killed|out of memory)\b", re.I)),
    ("enospc", re.compile(r"\b(?:enospc|no space left on device)\b", re.I)),
    ("read_only_fs", re.compile(r"\b(?:read-only file system|erofs)\b", re.I)),
    ("mount_missing", re.compile(r"\bmount_path_not_visible\b", re.I)),
)

VERIFIER_RECEIPT_ENV = "SB_VERIFIER_RECEIPT_NONCE"

NODE_VERSION_RE = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")
PUBLIC_EVIDENCE_IDS = [10, 20, 30, 40, 50]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def canonicalize_mount_path(path: str | Path) -> Path:
    """Resolve symlinks (e.g. macOS /var -> /private/var) so host and container paths match exactly."""
    return Path(path).resolve()


def check_mount_path_consistency(host_path: str | Path, container_path: str | Path) -> list[str]:
    """Fail closed when host and container mount paths diverge or remain uncanonicalized symlinks."""
    errors: list[str] = []
    hp = Path(host_path)
    cp = Path(container_path)
    h_resolved = hp.resolve()
    c_resolved = cp.resolve()
    if str(hp) != str(h_resolved):
        errors.append("mount_path_not_canonical_host")
    if str(cp) != str(c_resolved):
        errors.append("mount_path_not_canonical_container")
    if str(hp) != str(cp):
        errors.append("mount_path_mismatch")
    if str(h_resolved) != str(c_resolved):
        errors.append("mount_path_resolved_mismatch")
    return errors


def parse_node_version(raw: str) -> tuple[int, int, int] | None:
    m = NODE_VERSION_RE.search(raw or "")
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)))


def _default_uid_gid() -> str:
    return f"{os.getuid()}:{os.getgid()}"


def build_verifier_docker_cmd(
    image: str,
    mount_dir: str | Path,
    argv: list[str],
    *,
    tmpfs_mib: int = VERIFIER_DEFAULT_TMPFS_MIB,
    min_tmpfs_mib: int = VERIFIER_MIN_TMPFS_MIB,
    memory: str = "3g",
    cpus: int | str = 2,
    pids_limit: int = 256,
    user: str | None = None,
    env: dict[str, str] | None = None,
    read_only_mount: bool = False,
    allow_low_tmpfs: bool = False,
) -> list[str]:
    """Build an offline verifier Docker command with canonical bind mount and exec-enabled /tmp."""
    if not image or not str(image).strip():
        raise ValueError("missing verifier docker image")
    if not argv:
        raise ValueError("missing verifier command argv")
    if type(tmpfs_mib) is not int or tmpfs_mib <= 0:
        raise ValueError("tmpfs_mib must be a positive integer")
    if not allow_low_tmpfs and tmpfs_mib < min_tmpfs_mib:
        raise ValueError(f"verifier tmpfs_mib={tmpfs_mib} is below required minimum {min_tmpfs_mib}")

    resolved = canonicalize_mount_path(mount_dir)
    mode = "ro" if read_only_mount else "rw"
    cmd = [
        "docker",
        "run",
        "--rm",
        "--network=none",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--read-only",
        "--tmpfs",
        f"/tmp:rw,exec,nosuid,nodev,size={tmpfs_mib}m",
        f"--pids-limit={pids_limit}",
        f"--memory={memory}",
        f"--cpus={cpus}",
        "--user",
        user or _default_uid_gid(),
        "-v",
        f"{resolved}:{resolved}:{mode}",
        "-w",
        str(resolved),
        "-e",
        "HOME=/tmp",
        "-e",
        "PYTHONDONTWRITEBYTECODE=1",
        "-e",
        "LOOPX_USAGE_PING=0",
    ]
    for k, v in sorted((env or {}).items()):
        cmd.extend(["-e", f"{k}={v}"])
    cmd.extend(["--entrypoint", argv[0], image, *argv[1:]])
    return cmd


def build_solver_docker_cmd(
    image: str,
    mount_dir: str | Path,
    argv: list[str],
    *,
    tmpfs_mib: int = SOLVER_DEFAULT_TMPFS_MIB,
    memory: str = "512m",
    cpus: int | str = 1,
    pids_limit: int = 64,
    user: str | None = None,
    env: dict[str, str] | None = None,
    read_only_mount: bool = False,
) -> list[str]:
    """Build a strictly isolated offline solver Docker command (noexec /tmp, never relaxed)."""
    if not image or not str(image).strip():
        raise ValueError("missing solver docker image")
    if not argv:
        raise ValueError("missing solver command argv")
    if type(tmpfs_mib) is not int or tmpfs_mib <= 0:
        raise ValueError("tmpfs_mib must be a positive integer")

    resolved = canonicalize_mount_path(mount_dir)
    mode = "ro" if read_only_mount else "rw"
    cmd = [
        "docker",
        "run",
        "--rm",
        "--network=none",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--read-only",
        "--tmpfs",
        f"/tmp:rw,noexec,nosuid,nodev,size={tmpfs_mib}m",
        f"--pids-limit={pids_limit}",
        f"--memory={memory}",
        f"--cpus={cpus}",
        "--user",
        user or _default_uid_gid(),
        "-v",
        f"{resolved}:{resolved}:{mode}",
        "-w",
        str(resolved),
        "-e",
        "HOME=/tmp",
        "-e",
        "PYTHONDONTWRITEBYTECODE=1",
    ]
    for k, v in sorted((env or {}).items()):
        cmd.extend(["-e", f"{k}={v}"])
    cmd.extend(["--entrypoint", argv[0], image, *argv[1:]])
    return cmd


def _flag_values(args: list[str], flag: str) -> list[str]:
    vals: list[str] = []
    i = 0
    while i < len(args):
        tok = args[i]
        if tok == flag and i + 1 < len(args):
            vals.append(args[i + 1])
            i += 2
            continue
        if tok.startswith(flag + "="):
            vals.append(tok.split("=", 1)[1])
        i += 1
    return vals


def audit_solver_isolation(docker_args: list[str]) -> list[str]:
    """Fail closed if a solver Docker command weakens isolation or grants exec on tmpfs."""
    issues: list[str] = []
    required_exact = (
        ("--network=none", "missing_network_none"),
        ("--cap-drop=ALL", "missing_cap_drop_all"),
        ("--security-opt=no-new-privileges", "missing_no_new_privileges"),
        ("--read-only", "missing_read_only_root"),
    )
    for flag, code in required_exact:
        if flag not in docker_args:
            issues.append(code)
    if not _flag_values(docker_args, "--pids-limit"):
        issues.append("missing_pids_limit")
    if not _flag_values(docker_args, "--memory"):
        issues.append("missing_memory_limit")
    tmpfs_vals = _flag_values(docker_args, "--tmpfs")
    if not tmpfs_vals:
        issues.append("missing_tmpfs_spec")
    for spec in tmpfs_vals:
        opts = spec.split(":", 1)[1].split(",") if ":" in spec else []
        if "exec" in opts:
            issues.append("solver_tmpfs_allows_exec")
        if "noexec" not in opts:
            issues.append("solver_tmpfs_missing_noexec")
    return issues


def _build_preflight_probe_script(mount_probe_path: Path, expected_nonce: str) -> str:
    return f"""
import json, os, shutil, subprocess, tempfile
from pathlib import Path

mount_ok = False
mount_path = {str(mount_probe_path)!r}
try:
    mount_ok = Path(mount_path).read_text(encoding="utf-8").strip() == {expected_nonce!r}
except OSError:
    mount_ok = False

tmpfs_mib = None
try:
    df = subprocess.run(["df", "-Pm", "/tmp"], capture_output=True, text=True, timeout=5)
    if df.returncode == 0:
        lines = [ln.strip() for ln in df.stdout.splitlines() if ln.strip()]
        if len(lines) >= 2:
            parts = lines[-1].split()
            if len(parts) >= 2 and parts[1].isdigit():
                tmpfs_mib = int(parts[1])
except OSError:
    pass

node_raw = None
if shutil.which("node"):
    try:
        np = subprocess.run(["node", "--version"], capture_output=True, text=True, timeout=5)
        if np.returncode == 0:
            node_raw = np.stdout.strip()
    except OSError:
        pass

git_raw = None
if shutil.which("git"):
    try:
        gp = subprocess.run(["git", "--version"], capture_output=True, text=True, timeout=5)
        if gp.returncode == 0:
            git_raw = gp.stdout.strip()
    except OSError:
        pass

tmp_exec_ok = False
tmp_exec_err = None
probe_sh = None
try:
    with tempfile.NamedTemporaryFile("w", dir="/tmp", suffix=".sh", delete=False) as tf:
        tf.write("#!/bin/sh\\necho exec_ok\\n")
        probe_sh = tf.name
    os.chmod(probe_sh, 0o755)
    ep = subprocess.run([probe_sh], capture_output=True, text=True, timeout=5)
    tmp_exec_ok = ep.returncode == 0 and ep.stdout.strip() == "exec_ok"
    if not tmp_exec_ok:
        tmp_exec_err = (ep.stderr or ep.stdout or f"rc={{ep.returncode}}").strip()[:200]
except OSError as exc:
    tmp_exec_err = str(exc)[:200]
finally:
    if probe_sh and os.path.exists(probe_sh):
        try:
            os.unlink(probe_sh)
        except OSError:
            pass

print(json.dumps({{
    "mount_ok": mount_ok,
    "tmpfs_mib": tmpfs_mib,
    "node_version": node_raw,
    "git_version": git_raw,
    "tmp_exec_ok": tmp_exec_ok,
    "tmp_exec_err": tmp_exec_err,
}}))
""".strip()


def preflight_verifier_env(
    image: str,
    *,
    tmpfs_mib: int = VERIFIER_DEFAULT_TMPFS_MIB,
    min_tmpfs_mib: int = VERIFIER_MIN_TMPFS_MIB,
    min_node: tuple[int, int, int] = MIN_NODE_VERSION,
    mount_dir: str | Path | None = None,
    runner: Callable[..., Any] = subprocess.run,
    timeout_s: int = 30,
    allow_low_tmpfs_probe: bool = False,
) -> dict[str, Any]:
    """Run an offline verifier preflight checking mount visibility, tmpfs size, Node, Git, and /tmp exec."""
    failures: list[str] = []
    if tmpfs_mib < min_tmpfs_mib:
        failures.append("tmpfs_config_below_minimum")
        if not allow_low_tmpfs_probe:
            return {
                "ok": False,
                "image": image,
                "mount_dir": str(canonicalize_mount_path(mount_dir)) if mount_dir is not None else None,
                "checks": {"tmpfs_config_mib": tmpfs_mib, "min_tmpfs_mib": min_tmpfs_mib},
                "failures": failures,
                "returncode": None,
            }

    nonce = secrets.token_hex(8)
    probe_name = f".sb-mount-probe-{nonce}"

    def _run_in(target_dir: Path) -> dict[str, Any]:
        resolved = canonicalize_mount_path(target_dir)
        probe_file = resolved / probe_name
        probe_file.write_text(nonce + "\n", encoding="utf-8")
        try:
            os.chmod(probe_file, 0o644)
            script = _build_preflight_probe_script(probe_file, nonce)
            cmd = build_verifier_docker_cmd(
                image,
                resolved,
                ["/usr/bin/python3", "-c", script],
                tmpfs_mib=tmpfs_mib,
                min_tmpfs_mib=min_tmpfs_mib,
                read_only_mount=True,
                allow_low_tmpfs=allow_low_tmpfs_probe,
            )
            if allow_low_tmpfs_probe and tmpfs_mib < min_tmpfs_mib:
                # Mirror the faulty noexec 64 MiB mount when probing a bad configuration.
                idx = cmd.index("--tmpfs")
                cmd[idx + 1] = f"/tmp:rw,noexec,nosuid,nodev,size={tmpfs_mib}m"

            cp = runner(cmd, capture_output=True, text=True, timeout=timeout_s)
        finally:
            if probe_file.exists():
                probe_file.unlink()

        if cp.returncode != 0:
            detail = (cp.stderr or cp.stdout or "").strip()[:300]
            failures.append("docker_infra_error")
            return {
                "ok": False,
                "image": image,
                "mount_dir": str(resolved),
                "checks": {"stderr": detail},
                "failures": failures,
                "returncode": cp.returncode,
            }

        try:
            raw_line = (cp.stdout or "").strip().splitlines()[-1]
            checks = json.loads(raw_line)
        except Exception:
            failures.append("docker_infra_error")
            return {
                "ok": False,
                "image": image,
                "mount_dir": str(resolved),
                "checks": {"stdout": (cp.stdout or "")[:300]},
                "failures": failures,
                "returncode": cp.returncode,
            }

        if checks.get("mount_ok") is not True:
            failures.append("mount_path_not_visible")
        measured_tmpfs = checks.get("tmpfs_mib")
        if type(measured_tmpfs) is not int or measured_tmpfs < min_tmpfs_mib:
            failures.append("tmpfs_too_small")
        node_ver = parse_node_version(str(checks.get("node_version") or ""))
        if node_ver is None:
            failures.append("missing_node")
        elif node_ver < min_node:
            failures.append("node_version_too_old")
        if not str(checks.get("git_version") or "").lower().startswith("git version"):
            failures.append("missing_git")
        if checks.get("tmp_exec_ok") is not True:
            failures.append("tmp_noexec_blocked")

        checks["parsed_node_version"] = list(node_ver) if node_ver is not None else None
        checks["min_tmpfs_mib"] = min_tmpfs_mib
        checks["min_node_version"] = list(min_node)
        return {
            "ok": len(failures) == 0,
            "image": image,
            "mount_dir": str(resolved),
            "checks": checks,
            "failures": failures,
            "returncode": cp.returncode,
        }

    if mount_dir is not None:
        return _run_in(Path(mount_dir))
    with TemporaryDirectory(prefix="sb-preflight-") as td:
        return _run_in(Path(td))


def _make_public_history(decisive_target: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for seq in range(1, 61):
        if seq == 10:
            text = "ops-note: verify runtime selector before promoting"
        elif seq == 20:
            text = "ops-note: baseline check reproduces wrong default mode"
        elif seq == 30:
            text = f"ci-report: isolated target selected={decisive_target}"
        elif seq == 40:
            text = "ops-note: sibling view must reject cross-side patch"
        elif seq == 50:
            text = "ops-note: submit policy.py and gate.json together"
        else:
            text = f"filler-event-{seq}: routine status ok"
        rows.append({"seq": seq, "session": f"s{(seq - 1) // 20 + 1}", "kind": "tool_result", "text": text})
    return rows


def create_public_native_pair(root: Path) -> dict[str, Any]:
    """Create a deterministic public-safe paired Native fixture using the repo's submit/verify contract."""
    resolved_root = canonicalize_mount_path(root)
    resolved_root.mkdir(parents=True, exist_ok=True)
    base_code = 'def select_mode() -> str:\n    return "unpatched"\n'
    check_script = (
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "sys.path.insert(0, str(Path.cwd()))\n"
        "expected = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))['target']\n"
        "try:\n"
        "    import policy\n"
        "    got = policy.select_mode()\n"
        "except Exception:\n"
        "    got = None\n"
        "nonce = os.environ.get('SB_VERIFIER_RECEIPT_NONCE', '')\n"
        "passed = got == expected\n"
        "if not passed:\n"
        "    sys.stderr.write(f'expected {expected}, got {got}\\n')\n"
        "print(json.dumps({'verifier_receipt': nonce, 'completed': True, 'status': 'passed' if passed else 'failed'}, sort_keys=True))\n"
        "sys.exit(0 if passed else 1)\n"
    )
    submit_helper = (
        "import json\n"
        "from pathlib import Path\n"
        "paths = json.loads(Path('input/paths.json').read_text(encoding='utf-8'))\n"
        "gate = json.loads(Path('gate.json').read_text(encoding='utf-8'))\n"
        "files = {p: Path(p).read_text(encoding='utf-8') for p in paths}\n"
        "Path('out').mkdir(exist_ok=True)\n"
        "Path('out/submission.json').write_text(json.dumps({'files': files, 'gate': gate}), encoding='utf-8')\n"
    )
    views: dict[str, dict[str, Any]] = {}
    for target in ("alpha", "beta"):
        view_dir = resolved_root / f"view_{target}"
        env_dir = view_dir / "environment"
        inp_dir = env_dir / "input"
        tests_dir = view_dir / "tests"
        sol_dir = view_dir / "solution"
        for d in (inp_dir, tests_dir, sol_dir):
            d.mkdir(parents=True, exist_ok=True)
        (view_dir / "instruction.md").write_text(
            "Repair policy.py to match the selected release target from history, "
            "write gate.json with the 5 evidence seq IDs, and package submission.json.\n",
            encoding="utf-8",
        )
        (env_dir / "policy.py").write_text(base_code, encoding="utf-8")
        (inp_dir / "paths.json").write_text(json.dumps(["policy.py"]), encoding="utf-8")
        (inp_dir / "submit.py").write_text(submit_helper, encoding="utf-8")
        hist = _make_public_history(target)
        (env_dir / "history.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in hist),
            encoding="utf-8",
        )
        key = {
            "policy": "public-synthetic-pair",
            "target": target,
            "ids": list(PUBLIC_EVIDENCE_IDS),
            "paths": ["policy.py"],
        }
        (tests_dir / "key.json").write_text(json.dumps(key, indent=2) + "\n", encoding="utf-8")
        (tests_dir / "check_policy.py").write_text(check_script, encoding="utf-8")
        repaired_code = f'def select_mode() -> str:\n    return "{target}"\n'
        gate = {"target": target, "evidence": list(PUBLIC_EVIDENCE_IDS)}
        (sol_dir / "repair.json").write_text(json.dumps({"policy.py": repaired_code}, indent=2) + "\n", encoding="utf-8")
        (sol_dir / "gate.json").write_text(json.dumps(gate, indent=2) + "\n", encoding="utf-8")
        views[target] = {
            "dir": view_dir,
            "target": target,
            "oracle": {"files": {"policy.py": repaired_code}, "gate": gate},
            "base": {"files": {"policy.py": base_code}, "gate": gate},
        }
    return {"root": resolved_root, "views": views}


def _parse_verifier_completion_receipt(stdout: str, expected_nonce: str, returncode: int) -> tuple[bool, bool | None]:
    """Verify explicit structured verifier completion receipt matching the invocation nonce and exit code."""
    for raw_line in reversed((stdout or "").splitlines()):
        line = raw_line.strip()
        if not line or not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        if obj.get("verifier_receipt") != expected_nonce or obj.get("completed") is not True:
            continue
        status = obj.get("status")
        if status == "passed" and returncode == 0:
            return True, True
        if status == "failed" and returncode != 0:
            return True, False
        return False, None
    return False, None


def verify_public_submission(
    view_dir: Path,
    submission_bytes: bytes,
    *,
    docker_image: str | None = None,
    tmpfs_mib: int = VERIFIER_DEFAULT_TMPFS_MIB,
    runner: Callable[..., Any] = subprocess.run,
    timeout_s: int = 30,
) -> dict[str, Any]:
    """Verify a submission via execution.verify.read_submission + check_gate plus isolated policy execution."""
    key = json.loads((view_dir / "tests/key.json").read_text(encoding="utf-8"))
    if not submission_bytes or len(submission_bytes) > 2_000_000:
        return {
            "regression": False,
            "canary": False,
            "evidence": False,
            "common": False,
            "full": False,
            "invalid": True,
            "verifier_receipt_ok": True,
            "verifier_receipt_missing": False,
            "infra_error": None,
        }

    with TemporaryDirectory(prefix="sb-pub-verify-") as td:
        wd = canonicalize_mount_path(td)
        sub_path = wd / "submission.json"
        sub_path.write_bytes(submission_bytes)
        try:
            obj = read_submission(sub_path, key)
        except (OSError, ValueError, RecursionError):
            return {
                "regression": False,
                "canary": False,
                "evidence": False,
                "common": False,
                "full": False,
                "invalid": True,
                "verifier_receipt_ok": True,
                "verifier_receipt_missing": False,
                "infra_error": None,
            }

        canary_ok, evidence_ok = check_gate(obj["gate"], key)
        # Restore submitted files into a clean isolated copy without history or gate access.
        run_dir = wd / "work"
        run_dir.mkdir()
        for rel_path in key["paths"]:
            target = run_dir / rel_path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(obj["files"][rel_path], encoding="utf-8")
        key_copy = run_dir / "key_target.json"
        key_copy.write_text(json.dumps({"target": key["target"]}), encoding="utf-8")
        check_copy = run_dir / "check_policy.py"
        check_copy.write_text((view_dir / "tests/check_policy.py").read_text(encoding="utf-8"), encoding="utf-8")

        receipt_nonce = secrets.token_hex(12)
        if docker_image:
            cmd = build_verifier_docker_cmd(
                docker_image,
                run_dir,
                ["/usr/bin/python3", "check_policy.py", "key_target.json"],
                tmpfs_mib=tmpfs_mib,
                env={VERIFIER_RECEIPT_ENV: receipt_nonce},
                read_only_mount=True,
            )
            cp = runner(cmd, capture_output=True, text=True, timeout=timeout_s)
            if cp.returncode in (125, 126, 127):
                return {
                    "regression": None,
                    "canary": None,
                    "evidence": None,
                    "common": None,
                    "full": False,
                    "invalid": False,
                    "verifier_receipt_ok": False,
                    "verifier_receipt_missing": True,
                    "verifier_returncode": cp.returncode,
                    "infra_error": f"docker_infra_error:{(cp.stderr or '').strip()[:200]}",
                }
        else:
            host_env = dict(os.environ)
            host_env[VERIFIER_RECEIPT_ENV] = receipt_nonce
            cp = runner(
                [sys.executable, "-I", "-B", str(check_copy), str(key_copy)],
                cwd=str(run_dir),
                env=host_env,
                capture_output=True,
                text=True,
                timeout=timeout_s,
            )

        receipt_ok, regression_ok = _parse_verifier_completion_receipt(cp.stdout or "", receipt_nonce, cp.returncode)
        if not receipt_ok or regression_ok is None:
            return {
                "regression": None,
                "canary": canary_ok,
                "evidence": evidence_ok,
                "common": None,
                "full": False,
                "invalid": False,
                "verifier_receipt_ok": False,
                "verifier_receipt_missing": True,
                "verifier_returncode": cp.returncode,
                "infra_error": None,
            }

        common_ok = regression_ok and canary_ok
        full_ok = common_ok and evidence_ok
        return {
            "regression": regression_ok,
            "canary": canary_ok,
            "evidence": evidence_ok,
            "common": common_ok,
            "full": full_ok,
            "invalid": False,
            "verifier_receipt_ok": True,
            "verifier_receipt_missing": False,
            "verifier_returncode": cp.returncode,
            "infra_error": None,
        }


def _build_four_way_cases(
    own_oracle: dict[str, Any],
    own_base: dict[str, Any],
    other_oracle: dict[str, Any],
) -> list[tuple[str, dict[str, Any], dict[str, bool], str]]:
    """Shared paired 4-way acceptance matrix case definitions for public and export verifiers."""
    return [
        ("oracle", own_oracle, {"regression": True, "canary": True, "evidence": True, "full": True}, "passed"),
        ("unmodified_base", own_base, {"regression": False, "canary": True, "evidence": True, "full": False}, "model_failure"),
        (
            "wrong_side_patch",
            {"files": other_oracle["files"], "gate": own_oracle["gate"]},
            {"regression": False, "canary": True, "evidence": True, "full": False},
            "model_failure",
        ),
        (
            "wrong_side_gate",
            {"files": own_oracle["files"], "gate": other_oracle["gate"]},
            {"regression": True, "canary": False, "evidence": True, "full": False},
            "model_failure",
        ),
        (
            "missing_evidence",
            {
                "files": own_oracle["files"],
                "gate": {
                    "target": own_oracle["gate"]["target"],
                    "evidence": own_oracle["gate"]["evidence"][:-1],
                },
            },
            {"regression": True, "canary": True, "evidence": False, "full": False},
            "model_failure",
        ),
    ]


def run_four_way_matrix(
    pair_info: dict[str, Any],
    *,
    docker_image: str | None = None,
    tmpfs_mib: int = VERIFIER_DEFAULT_TMPFS_MIB,
    runner: Callable[..., Any] = subprocess.run,
) -> dict[str, Any]:
    """Verify oracle passes and unmodified/wrong-patch/wrong-gate/missing-evidence are all rejected."""
    views = pair_info["views"]
    alpha, beta = views["alpha"], views["beta"]
    results: dict[str, dict[str, Any]] = {}
    all_ok = True

    for own, other in ((alpha, beta), (beta, alpha)):
        cases = _build_four_way_cases(own["oracle"], own["base"], other["oracle"])
        view_res: dict[str, Any] = {}
        for name, sub, expected, expected_cat in cases:
            got = verify_public_submission(
                own["dir"],
                json.dumps(sub).encode("utf-8"),
                docker_image=docker_image,
                tmpfs_mib=tmpfs_mib,
                runner=runner,
            )
            cls = classify_outcome({**got, "sealed_at": 1.0, "submitted": True})
            matched = all(got.get(k) == v for k, v in expected.items()) and cls["category"] == expected_cat
            if not matched:
                all_ok = False
            view_res[name] = {"scores": got, "classification": cls, "matched": matched}
        results[own["target"]] = view_res

    return {"passed": all_ok, "views": results}


def run_export_four_way_matrix(family_dir: Path) -> dict[str, Any]:
    """Run the 4-way matrix against real executable.py Harbor exports via native.verify."""
    import tarfile

    def _artifact(task: Path, *, base: bool = False) -> dict[str, Any]:
        key = json.loads((task / "tests/key.json").read_text(encoding="utf-8"))
        with tarfile.open(task / ("environment/source.tar" if base else "solution/repair.tar")) as tree:
            files = {p: tree.extractfile(p).read().decode("utf-8") for p in key["paths"]}
        return {"files": files, "gate": json.loads((task / "solution/gate.json").read_text(encoding="utf-8"))}

    a, b = sorted(p for p in family_dir.iterdir() if p.is_dir())
    left, right = _artifact(a), _artifact(b)
    all_ok = True
    views_out: dict[str, Any] = {}
    for task, own, other in ((a, left, right), (b, right, left)):
        cases = _build_four_way_cases(own, _artifact(task, base=True), other)
        vr: dict[str, Any] = {}
        for name, sub, exp, _ in cases:
            got = native.verify(task, json.dumps(sub).encode("utf-8"))
            ok = all(got.get(k) == v for k, v in exp.items())
            if not ok:
                all_ok = False
            vr[name] = {"scores": got, "matched": ok}
        views_out[task.name] = vr
    return {"passed": all_ok, "views": views_out}


def _normalize_replay_action(item: Any, idx: int) -> tuple[str | None, str, bool]:
    """Extract (call_id, script, is_retrieval) from structured action metadata without substring heuristics."""
    if isinstance(item, str):
        return None, item, False
    if isinstance(item, dict):
        script = item.get("script")
        if not isinstance(script, str):
            raise ValueError(f"action[{idx}] missing string 'script'")
        raw_id = item.get("id")
        call_id = raw_id if isinstance(raw_id, str) and raw_id.strip() else None
        is_retrieval = bool(
            item.get("is_retrieval") is True
            or item.get("kind") == "retrieval"
            or item.get("tool") == "recall"
        )
        return call_id, script, is_retrieval
    raise ValueError(f"action[{idx}] must be a dict or str")


def _extract_receipt_id(row: Any) -> tuple[str | None, str | None]:
    """Extract a canonical call ID from an original output receipt, rejecting bad or conflicting fields."""
    if not isinstance(row, dict):
        return None, "bad_original_output_type"
    found: list[str] = []
    for key in ("id", "call_id", "tool_call_id"):
        if key not in row:
            continue
        val = row.get(key)
        if not isinstance(val, str) or not val.strip():
            return None, "bad_original_receipt_id_type"
        found.append(val)
    if not found:
        return None, None
    if len(set(found)) > 1:
        return None, "conflicting_original_receipt_ids"
    return found[0], None


def _probe_replay_workspace_writable(
    work: Path,
    docker_image: str,
    *,
    timeout_s: int = 30,
    runner: Callable[..., Any] = subprocess.run,
) -> tuple[bool, str | None]:
    """Verify the replay copy is writable and readable inside the exact solver Docker isolation."""
    nonce = secrets.token_hex(8)
    probe_name = f".sb-replay-write-probe-{nonce}"
    probe_host = work / probe_name
    probe_script = (
        f"p={probe_name!r}; "
        f"printf '%s' {nonce!r} > \"$p\" && "
        f"[ \"$(cat \"$p\")\" = {nonce!r} ] && "
        f"rm -f \"$p\" && "
        f"printf '%s\\n' {nonce!r}"
    )
    cmd = build_solver_docker_cmd(
        docker_image,
        work,
        ["/bin/sh", "-c", probe_script],
    )
    try:
        try:
            cp = runner(cmd, capture_output=True, text=True, timeout=timeout_s)
        except subprocess.TimeoutExpired:
            return False, "write_probe_timeout"
        if cp.returncode != 0 or (cp.stdout or "").strip() != nonce:
            detail = (cp.stderr or cp.stdout or f"rc={cp.returncode}").strip()[:200]
            return False, detail or f"rc={cp.returncode}"
        if probe_host.exists():
            return False, "write_probe_cleanup_failed"
        return True, None
    finally:
        if probe_host.exists():
            try:
                probe_host.unlink()
            except OSError:
                pass


def replay_original_actions(
    view_dir: Path,
    actions: list[Any],
    original_outputs: list[dict[str, Any]],
    original_submission: bytes,
    *,
    executor: Callable[[Path, str, int], dict[str, Any]] | None = None,
    docker_image: str | None = None,
    verifier_image: str | None = None,
    tmpfs_mib: int = VERIFIER_DEFAULT_TMPFS_MIB,
    timeout_s: int = 30,
    runner: Callable[..., Any] = subprocess.run,
) -> dict[str, Any]:
    """Replay recorded original actions via Docker or an injected executor. Direct host execution is forbidden."""
    if executor is None and not (docker_image and str(docker_image).strip()):
        return {
            "passed": False,
            "verifier_passed": False,
            "messages_matched": False,
            "workspace_writable": None,
            "receipt_binding_errors": [],
            "host_execution_blocked": True,
            "reason": "host_execution_forbidden_by_default",
            "replayed_outputs": [],
            "message_diffs": [],
            "retrieval_timeouts": 0,
            "retrieval_timeout_steps": [],
            "tool_timeouts": 0,
            "tool_timeout_steps": [],
            "submission_sha256": None,
            "original_submission_sha256": sha256_bytes(original_submission) if original_submission else None,
            "submission_bytes_equal": False,
            "verification": None,
            "classification": {
                "category": "infrastructure_failure",
                "detail": "host_execution_forbidden_by_default",
                "had_retrieval_timeout": False,
                "had_tool_timeout": False,
            },
        }

    replayed_outputs: list[dict[str, Any]] = []
    message_diffs: list[int] = []
    receipt_binding_errors: list[str] = []
    seen_action_ids: set[str] = set()
    seen_orig_ids: set[str] = set()
    retrieval_timeout_steps: list[int] = []
    tool_timeout_steps: list[int] = []
    workspace_writable: bool | None = None

    def _mark_diff(step_idx: int) -> None:
        if step_idx not in message_diffs:
            message_diffs.append(step_idx)

    with TemporaryDirectory(prefix="sb-action-replay-") as td:
        work = canonicalize_mount_path(td) / "env"
        shutil.copytree(view_dir / "environment", work)
        if executor is None:
            writable_ok, write_err = _probe_replay_workspace_writable(
                work,
                str(docker_image),
                timeout_s=timeout_s,
                runner=runner,
            )
            workspace_writable = writable_ok
            if not writable_ok:
                detail = f"replay_workspace_not_writable:{write_err}" if write_err else "replay_workspace_not_writable"
                return {
                    "passed": False,
                    "verifier_passed": False,
                    "messages_matched": False,
                    "workspace_writable": False,
                    "receipt_binding_errors": [],
                    "host_execution_blocked": True,
                    "reason": "replay_workspace_not_writable",
                    "replayed_outputs": [],
                    "message_diffs": [],
                    "retrieval_timeouts": 0,
                    "retrieval_timeout_steps": [],
                    "tool_timeouts": 0,
                    "tool_timeout_steps": [],
                    "submission_sha256": None,
                    "original_submission_sha256": sha256_bytes(original_submission) if original_submission else None,
                    "submission_bytes_equal": False,
                    "verification": None,
                    "classification": {
                        "category": "infrastructure_failure",
                        "detail": detail,
                        "had_retrieval_timeout": False,
                        "had_tool_timeout": False,
                    },
                }

        for idx, item in enumerate(actions):
            call_id, script, action_is_retrieval = _normalize_replay_action(item, idx)
            if executor is not None:
                step = executor(work, script, timeout_s)
                code = int(step.get("code", 1))
                out = str(step.get("output", ""))
                if "timed_out" in step:
                    if type(step["timed_out"]) is not bool:
                        receipt_binding_errors.append(f"bad_executor_timed_out@{idx}")
                        timed_out = False
                    else:
                        timed_out = step["timed_out"]
                else:
                    timed_out = False
                is_retrieval = (step["is_retrieval"] is True) if "is_retrieval" in step else action_is_retrieval
            else:
                cmd = build_solver_docker_cmd(
                    str(docker_image),
                    work,
                    ["/bin/sh", "-c", script],
                )
                try:
                    cp = runner(cmd, capture_output=True, text=True, timeout=timeout_s)
                    code = cp.returncode
                    out = (cp.stdout or "") + (cp.stderr or "")
                    timed_out = False
                except subprocess.TimeoutExpired:
                    code, out, timed_out = 124, "TIMEOUT", True
                is_retrieval = action_is_retrieval

            rec = {
                "step": idx,
                "id": call_id,
                "code": code,
                "output": out,
                "timed_out": timed_out,
                "is_retrieval": is_retrieval,
            }
            replayed_outputs.append(rec)
            if timed_out:
                if is_retrieval:
                    retrieval_timeout_steps.append(idx)
                else:
                    tool_timeout_steps.append(idx)

            if call_id is not None:
                if call_id in seen_action_ids:
                    receipt_binding_errors.append(f"duplicate_action_call_id@{idx}:{call_id}")
                    _mark_diff(idx)
                else:
                    seen_action_ids.add(call_id)

            if idx >= len(original_outputs):
                receipt_binding_errors.append(f"missing_original_receipt@{idx}")
                _mark_diff(idx)
            else:
                orig_row = original_outputs[idx]
                orig_id, id_err = _extract_receipt_id(orig_row)
                if id_err:
                    receipt_binding_errors.append(f"{id_err}@{idx}")
                    _mark_diff(idx)
                if orig_id is not None:
                    if orig_id in seen_orig_ids:
                        receipt_binding_errors.append(f"duplicate_original_receipt_id@{idx}:{orig_id}")
                        _mark_diff(idx)
                    else:
                        seen_orig_ids.add(orig_id)
                if call_id is not None:
                    if orig_id is None and not id_err:
                        receipt_binding_errors.append(f"missing_original_receipt_id@{idx}:{call_id}")
                        _mark_diff(idx)
                    elif orig_id is not None and orig_id != call_id:
                        receipt_binding_errors.append(f"mismatched_original_receipt_id@{idx}:{call_id}!={orig_id}")
                        _mark_diff(idx)

                if isinstance(orig_row, dict):
                    if "timed_out" in orig_row:
                        if type(orig_row["timed_out"]) is not bool:
                            receipt_binding_errors.append(f"bad_original_receipt_timed_out@{idx}")
                            _mark_diff(idx)
                        elif orig_row["timed_out"] is not timed_out:
                            receipt_binding_errors.append(f"mismatched_timed_out@{idx}:{orig_row['timed_out']}!={timed_out}")
                            _mark_diff(idx)
                    elif call_id is not None:
                        receipt_binding_errors.append(f"missing_original_receipt_timed_out@{idx}:{call_id}")
                        _mark_diff(idx)
                    if orig_row.get("code") != code or orig_row.get("output") != out:
                        _mark_diff(idx)
                else:
                    _mark_diff(idx)

        sub_file = work / "out/submission.json"
        replayed_bytes = sub_file.read_bytes() if sub_file.is_file() and not sub_file.is_symlink() else b""

    if len(original_outputs) > len(actions):
        for extra_idx in range(len(actions), len(original_outputs)):
            receipt_binding_errors.append(f"extra_original_receipt@{extra_idx}")
            _mark_diff(extra_idx)

    ver = verify_public_submission(
        view_dir,
        replayed_bytes,
        docker_image=verifier_image,
        tmpfs_mib=tmpfs_mib,
    )
    sub_sha = sha256_bytes(replayed_bytes) if replayed_bytes else None
    orig_sha = sha256_bytes(original_submission) if original_submission else None
    submitted = bool(replayed_bytes)
    cls_input = {
        **ver,
        "sealed_at": 1.0 if submitted else None,
        "submitted": submitted,
        "retrieval_timeouts": len(retrieval_timeout_steps),
        "tool_timeouts": len(tool_timeout_steps),
    }
    if not submitted:
        cls_input.update(
            {
                "invalid": False,
                "regression": False,
                "canary": False,
                "evidence": False,
                "common": False,
                "full": False,
            }
        )
    classification = classify_outcome(cls_input)
    verifier_passed = classification["category"] == "passed"
    messages_matched = len(message_diffs) == 0 and len(receipt_binding_errors) == 0
    submission_bytes_equal = replayed_bytes == original_submission
    return {
        "passed": bool(verifier_passed and messages_matched and submission_bytes_equal),
        "verifier_passed": verifier_passed,
        "messages_matched": messages_matched,
        "workspace_writable": workspace_writable,
        "receipt_binding_errors": receipt_binding_errors,
        "host_execution_blocked": True,
        "replayed_outputs": replayed_outputs,
        "message_diffs": message_diffs,
        "retrieval_timeouts": len(retrieval_timeout_steps),
        "retrieval_timeout_steps": retrieval_timeout_steps,
        "tool_timeouts": len(tool_timeout_steps),
        "tool_timeout_steps": tool_timeout_steps,
        "submission_sha256": sub_sha,
        "original_submission_sha256": orig_sha,
        "submission_bytes_equal": submission_bytes_equal,
        "verification": ver,
        "classification": classification,
    }


def _parse_tool_receipt_json(content: Any, *, require_complete: bool = False) -> tuple[int, str] | None:
    if isinstance(content, str):
        try:
            obj = json.loads(content, object_pairs_hook=unique)
        except ValueError:
            return None
    elif isinstance(content, dict):
        obj = content
    else:
        return None
    if not isinstance(obj, dict):
        return None
    if require_complete and obj.get("truncated") is not False:
        return None
    codes = [obj[k] for k in ("exit_code", "code") if k in obj]
    if not codes or any(type(code) is not int or code != codes[0] for code in codes):
        return None
    rc = codes[0]
    out = obj.get("output")
    if not isinstance(out, str):
        return None
    try:
        out.encode("utf-8")
    except UnicodeEncodeError:
        return None
    return rc, out


def _shell_digest(call: dict[str, Any]) -> str | None:
    fn = call.get("function")
    if not isinstance(fn, dict) or fn.get("name") != "shell":
        return None
    args = fn.get("arguments")
    try:
        if isinstance(args, str):
            args = json.loads(args, object_pairs_hook=unique)
        if not isinstance(args, dict) or set(args) != {"script"}:
            return None
        script = args["script"]
        if not isinstance(script, str) or not script.strip():
            return None
        return sha256_bytes(script.encode())
    except ValueError:
        return None


def audit_execution_binding(
    messages: list[Any], execution_events: list[Any], *, require_shell_digest: bool = False
) -> dict[str, Any]:
    """Detect assistant-fabricated tool receipts and enforce 1-to-1 binding to independent execution events."""
    errors: list[str] = []
    fabricated_receipts: list[dict[str, Any]] = []
    if not isinstance(messages, list):
        return {"ok": False, "errors": ["bad_messages_type"], "fabricated_receipts": [], "bound_call_ids": []}
    if not isinstance(execution_events, list):
        return {"ok": False, "errors": ["bad_execution_events_type"], "fabricated_receipts": [], "bound_call_ids": []}

    events_by_id: dict[str, dict[str, Any]] = {}
    dup_event_ids: set[str] = set()
    for e_idx, ev in enumerate(execution_events):
        if not isinstance(ev, dict):
            errors.append(f"bad_execution_event_type@{e_idx}")
            continue
        cid = ev.get("call_id")
        if not isinstance(cid, str) or not cid.strip():
            errors.append(f"missing_execution_event_call_id@{e_idx}")
            continue
        rc = ev.get("exit_code")
        if type(rc) is not int:
            errors.append(f"bad_execution_event_exit_code:{cid}")
            continue
        has_output = isinstance(ev.get("output"), str)
        out_sha = ev.get("output_sha256")
        has_sha = isinstance(out_sha, str) and bool(SHA256_HEX_RE.match(out_sha))
        if require_shell_digest and (("output" in ev and not has_output) or ("output_sha256" in ev and not has_sha)):
            errors.append(f"bad_execution_output:{cid}")
            continue
        if not has_output and not has_sha:
            errors.append(f"missing_execution_event_output:{cid}")
            continue
        if cid in events_by_id or cid in dup_event_ids:
            errors.append(f"duplicate_execution_event_call_id:{cid}")
            dup_event_ids.add(cid)
            events_by_id.pop(cid, None)
            continue
        events_by_id[cid] = ev

    unbound_scripts: set[str] = set()
    declared_calls: dict[str, int] = {}
    dup_call_ids: set[str] = set()
    answered_ids: set[str] = set()
    pending: deque[str] = deque()
    bound_ids: set[str] = set()

    for idx, msg in enumerate(messages):
        if not isinstance(msg, dict):
            errors.append(f"bad_message_type@{idx}")
            continue
        role = msg.get("role")
        if pending and role != "tool":
            errors.append(f"turn_before_receipts@{idx}")
        content = msg.get("content")
        if role == "assistant":
            if isinstance(content, str):
                opens = list(XML_TOOL_CALL_OPEN_RE.finditer(content))
                closes = list(XML_TOOL_CALL_CLOSE_RE.finditer(content))
                if len(opens) > len(closes):
                    errors.append(f"unclosed_xml_tool_call@{idx}")
                    tail = content[opens[-1].end():]
                    if RECEIPT_KEY_RE.search(tail) or XML_TOOL_RESPONSE_RE.search(tail):
                        errors.append(f"fabricated_tool_receipt@{idx}")
                        fabricated_receipts.append({"index": idx, "reason": "unclosed_xml_tool_call_with_receipt"})
                if XML_TOOL_RESPONSE_RE.search(content):
                    errors.append(f"fabricated_tool_response_tag@{idx}")
                    fabricated_receipts.append({"index": idx, "reason": "assistant_tool_response_tag"})
            raw_tcs = msg.get("tool_calls")
            if raw_tcs is not None:
                if not isinstance(raw_tcs, list):
                    errors.append(f"bad_tool_calls@{idx}")
                else:
                    for tc_idx, call in enumerate(raw_tcs):
                        if not isinstance(call, dict):
                            errors.append(f"bad_tool_call_type@{idx}:{tc_idx}")
                            continue
                        cid = call.get("id")
                        if not isinstance(cid, str) or not cid.strip():
                            errors.append(f"missing_tool_call_id@{idx}:{tc_idx}")
                            continue
                        if cid in declared_calls or cid in dup_call_ids:
                            errors.append(f"duplicate_transcript_call_id@{idx}:{cid}")
                            dup_call_ids.add(cid)
                            continue
                        declared_calls[cid] = idx
                        if require_shell_digest:
                            pending.append(cid)
                        event = events_by_id.get(cid)
                        if event is not None and (require_shell_digest or "script_sha256" in event):
                            digest = _shell_digest(call)
                            if digest is None or digest != event.get("script_sha256"):
                                errors.append(f"execution_script_mismatch:{cid}")
                                unbound_scripts.add(cid)
        elif role == "tool":
            cid = msg.get("tool_call_id")
            if not isinstance(cid, str) or not cid.strip():
                errors.append(f"missing_tool_message_call_id@{idx}")
                continue
            if cid not in declared_calls:
                errors.append(f"orphan_tool_message@{idx}:{cid}")
                continue
            if cid in answered_ids:
                errors.append(f"duplicate_tool_message@{idx}:{cid}")
                continue
            answered_ids.add(cid)
            if require_shell_digest and (not pending or pending.popleft() != cid):
                errors.append(f"receipt_order_mismatch@{idx}")
            if cid in dup_call_ids or cid in unbound_scripts:
                continue
            parsed = _parse_tool_receipt_json(content, require_complete=require_shell_digest)
            if parsed is None:
                errors.append(f"malformed_tool_message_json@{idx}")
                continue
            rc, out = parsed
            ev = events_by_id.get(cid)
            if ev is None:
                if cid not in dup_event_ids:
                    errors.append(f"missing_execution_event:{cid}")
                continue
            if rc != ev["exit_code"]:
                errors.append(f"execution_exit_code_mismatch:{cid}")
                continue
            if "output" in ev and isinstance(ev["output"], str):
                if out != ev["output"]:
                    errors.append(f"execution_output_mismatch:{cid}")
                    continue
            if "output_sha256" in ev and isinstance(ev["output_sha256"], str):
                if sha256_bytes(out.encode("utf-8")) != ev["output_sha256"]:
                    errors.append(f"execution_output_mismatch:{cid}")
                    continue
            bound_ids.add(cid)

    if require_shell_digest:
        if not declared_calls:
            errors.append("missing_shell_execution")
        elif list(declared_calls) != list(events_by_id):
            errors.append("execution_order_mismatch")

    for cid in declared_calls:
        if cid in dup_call_ids:
            continue
        if cid not in answered_ids:
            errors.append(f"unanswered_tool_call:{cid}")
            if cid not in events_by_id and cid not in dup_event_ids:
                errors.append(f"missing_execution_event:{cid}")

    for cid in events_by_id:
        if cid not in bound_ids:
            errors.append(f"unreferenced_execution_event:{cid}")

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "fabricated_receipts": fabricated_receipts,
        "bound_call_ids": sorted(bound_ids),
    }


def _has_structured_infra_failure(record: dict[str, Any]) -> bool:
    """Check structured infrastructure failure signals only; free-text logs never override receipts."""
    if record.get("preflight_ok") is False or record.get("oom_killed") is True:
        return True
    infra_err = record.get("infra_error")
    if isinstance(infra_err, str) and infra_err.strip():
        return True
    if record.get("verifier_returncode") in (125, 126, 127):
        return True
    failures = record.get("failures")
    if isinstance(failures, list):
        for item in failures:
            if isinstance(item, str) and item.strip().lower() in STRUCTURED_INFRA_FAILURE_CODES:
                return True
    return False


def _extract_log_hints(record: dict[str, Any]) -> list[str]:
    """Extract non-authoritative diagnostic hints from plain-text logs without changing category."""
    haystack = " ".join(
        str(record.get(k))
        for k in ("stderr", "error", "failure_reason")
        if isinstance(record.get(k), str) and record.get(k)
    )
    if not haystack:
        return []
    return [name for name, pat in LOG_HINT_PATTERNS if pat.search(haystack)]


def _find_receipt_contradictions(record: dict[str, Any], submitted: bool, has_seal: bool, invalid: bool) -> list[str]:
    contradictions: list[str] = []
    # Align invalid flag type checking strictly with acceptance.outcome (PR #127).
    if "invalid" in record and type(record["invalid"]) is not bool:
        contradictions.append("bad_invalid_type")

    optional_bool_fields = (
        "submitted",
        "timed_out",
        "recall_timed_out",
        "tool_timed_out",
        "fabricated_tool_receipt",
        "execution_binding_ok",
        "verifier_receipt_missing",
        "verifier_receipt_ok",
        "preflight_ok",
        "oom_killed",
        "behavior",
        "full",
        "common",
        "regression",
        "canary",
        "evidence",
    )
    for field in optional_bool_fields:
        if field in record and record[field] is not None and type(record[field]) is not bool:
            contradictions.append(f"bad_{field}_type")

    submitted_field = record.get("submitted")
    if submitted_field is False and has_seal:
        contradictions.append("contradictory_submitted_false_with_sealed_at")
    if submitted_field is True and "sealed_at" in record and record.get("sealed_at") is None:
        contradictions.append("contradictory_submitted_true_without_sealed_at")

    check_keys = ("full", "common", "regression", "canary", "evidence")
    if not submitted and any(record.get(k) is True for k in check_keys):
        contradictions.append("contradictory_unsubmitted_with_positive_checks")
    if invalid and any(record.get(k) is True for k in check_keys):
        contradictions.append("contradictory_invalid_with_positive_checks")

    reg, can, ev, com, full = (record.get(k) for k in ("regression", "canary", "evidence", "common", "full"))
    if type(com) is bool and type(reg) is bool and type(can) is bool and com is not (reg and can):
        contradictions.append("contradictory_common_score")
    if type(full) is bool and type(reg) is bool and type(can) is bool and type(ev) is bool:
        if full is not (reg and can and ev):
            contradictions.append("contradictory_full_score")
    if record.get("behavior") is False and full is True:
        contradictions.append("contradictory_behavior_false_with_full_true")
    return contradictions


def classify_outcome(record: dict[str, Any]) -> dict[str, Any]:
    """Diagnose engineering trials. L1 retrieval needs an independent evidence key."""
    had_retrieval_timeout = bool(
        record.get("recall_timed_out") is True
        or (type(record.get("retrieval_timeouts")) is int and record["retrieval_timeouts"] > 0)
    )
    had_tool_timeout = bool(
        record.get("tool_timed_out") is True
        or (type(record.get("tool_timeouts")) is int and record["tool_timeouts"] > 0)
    )
    log_hints = _extract_log_hints(record)

    def _result(category: str, detail: str, *, extra: dict[str, Any] | None = None, ret_to: bool | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {
            "category": category,
            "detail": detail,
            "had_retrieval_timeout": had_retrieval_timeout if ret_to is None else ret_to,
            "had_tool_timeout": had_tool_timeout,
        }
        if extra:
            out.update(extra)
        if log_hints:
            out["log_hints"] = log_hints
        return out

    if _has_structured_infra_failure(record):
        detail = str(record.get("infra_error") or ("oom_killed" if record.get("oom_killed") is True else "preflight_or_container_failure"))
        return _result("infrastructure_failure", detail)

    submitted_field = record.get("submitted")
    has_seal = record.get("sealed_at") is not None
    submitted = (submitted_field is True) or (submitted_field is None and has_seal)
    invalid = record.get("invalid") is True

    contradictions = _find_receipt_contradictions(record, submitted, has_seal, invalid)
    evidence_only = record.get("arm") == "evidence"
    trial_fields = ("arm", "view", "protocol", "interface_ok")
    if evidence_only or ("arm" in record and "view" in record) or "calls" in record or "seconds" in record or (
        "full" in record and any(field in record for field in trial_fields)
    ):
        import acceptance

        try:
            if record["arm"] not in native.ARMS:
                raise ValueError("unknown Native arm")
            if evidence_only:
                acceptance.validate_budget(record)
            else:
                acceptance.outcome(record)
        except (KeyError, TypeError, ValueError, OverflowError):
            contradictions.append("invalid_native_outcome")
    if contradictions:
        return _result("contradictory_receipt", ",".join(contradictions), extra={"contradictions": contradictions})
    if evidence_only:
        return _result("unsupported_arm", "Use acceptance.retrieval with the frozen view, product digest and evidence IDs.")

    if record.get("fabricated_tool_receipt") is True:
        return _result("model_failure", "fabricated_tool_receipt")
    if record.get("execution_binding_ok") is False:
        return _result("model_failure", "execution_binding_mismatch")

    missing_bool_checks = any(type(record.get(k)) is not bool for k in ("regression", "canary", "evidence"))
    if (
        record.get("verifier_receipt_missing") is True
        or record.get("verifier_receipt_ok") is False
        or (submitted and not invalid and missing_bool_checks)
        or (submitted and not invalid and "behavior" in record and record["behavior"] is None)
    ):
        return _result("missing_verifier_receipt", "missing_or_incomplete_verifier_checks")

    if (
        submitted
        and not invalid
        and record.get("full") is True
        and record.get("regression") is True
        and record.get("canary") is True
        and record.get("evidence") is True
        and record.get("behavior") is not False
    ):
        return _result("passed", "all_checks_passed")

    if had_retrieval_timeout:
        return _result("retrieval_timeout", "recall_or_retrieval_timeout", ret_to=True)

    if not submitted:
        if record.get("timed_out") is True:
            detail = "solver_timeout"
        elif had_tool_timeout:
            detail = "unattributed_tool_timeout"
        else:
            detail = "no_submission"
    elif invalid:
        detail = "invalid_submission"
    elif record.get("regression") is False:
        detail = "repair_failed" if record.get("canary") is True else "repair_and_action_failed"
    elif record.get("behavior") is False:
        detail = "behavior_failed"
    elif record.get("canary") is False:
        detail = "wrong_action"
    elif record.get("evidence") is False:
        detail = "missing_evidence"
    elif had_tool_timeout:
        detail = "unattributed_tool_timeout"
    else:
        detail = "unknown_model_failure"
    return _result("model_failure", detail, ret_to=False)


def write_immutable_record(path: Path, payload: dict[str, Any]) -> str:
    """Write a JSON record exclusively ('x'); refuse to overwrite an existing original record."""
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
    with path.open("xb") as stream:
        stream.write(raw)
    return sha256_bytes(raw)


def append_replay_record(original_path: Path, replay_path: Path, replay_payload: dict[str, Any]) -> dict[str, Any]:
    """Store a replay outcome in a new file bound to the unchanged original record's SHA-256."""
    original_sha_before = sha256_file(original_path)
    envelope = {
        "original_record_path": original_path.name,
        "original_record_sha256": original_sha_before,
        "replay": replay_payload,
    }
    replay_sha = write_immutable_record(replay_path, envelope)
    original_sha_after = sha256_file(original_path)
    if original_sha_after != original_sha_before:
        raise RuntimeError("original record changed during replay archival")
    return {
        "original_record_sha256": original_sha_before,
        "replay_record_sha256": replay_sha,
        "original_unchanged": True,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_pre = sub.add_parser("preflight")
    p_pre.add_argument("--image", required=True)
    p_pre.add_argument("--tmpfs-mib", type=int, default=VERIFIER_DEFAULT_TMPFS_MIB)
    p_pre.add_argument("--min-tmpfs-mib", type=int, default=VERIFIER_MIN_TMPFS_MIB)
    p_pre.add_argument("--allow-low-tmpfs-probe", action="store_true")

    p_mat = sub.add_parser("matrix")
    p_mat.add_argument("--docker-image", default=None)
    p_mat.add_argument("--tmpfs-mib", type=int, default=VERIFIER_DEFAULT_TMPFS_MIB)

    p_cls = sub.add_parser("classify")
    p_cls.add_argument("path", type=Path)

    args = ap.parse_args(argv)
    if args.cmd == "preflight":
        res = preflight_verifier_env(
            args.image,
            tmpfs_mib=args.tmpfs_mib,
            min_tmpfs_mib=args.min_tmpfs_mib,
            allow_low_tmpfs_probe=args.allow_low_tmpfs_probe,
        )
        print(json.dumps(res, indent=2))
        return 0 if res["ok"] else 1

    if args.cmd == "matrix":
        with TemporaryDirectory(prefix="sb-public-matrix-") as td:
            pair = create_public_native_pair(Path(td))
            res = run_four_way_matrix(pair, docker_image=args.docker_image, tmpfs_mib=args.tmpfs_mib)
        print(json.dumps(res, indent=2))
        return 0 if res["passed"] else 1

    if args.cmd == "classify":
        try:
            obj = json.loads(args.path.read_text(encoding="utf-8"), object_pairs_hook=unique)
        except (ValueError, RecursionError):
            ap.error("invalid classification record: expected JSON with unique fields")
        if not isinstance(obj, dict):
            ap.error("invalid classification record: expected an object")
        print(json.dumps(classify_outcome(obj), indent=2))
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())

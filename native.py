"""Prepare one offline Docker solver from an already-built execution task."""

import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time

from obelisk_baseline import project

ROOT = Path(__file__).resolve().parent
SESS = """#!/usr/bin/env python3
import socket, sys
with socket.create_connection(('127.0.0.1', 7411), timeout=20) as s:
    s.sendall(sys.argv[1].encode() if len(sys.argv)>1 else sys.stdin.buffer.read())
    s.shutdown(socket.SHUT_WR)
    print(s.makefile(encoding='utf8').read())
"""


def docker(*args, data=None, timeout=60):
    result = subprocess.run(
        ["docker", *args], input=data, capture_output=True, timeout=timeout
    )
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors="replace")[:600])
    return result.stdout


def install(ct, arm, history, source):
    def shell(script):
        return docker("exec", ct, "sh", "-ec", script)

    def copy(path, dest):
        docker("cp", str(path), ct + ":" + dest)

    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        if arm == "sess":
            (root / "sess").write_text(SESS)
            copy(root / "sess", "/usr/local/bin/sess")
            copy(ROOT / "loopx_session.mjs", "/srv/provider.mjs")
            archive = subprocess.check_output(
                [
                    "git",
                    "-C",
                    source,
                    "archive",
                    "HEAD",
                    "apps/workbench/packages/daemon/src",
                ]
            )
            docker("exec", "-i", ct, "tar", "xf", "-", "-C", "/srv", data=archive)
            shell("chmod 755 /usr/local/bin/sess; chmod -R a+rX /srv")
            (root / "fixture").write_text(json.dumps(dict(history=history)))
            copy(root / "fixture", "/srv/fixture")
            shell("chmod 644 /srv/fixture")
            docker(
                "exec",
                "-d",
                "-u",
                "1001:1001",
                ct,
                "sh",
                "-c",
                "node --experimental-transform-types /srv/provider.mjs /srv --serve /srv/fixture >/tmp/boot 2>&1",
            )
            for _ in range(100):
                try:
                    response = json.loads(shell("""sess '{"operation":"locate"}'"""))
                    if response["context"]["bindings"]:
                        shell("rm /srv/fixture")
                        return
                except RuntimeError:
                    time.sleep(0.15)
            raise RuntimeError(shell("head -c 600 /tmp/boot"))
        if arm != "obelisk":
            raise ValueError(arm)
        counts, messages = project(root, history)
        (root / "events.json").write_text(
            json.dumps({k: v[2] for k, v in messages.items()})
        )
        (root / "check.js").write_text("return sessions({limit:1000})")
        copy(source, "/srv/obelisk")
        copy(root / ".codex", "/tmp/.codex")
        copy(root / "events.json", "/input/events.json")
        copy(root / "check.js", "/srv/check.js")
        shell(
            "chmod -R a+rX /srv /input/events.json /tmp/.codex; "
            "chmod 755 /srv/obelisk/dist/cli/src/obelisk.js; "
            "ln -s /srv/obelisk/dist/cli/src/obelisk.js /usr/local/bin/obelisk"
        )

        def cli(*args):
            return docker("exec", "-u", "1000:1000", ct, "obelisk", *args)

        if cli("--version").strip() != b"0.5.0" or not json.loads(cli("--build"))["ok"]:
            raise ValueError("Obelisk CLI version or build failed")
        shell("rm -rf /tmp/.codex")
        index = json.loads(cli("--query", "/srv/check.js"))
        if {s["id"]: s["message_count"] for s in index} != counts:
            raise ValueError("incomplete projected sessions")


ARMS = {
    "state": "History withheld. Choose one target even if unsure. Empty evidence is OK for comparison.",
    "free": "Read /input/history.jsonl with any local tools.",
    "sess": """Use sess '<JSON>' or pipe one object. Read context even on truncation.
Operations: locate, timeline (limit 50), search (query, limit 10),
read_slice (session_ref and event_ref from hits, offset, max_chars up to 8000).
turn_id e123 is event 123. Batch calls and filter locally if useful.""",
    "obelisk": """Use obelisk --help, --search 'words' --limit 50 --context-limit 2,
or --query /tmp/q.js with a JS body, e.g. return sessions({limit:1000}).
Helpers include search, messages, overview and sql. /input/events.json maps
message.uuid to event number. Batch calls and filter locally if useful.""",
}


def start(task, arm, source=None):
    """Operator only. Use trusted executable.py exports and dependencies."""
    import uuid

    if arm in ("sess", "obelisk") and not source:
        raise ValueError("supply a trusted provider checkout or package")
    name = "sb-" + uuid.uuid4().hex
    flags = [] if arm == "free" else ["-v", "/dev/null:/input/history.jsonl:ro"]
    docker(
        "run",
        "-d",
        "--pull=never",
        "--network=none",
        "--cpus=2",
        "--memory=3g",
        "--pids-limit=256",
        "--name",
        name,
        "--security-opt=no-new-privileges",
        "--env",
        "HOME=/tmp",
        *flags,
        "sessionbench-local:" + task.name,
        "sleep",
        "3600",
    )
    try:
        if arm in ("sess", "obelisk"):
            with (task / "environment/history.jsonl").open() as f:
                install(name, arm, list(map(json.loads, f)), source)
        return name
    except BaseException:
        docker("rm", "-f", name)
        raise


def verify(task, submission):
    """Run the task's own grader against the collected bytes in a clean image."""
    if not submission or len(submission) > 2_000_000:
        return {"full": False, "invalid": True}
    raw = docker(
        "run",
        "--rm",
        "-i",
        "--network=none",
        "--cpus=2",
        "--memory=3g",
        "--pids-limit=256",
        "-v",
        str((task / "tests").resolve()) + ":/fixed:ro",
        "sessionbench-local:" + task.name,
        "sh",
        "-ec",
        "cat >/out/submission.json; cp -r /fixed /tests; "
        "sh /tests/test.sh >&2; cd /logs/verifier; "
        "cat reward.txt; if test -f checks.json; then cat checks.json; fi",
        data=submission,
        timeout=360,
    )
    reward, checks = raw.split(b"\n", 1)
    if not checks and reward == b"0":
        return {"full": False, "invalid": True}
    fields = json.loads(checks)
    if (
        set(fields) != {"regression", "canary", "evidence"}
        or any(type(v) is not bool for v in fields.values())
        or reward != (b"1" if all(fields.values()) else b"0")
    ):
        raise ValueError("inconsistent verifier result")
    return dict(
        **fields, full=reward == b"1", common=fields["regression"] and fields["canary"]
    )


def run(task, arm, source, receive, send, *, policy=None):
    """One serialized JSON string (a Bash script) per input line, EOF to seal."""
    if policy and arm != "sess":
        raise ValueError("a retrieval policy requires sess")
    name = start(task, arm, source)
    access = ARMS[arm]
    digest = None
    try:
        if policy:
            import workshop

            digest = workshop.install_policy(name, policy)
            access += "\nAdditional tool: sess-plan 'words' recommends native hits. Use --all after the words to include the remaining hits. Native sess is still available."

        brief = (task / "instruction.md").read_text()
        paths = (task / "environment/paths.json").read_text()
        start_time = time.monotonic()
        send(
            dict(
                instruction=brief,
                paths=json.loads(paths),
                access=access,
                budget="40 shell calls in 600s, each 40s and 16000 characters. EOF to finish.",
            )
        )
        calls = 0
        for _ in range(40):
            script = receive()
            if script is None or time.monotonic() - start_time >= 600:
                break
            if not isinstance(script, str):
                raise ValueError("expected a script")
            proc = subprocess.run(
                [
                    "docker",
                    "exec",
                    "-i",
                    "-u",
                    "1000:1000",
                    "-w",
                    "/app",
                    name,
                    "timeout",
                    "40",
                    "bash",
                    "-s",
                ],
                input=script.encode(),
                capture_output=True,
                timeout=50,
            )
            calls += 1
            text = (proc.stdout + proc.stderr).decode(errors="replace")
            send(
                dict(
                    code=proc.returncode,
                    output=text[:16000],
                    truncated=len(text) > 16000,
                )
            )
        duration = time.monotonic() - start_time
        submission = docker(
            "exec",
            "-u",
            "1000:1000",
            name,
            "sh",
            "-ec",
            "p=/out/submission.json; if test -f $p && ! test -L $p; then head -c 2000001 $p; fi",
        )
    finally:
        docker("rm", "-f", name)
    return dict(
        arm=arm,
        policy=digest,
        calls=calls,
        seconds=duration,
        **verify(task, submission),
    )


if __name__ == "__main__":
    import argparse
    import sys

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", type=Path)
    parser.add_argument("arm", choices=ARMS)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--policy", type=Path)
    opts = parser.parse_args()

    def receive():
        line = sys.stdin.readline()
        return json.loads(line) if line else None

    result = run(
        opts.task,
        opts.arm,
        opts.source,
        receive,
        lambda v: print(json.dumps(v), flush=True),
        policy=opts.policy,
    )
    print(json.dumps(result), file=sys.stderr)

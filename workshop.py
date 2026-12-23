"""Evaluate a reviewed retrieval policy through the LoopX Workbench API."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import time

import bench
import native

ROOT = Path(__file__).resolve().parent / "workshop"
IMAGE = "node:24.21.0-bookworm"


def install_policy(name, policy):
    for src, filename in [(ROOT / "run.mjs", "run.mjs"), (policy, "policy.mjs")]:
        if not src.is_file() or src.is_symlink():
            raise ValueError("expected a regular, reviewed module")
        native.docker("cp", src, name + ":/srv/" + filename)
    native.docker(
        "exec",
        name,
        "sh",
        "-ec",
        "chmod 644 /srv/policy.mjs; chmod 755 /srv/run.mjs; ln -sf /srv/run.mjs /usr/local/bin/sess-plan",
    )

    return hashlib.sha256(policy.read_bytes()).hexdigest()


def measure(history, gold, result):
    ids = [int(hit["turn_id"].removeprefix("e")) for hit in result["hits"]]
    seen = bench.found(history, ids, gold)
    required = {m["seq"] for m in bench.evidence(gold)}
    pool = set(result["pool"])
    if len(pool) != len(result["pool"]) or any(
        not k.startswith("e")
        or not k[1:].isdigit()
        or not 1 <= int(k[1:]) <= len(history)
        or k != f"e{int(k[1:])}"
        for k in pool
    ):
        raise ValueError("invalid pool")
    calls = result["searches"]
    if type(calls) is not int or not 1 <= calls <= 4 or len(pool) > 10 * calls:
        raise ValueError("invalid search budget")
    if not set(h["turn_id"] for h in result["hits"]) <= pool:
        raise ValueError("unseen turn")
    return dict(
        links=len(seen),
        required=len(required),
        complete=len(seen) == len(required),
        available=sum(f"e{i}" in pool for i in required),
        calls=calls,
    )


def trial(slug, checkout, policies):
    _, task, history, gold = bench.load(slug)
    name = (
        native.docker(
            "run",
            "-d",
            "--pull=never",
            "--network=none",
            "--memory=2g",
            "--cpus=2",
            "--pids-limit=128",
            "--security-opt=no-new-privileges",
            "-e",
            "HOME=/tmp",
            IMAGE,
            "sleep",
            "240",
        )
        .decode()
        .strip()
    )
    try:
        native.install(name, "sess", history, checkout)
        rows = []
        for policy in policies:
            digest = install_policy(name, policy)
            start = time.monotonic()
            response = native.docker(
                "exec", "-u", "1000:1000", name, "sess-plan", task["query"], timeout=30
            )
            score = measure(history, gold, json.loads(response))
            rows.append(
                dict(
                    task=slug,
                    panel=bench.panel(task),
                    policy=digest,
                    seconds=round(time.monotonic() - start, 3),
                    **score,
                )
            )
        return rows
    finally:
        native.docker("rm", "-f", name)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--loopx", required=True, type=Path)
    p.add_argument("--policy", type=Path, required=True)
    p.add_argument("tasks", nargs="+")
    args = p.parse_args()
    revision = subprocess.check_output(
        ["git", "-C", args.loopx, "rev-parse", "HEAD"], text=True
    ).strip()
    for slug in args.tasks:
        for row in trial(slug, args.loopx, [ROOT / "starter.mjs", args.policy]):
            print(json.dumps(dict(loopx=revision, **row)), flush=True)

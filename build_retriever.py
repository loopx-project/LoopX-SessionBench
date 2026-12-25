"""Operator for the multi-stage Build a session retriever challenge."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

import bench
import private_pack

ROOT = Path(__file__).resolve().parent / "challenges/build-retriever"
IMAGE = "node:24.21.0-bookworm@sha256:3d27e5c11e5786e309ec3e03f93ae536eb36e6e5eb3714d5eb3300a36157add0"


def groups():
    plan = json.loads(
        (ROOT / "groups.json").read_text(), object_pairs_hook=bench.unique
    )
    owner = {}
    for stage in ("develop", "checkpoint", "final"):
        for family in plan[stage]:
            if family in owner:
                raise ValueError("repeated family")
            owner[family] = stage
    rows = []
    for folder in sorted(bench.TASKS.iterdir()):
        if not folder.is_dir():
            continue
        meta = json.loads((folder / "task.json").read_text())
        rows.append(
            dict(
                task=folder.name,
                family=meta["family"],
                stage=owner.get(meta["family"], "unassigned"),
                panel=bench.panel(meta),
                dimensions=[d["id"] for d in meta["dimensions"]],
            )
        )
    if set(owner) - {r["family"] for r in rows}:
        raise ValueError("missing family")
    return rows


def cases(stage, pack=None):
    if pack and stage == "develop":
        raise ValueError("public development only")
    for r in private_pack.verify(pack)[0] if pack else groups():
        if r["stage"] == stage:
            instruction, t, h, gold = bench.load(
                r["task"], root=pack / "tasks" if pack else None
            )
            details = dict(r, report_group=bench.report_group(t, h, gold))
            data = dict(query=t["query"], instruction=instruction, history=h)
            yield details, data, gold


def prepare(dest):
    dest.mkdir(mode=0o700, parents=True, exist_ok=False)
    for name in ("instruction.md", "retriever.mjs", "check.mjs"):
        shutil.copyfile(ROOT / name, dest / name)
    examples = [
        dict(input=data, required=[m["seq"] for m in bench.evidence(gold)])
        for _, data, gold in cases("develop")
    ]
    (dest / "develop.json").write_text(json.dumps(examples, ensure_ascii=False))


def run_module(source, data):
    # Pass the module and one unlabeled input only. No host mounts, checkout,
    # other histories, runtime credentials or solution files in the container.
    if not source or len(source.encode()) > 64000 or "\0" in source:
        return None
    proc = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "-i",
            "--pull=never",
            "--network=none",
            "--read-only",
            # Match check.mjs and preserve Node file entrypoint semantics.
            "--tmpfs=/work:rw,nosuid,nodev,noexec,size=128k,mode=1777",
            "--workdir=/work",
            "--cpus=1",
            "--memory=512m",
            "--pids-limit=48",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--user=1000:1000",
            IMAGE,
            "bash",
            "-o",
            "pipefail",
            "-c",
            'printf "%s" "$1" > retriever.mjs && '
            "timeout -k 1 5 node retriever.mjs 2>/dev/null | head -c 4097",
            "evaluate",
            source,
        ],
        input=json.dumps(data).encode(),
        capture_output=True,
        timeout=30,
    )
    if proc.returncode == 125 or proc.stderr:
        raise RuntimeError("check Docker and pinned image availability")
    if proc.returncode or len(proc.stdout) > 4096:
        return None
    try:
        return json.loads(proc.stdout)
    except (UnicodeError, ValueError, RecursionError):
        return None


def score(r, data, gold, ids):
    try:
        found = len(bench.found(data["history"], ids, gold))
    except ValueError:
        return dict(**r, valid=False, complete=False, recall=0)
    need = len(bench.evidence(gold))
    return dict(**r, valid=True, complete=found == need, recall=found / need)


def summary(rows):
    by_family = {}
    for r in rows:
        by_family.setdefault(r["family"], []).append(r)
    return dict(
        tasks=len(rows),
        valid=sum(r["valid"] for r in rows),
        complete=sum(r["complete"] for r in rows),
        families=len(by_family),
        complete_families=sum(
            all(r["complete"] for r in rs) for rs in by_family.values()
        ),
        family_recall=sum(
            sum(r["recall"] for r in rs) / len(rs) for rs in by_family.values()
        )
        / len(by_family),
    )


def evaluate(stage, source, first=None, pack=None):
    results = {"candidate": [], "recent": [], "literal": [], "bm25": []}
    if first is not None:
        results["first_build"] = []
    for row, data, gold in cases(stage, pack):
        if first is not None:
            results["first_build"].append(
                score(row, data, gold, run_module(first, data))
            )
        h, q = data["history"], data["query"]
        for key, ids in {
            "candidate": run_module(source, data),
            "recent": [r["seq"] for r in h[-5:][::-1]],
            "literal": bench.baseline(h, {"query": q})[:5],
            "bm25": bench.bm25(h, q + " " + data["instruction"]),
        }.items():
            results[key].append(score(row, data, gold, ids))
    return {k: summary(rs) for k, rs in results.items()}, results


def fingerprint(pack=None):
    digest = hashlib.sha256()
    for p in [
        Path(__file__),
        Path(bench.__file__),
        Path(private_pack.__file__),
        *sorted(ROOT.iterdir()),
        *sorted(bench.TASKS.glob("*/*")),
    ]:
        if p.is_file():
            digest.update(p.relative_to(bench.ROOT).as_posix().encode() + b"\0")
            digest.update(hashlib.sha256(p.read_bytes()).digest())
    if pack:
        digest.update(private_pack.verify(pack)[1].encode())
    return digest.hexdigest()


def init(run, pack=None):
    if pack and (
        run.resolve().is_relative_to(bench.ROOT)
        or run.resolve().is_relative_to(pack.resolve())
    ):
        raise ValueError("external run directory required")
    version = fingerprint(pack)
    run.mkdir(mode=0o700, parents=True, exist_ok=False)
    prepare(run / "workspace")
    (run / "version").write_text(version)


def submit(run, stage, module, pack=None, *, autonomous=False):
    if (run / "version").read_text() != fingerprint(pack):
        raise ValueError("changed benchmark, use a new run")
    has_checkpoint = (run / "checkpoint" / "results.json").is_file()
    if stage == "final" and not has_checkpoint and not autonomous:
        raise ValueError("checkpoint required before final")
    if (
        stage not in ("checkpoint", "final")
        or module.is_symlink()
        or not module.is_file()
    ):
        raise ValueError("expected one regular module for this stage")
    data = module.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    folder = run / stage
    folder.mkdir(exist_ok=True)
    frozen = folder / "submission.mjs"
    if frozen.exists():
        if frozen.read_bytes() != data or (folder / "results.json").exists():
            raise ValueError("stage already sealed")
    else:
        with frozen.open("xb") as f:
            f.write(data)
    first = None
    if stage == "final" and has_checkpoint:
        previous = run / "checkpoint"
        raw = (previous / "submission.mjs").read_bytes()
        if (
            hashlib.sha256(raw).hexdigest()
            != json.loads((previous / "results.json").read_text())["sha256"]
        ):
            raise ValueError("checkpoint artifact changed")
        first = raw.decode(errors="replace")
    totals, details = evaluate(stage, data.decode(errors="replace"), first, pack)
    packet = dict(stage=stage, sha256=digest, scores=totals)
    with (folder / "results.json").open("x") as f:
        json.dump(dict(**packet, details=details), f)
    return packet


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["groups", "init", "checkpoint", "final"])
    parser.add_argument("run", nargs="?", type=Path)
    parser.add_argument("module", nargs="?", type=Path)
    parser.add_argument("--pack", type=Path)
    opts = parser.parse_args()
    if opts.action == "groups":
        print(
            json.dumps(
                private_pack.verify(opts.pack)[0] if opts.pack else groups(), indent=2
            )
        )
    elif not opts.run:
        parser.error("run directory required")
    elif opts.action == "init":
        init(opts.run, opts.pack)
    elif not opts.module:
        parser.error("submitted module required")
    else:
        print(json.dumps(submit(opts.run, opts.action, opts.module, opts.pack)))

"""Score a frozen product on the public executable panel, outside the solver."""

import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
from statistics import mean
import subprocess

import autonomous
import bench
import executable
import native


def load(path):
    return json.loads(path.read_bytes(), object_pairs_hook=bench.unique)


def frozen(run):
    """Require the version accepted by the operator, not a mutable work file."""
    digest = hashlib.sha256(
        autonomous.snapshot(run / "final/submission.mjs")
    ).hexdigest()
    receipt = load(run / "final/results.json")
    if receipt["stage"] != "final" or receipt["sha256"] != digest:
        raise ValueError("changed final")
    if (run / "started.json").exists():
        meta = load(run / "started.json")
        events = [
            json.loads(line, object_pairs_hook=bench.unique)
            for line in (run / "events.jsonl").read_text().splitlines()
        ]
        if [e["sha256"] for e in events if e["event"] == "final"] != [
            digest
        ] or hashlib.sha256(
            autonomous.snapshot(run / "final.mjs")
        ).hexdigest() != digest:
            raise ValueError("unbound final")
        if meta["settings"].get("fixed_window"):
            saves = [e for e in events if e["event"] == "candidate"]
            if (
                not saves
                or saves[-1]["sha256"] != digest
                or not 0 <= saves[-1]["elapsed"] < meta["seconds"]
            ):
                raise ValueError("expected last timely save")
    return digest


def panel(exports):
    """Bind each public pair to the two histories and keys pinned by executable.py."""
    for family, case in executable.CASES.items():
        views, ids = executable.views(case)
        expected = dict(views)
        tasks = sorted((exports / family).glob("*/instruction.md"))
        if len(tasks) != 2 or tasks[0].read_bytes() != tasks[1].read_bytes():
            raise ValueError("expected two identical handoffs")
        for instruction in tasks:
            task = instruction.parent
            key = load(task / "tests/key.json")
            if (
                key.get("policy") != family
                or not instruction.read_text().startswith(case.brief + "\n")
                or (task / "tests/verify.py").read_bytes()
                != (executable.KIT / "verify.py").read_bytes()
            ):
                raise ValueError("stale execution policy, regenerate both exports")
            history = (task / "environment/history.jsonl").read_text().splitlines()
            if key["ids"] != ids or expected.pop(key["target"], None) != list(
                map(json.loads, history)
            ):
                raise ValueError("unmatched history or action")
            yield family, task.name, native.view_digest(task)


def validate_budget(row):
    shells, seconds = native.budget(row["arm"])
    if (
        type(row["calls"]) is not int
        or not 0 <= row["calls"] <= shells
        or type(row["seconds"]) not in (int, float)
        or not math.isfinite(row["seconds"])
        or row["seconds"] < 0
    ):
        raise ValueError("invalid budget receipt")
    if "timed_out" in row and row["timed_out"] is not (row["seconds"] >= seconds):
        raise ValueError("inconsistent timeout")
    if row.get("invalid") is True and row.get("sealed_at") is None:
        return
    sealed = row["sealed_at"]
    if type(sealed) not in (int, float) or not (
        0 <= sealed <= row["seconds"] and sealed < seconds
    ):
        raise ValueError("unverified submission time")


def protocol(rows):
    versions = [row.get("protocol", "shell-v1") for row in rows]
    if (
        not versions
        or versions[0] not in ("shell-v1", native.PROTOCOL)
        or any(v != versions[0] for v in versions)
    ):
        raise ValueError("unknown or mixed submission protocols")
    return versions[0]


def diagnosis(row):
    """One result per validated view. A late stop never voids a timely seal."""
    if row.get("sealed_at") is None:
        return (
            "timeout" if row["seconds"] >= native.budget(row["arm"])[1] else "missing"
        )
    if row.get("invalid"):
        return "invalid"
    if row["arm"] == "evidence":
        return "complete" if row["evidence"] else "incomplete"
    if not row["regression"]:
        return "repair_failed" if row["canary"] else "repair_and_action_failed"
    return "passed" if row["canary"] else "wrong_action"


def outcome(row):
    validate_budget(row)
    invalid = row.get("invalid", False)
    if type(invalid) is not bool:
        raise ValueError("expected boolean invalid flag")
    if invalid:
        if row.get("full") is not False or any(
            row.get(k) for k in ("common", "regression", "canary", "evidence")
        ):
            raise ValueError("contradictory invalid submission")
        return False, False
    if any(type(row[k]) is not bool for k in ("regression", "canary", "evidence")):
        raise ValueError("expected boolean checks")
    common = row["regression"] and row["canary"]
    strict = common and row["evidence"]
    if row["common"] is not common or row["full"] is not strict:
        raise ValueError("contradictory checks")
    return common, strict


def score(rows, digest):
    """One independent pair per family in this edition, each with equal weight."""
    families = {}
    arms = set()
    seen = set()
    ready = True
    trials = []
    for family, view, row in rows:
        trials.append(row)
        arms.add(row["arm"])
        if row["arm"] not in ("candidate", "augmented") or row["sha256"] != digest:
            raise ValueError("wrong product")
        if row["view"] != view or view in seen:
            raise ValueError("missing or duplicated view")
        seen.add(view)
        common, strict = outcome(row)
        if type(row["interface_ok"]) is not bool:
            raise ValueError("missing interface check")
        ready &= row["interface_ok"]
        families.setdefault(family, []).append((common, strict, row["seconds"]))
    if len(arms) != 1 or any(len(pair) != 2 for pair in families.values()):
        raise ValueError("one access policy and complete pairs required")
    results = {
        f: dict(success=all(r[0] for r in pair), strict=all(r[1] for r in pair))
        for f, pair in families.items()
    }
    values = dict(
        paired_success=mean(int(r["success"]) for r in results.values()),
        paired_strict=mean(int(r["strict"]) for r in results.values()),
        solver_seconds=mean(r[2] for pair in families.values() for r in pair),
    )
    return observation(
        digest,
        ready,
        values,
        arm=arms.pop(),
        families=results,
        protocol=protocol(trials),
        outcomes={"L2": dict(Counter(map(diagnosis, trials)))},
    )


def observation(digest, ready, values, *, outcomes, **details):
    spec = load(Path(__file__).with_name("acceptance.json"))
    if "L1" not in outcomes:
        # Preserve standalone L2 reports. They cannot publish a joint observation.
        spec["metrics"] = [m for m in spec["metrics"] if m["metric"] in values]
    (primary,) = (m["metric"] for m in spec["metrics"] if m["primary"])
    candidate = "sha256:" + digest
    # Public tasks have already been exposed. Leave the independent confirmation
    # gate unverified even at 100%. Only LoopX owns ratchet state and promotion.
    observation = dict(
        candidate_ref=candidate,
        gate_results=[
            dict(gate_id="gate.panel", passed=True),
            dict(gate_id="gate.interface", passed=ready),
        ],
        metric_readings=[
            dict(metric_id=m["id"], candidate_ref=candidate, value=values[m["metric"]])
            for m in spec["metrics"]
        ],
    )
    return dict(
        scope="public_rehearsal",
        measured_layers=sorted(outcomes),
        outcomes=outcomes,
        primary_metric=primary,
        primary_score=values[primary],
        interface_ok=ready,
        **details,
        **values,
        bootstrap=spec,
        observation=observation,
    )


def engineering(entries, receipts, digest):
    expected = {receipts / family / name / "result" for family, name, _ in entries}
    if set(receipts.glob("*/*/result")) != expected:
        raise ValueError("expected one receipt for every preassigned view")
    return score(
        [
            (family, view, load(receipts / family / name / "result"))
            for family, name, view in entries
        ],
        digest,
    )


def retrieval(row, view, digest, ids):
    validate_budget(row)
    if (
        row["arm"] != "evidence"
        or row["view"] != view
        or row["sha256"] != digest
        or type(row["interface_ok"]) is not bool
    ):
        raise ValueError("wrong evidence product, history or interface")
    found = row["evidence_ids"]
    if found is not None and native.evidence_ids(json.dumps(found).encode()) is None:
        raise ValueError("malformed evidence receipt")
    complete = set(found or []) == set(ids)
    if row["invalid"] is not (found is None) or row["evidence"] is not complete:
        raise ValueError("inconsistent evidence verdict")
    return complete, len(set(found or []).intersection(ids)) / len(ids)


def metering(rows, rates):
    """Sum every attempt. Unreported tokens cannot be silently counted as free."""
    fields = (
        "prompt_cache_miss_tokens",
        "prompt_cache_hit_tokens",
        "completion_tokens",
    )
    totals = dict.fromkeys(fields, 0)
    for row in rows:
        usage = row.get("tokens")
        if usage is None and rates is None:
            return {"tokens": None, "estimated_cost": None}
        if (
            not isinstance(usage, dict)
            or any(
                type(usage.get(k)) is not int or usage[k] < 0
                for k in (*fields, "prompt_tokens")
            )
            or usage["prompt_tokens"] != usage[fields[0]] + usage[fields[1]]
        ):
            raise ValueError("missing or inconsistent token accounting")
        for field in fields:
            totals[field] += usage[field]
    cost = None
    if rates is not None:
        if len(rates) != 3 or not all(math.isfinite(r) and r >= 0 for r in rates):
            raise ValueError("expected three non-negative rates")
        cost = sum(totals[k] * r for k, r in zip(fields, rates)) / 1_000_000
    return dict(tokens=totals, estimated_cost=cost)


def combined(exports, receipts, digest, entries, repeats, rates=None):
    """Match within each round before averaging. Never pool best attempts."""
    if repeats < 1:
        raise ValueError("positive repeats required")
    expected = {
        receipts / str(i) / layer / f / name / "result"
        for i in range(1, repeats + 1)
        for layer in ("L1", "L2")
        for f, name, _ in entries
    }
    if set(receipts.glob("*/*/*/*/result")) != expected:
        raise ValueError("expected exactly the assigned trials")
    lanes = {"L1": [], "L2": []}
    seen = set()
    settings = set()
    ready = True
    pairs, views, rounds = [], [], []
    for i in range(1, repeats + 1):
        root = receipts / str(i)
        matched, found = [], {}
        for family, name, view in entries:
            path = Path(family, name, "result")
            first, second = [load(root / layer / path) for layer in ("L1", "L2")]
            matched.append((family, view, second))
            for layer, row in (("L1", first), ("L2", second)):
                lanes[layer].append(row)
                settings.add((row["model"], row["effort"]))
                key = json.dumps(row, sort_keys=True)
                if key in seen:
                    raise ValueError("replayed receipt")
                seen.add(key)
            ids = load(exports / family / name / "tests/key.json")["ids"]
            complete, recall = retrieval(first, view, digest, ids)
            ready &= first["interface_ok"]
            views.append((complete, recall, first["seconds"]))
            found[family] = found.get(family, 0) + int(complete)
        report = score(matched, digest)
        if report["arm"] != "candidate":
            raise ValueError("joint trials require product-only access")
        ready &= report["interface_ok"]
        results = report["families"]
        for family, pair in results.items():
            pair["complete_views"] = found[family]
            pair["retrieved"] = found[family] == 2
            pair["joint"] = pair["retrieved"] and pair["success"]
        pairs.extend(results.values())
        rounds.append(
            dict(round=i, families=results, solver_seconds=report["solver_seconds"])
        )
    if len(settings) != 1 or not all(
        isinstance(v, str) and v.strip() for v in next(iter(settings))
    ):
        raise ValueError("expected one solver model and effort")
    model, effort = settings.pop()
    values = dict(
        joint_success=mean(p["joint"] for p in pairs),
        evidence_complete=mean(v[0] for v in views),
        evidence_recall=mean(v[1] for v in views),
        retrieval_seconds=mean(v[2] for v in views),
        paired_success=mean(p["success"] for p in pairs),
        paired_strict=mean(p["strict"] for p in pairs),
        solver_seconds=mean(r["solver_seconds"] for r in rounds),
    )
    return observation(
        digest,
        ready,
        values,
        arm="candidate",
        rounds=rounds,
        protocol=protocol(lanes["L1"] + lanes["L2"]),
        outcomes={
            lane: dict(Counter(map(diagnosis, rows))) for lane, rows in lanes.items()
        },
        rates_per_million=rates,
        costs={k: metering(v, rates) for k, v in lanes.items()},
        model=model,
        effort=effort,
        views=len(views),
        pairs=len(pairs),
    )


def evaluate(exports, receipts, run, loopx=None, repeats=None, rates=None):
    if rates is not None and repeats is None:
        raise ValueError("rates require a two-layer report")
    entries = list(panel(exports))
    digest = frozen(run)
    report = (
        engineering(entries, receipts, digest)
        if repeats is None
        else combined(exports, receipts, digest, entries, repeats, rates)
    )
    if loopx:
        owner = (loopx / "loopx/control_plane/goals/acceptance_tree.ts").resolve()
        script = """
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
const { bootstrapAcceptanceTree, evaluateAcceptanceTree } = await import(pathToFileURL(process.argv[1]));
const { bootstrap, observation } = JSON.parse(readFileSync(0, 'utf8'));
const tree = bootstrapAcceptanceTree({goal_id: 'sessionbench', ...bootstrap});
if (bootstrap.metrics.some(m => m.composition && !tree.metrics.find(t => t.id === m.id)?.composition))
  throw new Error("LoopX checkout lacks metric composition support");
console.log(JSON.stringify(evaluateAcceptanceTree(tree, observation)));
"""
        report["tree"] = json.loads(
            subprocess.check_output(
                [
                    "node",
                    "--experimental-transform-types",
                    "--input-type=module",
                    "-e",
                    script,
                    str(owner),
                ],
                input=json.dumps(report).encode(),
                timeout=30,
            )
        )
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--rates",
        nargs=3,
        type=float,
        metavar=("MISS", "HIT", "OUTPUT"),
        help="Single tariff per million tokens in the operator's chosen currency",
    )
    for name in ("exports", "receipts", "run"):
        parser.add_argument(name, type=Path)
    parser.add_argument(
        "--repeats",
        type=int,
        help="Score both layers from numbered rounds. Omit for legacy L2 only.",
    )
    parser.add_argument(
        "--loopx",
        type=Path,
        help="Trusted LoopX checkout for in-memory AcceptanceTree evaluation",
    )
    print(json.dumps(evaluate(**vars(parser.parse_args())), indent=2))

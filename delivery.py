"""Pair native trial rows against a frozen plan. All sources stay operator-side."""

import argparse
import json
import re
from pathlib import Path

from native import ARMS


def report(plan, results):
    families = plan["families"]
    groups = plan["arms"]
    if not families or len(set(families)) != len(families) or not groups:
        raise ValueError("empty or duplicate family assignment")
    if any(
        v["arm"] not in ARMS
        or (
            v["policy"] is not None
            and (
                v["arm"] != "sess"
                or not isinstance(v["policy"], str)
                or not re.fullmatch(r"[0-9a-f]{64}", v["policy"])
            )
        )
        for v in groups.values()
    ):
        raise ValueError("unknown or incompatible arm")
    if len({(v["arm"], v["policy"]) for v in groups.values()}) != len(groups):
        raise ValueError("duplicate treatment")
    cases = [
        (family, view) for family in families for view in ("original", "alternate")
    ]
    remaining = {(g, *case) for g in groups for case in cases}
    rows = {}
    for r in results:
        key = (r["group"], r["family"], r["view"])
        if key not in remaining:
            raise ValueError("unexpected or duplicate result")
        remaining.remove(key)
        if r["cohort"] != plan["cohort"] or any(
            r[k] != groups[key[0]][k] for k in ("arm", "policy")
        ):
            raise ValueError("mixed cohort or treatment")
        scores = [r[k] for k in ("regression", "canary", "evidence")]
        if any(type(x) is not bool for x in scores) or (
            r["arm"] == "state" and scores[-1]
        ):
            raise ValueError("invalid check")
        if (
            any(
                type(r[k]) is not int or r[k] < 0
                for k in ("input", "cached", "output", "calls")
            )
            or r["cached"] > r["input"]
            or r["calls"] > 40
        ):
            raise ValueError("invalid telemetry")
        rows[key] = dict(
            **{
                k: r[k]
                for k in ["input", "output", "cached", "calls", "regression", "canary"]
            },
            common=all(scores[:2]),
            full=all(scores),
        )
    if remaining:
        raise ValueError("missing results")
    out = {}
    for g in groups:
        runs = [rows[(g, *case)] for case in cases]
        sums = {k: sum(r[k] for r in runs) for k in runs[0]}
        out[g] = dict(sums, n=len(runs), uncached=sums["input"] - sums["cached"])
        for metric in ("common", "full"):
            out[g][metric + "_pairs"] = [
                f
                for f in families
                if all(rows[g, f, v][metric] for v in ("original", "alternate"))
            ]
    return out


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("plan", type=Path)
    p.add_argument("rows", type=Path)
    args = p.parse_args()
    print(
        json.dumps(
            report(
                json.loads(args.plan.read_text()),
                map(json.loads, args.rows.read_text().splitlines()),
            ),
            indent=2,
        )
    )

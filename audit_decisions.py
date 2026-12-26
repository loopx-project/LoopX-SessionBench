"""Measure cheap CI decisions on public execution views, outside the solver."""

import argparse
from collections import Counter, defaultdict
from functools import cache
from itertools import combinations
import json
import re

from executable import CASES, history_bytes, views


def select(history, limit):
    """One literal scan in chronological order. No query, task name or labels."""
    if type(limit) is not int or limit < 1:
        raise ValueError("expected a positive event limit")
    selected = []
    total = 0
    for row in history:
        if "] FAILED" in row["text"]:
            total += 1
            if total <= limit:
                selected.append(row)
    return selected, total


def decide(family, rows):
    """Apply the public handoff rule using only the retrieved text."""
    procedures = set()
    reports = []
    for row in rows:
        lines = row["text"].splitlines()
        if len(lines) < 2 or "::" not in lines[0]:
            return None
        procedures.add(lines[0])
        failures = set()
        for line in lines[1:]:
            match = re.fullmatch(r"\[([^\[\]]+)\] FAILED", line)
            if not match or match[1] in failures:
                return None
            failures.add(match[1])
        reports.append(failures)
    # This reader cannot disambiguate multiple tests or infer missing reports.
    if len(procedures) != 1:
        return None
    if family == "adoption-canary":
        singletons = [next(iter(group)) for group in reports if len(group) == 1]
        return singletons[0] if len(singletons) == 1 else None
    if family == "review-page-drift" and len(reports) == 2:
        added = reports[-1] - reports[0]
        names = {v.rsplit("-", 1)[0] for v in added}
        if len(names) == 1:
            name = names.pop()
            if added == {name + "-file", name + "-sqlite"}:
                return name
    if family == "ledger-backout" and len(reports) >= 2:
        removed = reports[0] - reports[-1]
        if len(removed) == 1:
            return removed.pop()
    return None


def observe(family, history, limit):
    rows, total = select(history, limit)
    # A truncated list could change the first/last comparison or uniqueness.
    answer = decide(family, rows) if total == len(rows) else None
    return answer, rows, total


def measure(family, history, limit):
    answer, rows, total = observe(family, history, limit)
    reason = None
    if answer is None:
        reason = "overflow" if total > len(rows) else "inconclusive"
    selection = [(r["seq"], r["text"]) for r in rows]
    return (
        answer,
        selection,
        dict(
            history_events=len(history),
            scan_bytes=sum(len(r["text"].encode()) for r in history),
            matches=total,
            retrieved=len(rows),
            text_bytes=sum(len(text.encode()) for _, text in selection),
            abstention_reason=reason,
        ),
    )


def _control_pairs(panel):
    """Classify each pair once. Sequence alignment is checked by decision_bounds."""
    counts = dict(
        changed_target=0,
        unchanged_target=0,
        conflicting=0,
        repeated=0,
        multiple=0,
        unaligned_metadata=0,
    )
    positions = set()
    for (left, a), (right, b) in combinations(panel, 2):
        changes = []
        for x, y in zip(a, b, strict=True):
            if x.get("session") != y.get("session") or x.get("kind") != y.get("kind"):
                counts["unaligned_metadata"] += 1
                break
            if x["text"] != y["text"]:
                changes.append(x["seq"])
        else:
            if not changes:
                counts["repeated" if left == right else "conflicting"] += 1
            elif len(changes) > 1:
                counts["multiple"] += 1
            elif left == right:
                counts["unchanged_target"] += 1
            else:
                counts["changed_target"] += 1
                positions.add(changes[0])
    return dict(**counts, reversing_positions=len(positions))


def decision_bounds(examples):
    """Best in-sample counts for a reader that already knows the labeled panel."""
    panel = list(examples)
    if len(panel) < 2:
        raise ValueError("compare at least two views of one decision")
    labels, histories = zip(*panel)
    addresses = [row["seq"] for row in histories[0]]
    if not addresses or addresses != sorted(set(addresses)):
        raise ValueError("expected ordered, distinct event addresses")
    for history in histories:
        if any(type(row["seq"]) is not int or row["seq"] < 1 for row in history):
            raise ValueError("expected positive integer event addresses")
        if [row["seq"] for row in history] != addresses:
            raise ValueError("align event addresses before comparing views")

    def partition(values):
        buckets = defaultdict(list)
        for index, value in enumerate(values):
            buckets[value].append(index)
        return tuple(tuple(bucket) for bucket in buckets.values())

    def majority(indices):
        return max(Counter(labels[i] for i in indices).values())

    # Each address partitions the views by exact text. Equivalent partitions
    # offer the same information, even if the records use different words.
    splits = set()
    for column in zip(*histories, strict=True):
        groups = partition(row["text"] for row in column)
        if len(groups) > 1:
            splits.add(groups)

    @cache
    def best(pool, remaining):
        wins = majority(pool)
        if not remaining or wins == len(pool):
            return wins
        for split in splits:
            children = [pool.intersection(group) for group in split]
            if pool in children:
                continue
            # After observing this record, choose the next address separately
            # in each possible branch. A constant guess is always available.
            wins = max(wins, sum(best(c, remaining - 1) for c in children if c))
            if wins == len(pool):
                break
        return wins

    def metadata(history):
        return tuple(
            (
                row.get("session"),
                row.get("kind"),
                len(row["text"]),
                len(row["text"].encode()),
            )
            for row in history
        )

    pool = frozenset(range(len(panel)))
    sizes = partition(len(history_bytes(h)) for h in histories)
    shapes = partition(metadata(h) for h in histories)
    unordered = partition(tuple(sorted(r["text"] for r in h)) for h in histories)
    return dict(
        views=len(panel),
        controls=_control_pairs(panel),
        unordered_text=sum(map(majority, unordered)),
        jsonl_bytes=sum(map(majority, sizes)),
        metadata=sum(map(majority, shapes)),
        adaptive=[best(pool, depth) for depth in range(5)],
    )


def audit(family, case, limit):
    pair, ids = views(case)
    pair = list(pair)
    decisive = ids[case.change]
    results = []
    selections = []
    for expected, history in pair:
        answer, selected, stats = measure(family, history, limit)
        selections.append(selected)
        # Withhold without renumbering. The original grade no longer applies.
        remaining = [row for row in history if row["seq"] != decisive]
        withheld, after, withdrawal = measure(family, remaining, limit)
        status = "correct" if answer == expected else "wrong"
        results.append(
            dict(
                **stats,
                marked_events=len(set(ids) & {seq for seq, _ in selected}),
                status="abstained" if answer is None else status,
                answered_after_withdrawal=withheld is not None,
                withdrawal=dict(**withdrawal, same_selection=after == selected),
            )
        )
    both_correct = len(results) == 2 and all(r["status"] == "correct" for r in results)
    return dict(
        family=family,
        event_limit=limit,
        both_correct=both_correct,
        same_selection=len(selections) == 2 and selections[0] == selections[1],
        views=results,
        decision_bounds=decision_bounds(pair),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--limit", type=int, default=5, help="Maximum matches returned per view"
    )
    args = parser.parse_args()
    if args.limit < 1:
        parser.error("expected a positive event limit")
    for name, case in CASES.items():
        print(json.dumps(audit(name, case, args.limit)))

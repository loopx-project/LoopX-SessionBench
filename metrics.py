"""Score one frozen controlled-search panel from local, independently reviewed records."""

import argparse
import json
from collections import Counter, defaultdict
from heapq import nsmallest
from pathlib import Path
from statistics import mean

import bench

VIEWS = ("original", "control", "state")


def fields(row, expected):
    bench.require(
        type(row) is dict and row.keys() == set(expected.split()),
        f"expected {expected}",
    )


def prepare(plan):
    cap, units, _ = _prepare(plan)
    return cap, units


def _prepare(plan):
    fields(plan, "query_cap assignments")
    cap = plan["query_cap"]
    bench.require(type(cap) is int and cap > 0, "invalid query cap")
    rows = plan["assignments"]
    bench.require(type(rows) is list and rows, "empty plan")
    tasks, units = {}, {}
    for row in rows:
        fields(row, "task repeat hop")
        name, repeat, hop = row["task"], row["repeat"], row["hop"]
        bench.require(
            isinstance(name, str) and type(repeat) is int and repeat > 0,
            "invalid assignment",
        )
        if name not in tasks:
            tasks[name] = bench.load(name)
        _, task, h, j = tasks[name]
        bench.require(
            type(hop) is int and 1 <= hop <= len(bench.evidence(j)), "invalid hop"
        )
        key = name, repeat
        bench.require(key not in units, "duplicate assignment")
        units[key] = task["family"], h, j, hop
    groups = {bench.report_group(t, h, j) for _, t, h, j in tasks.values()}
    bench.require(
        len(groups) == 1,
        "report Core, Long, Native and below-pilot Native separately",
    )
    return cap, units, groups.pop()


def evaluate(row, unit, cap):
    fields(row, "task repeat hop view status pages cites action grounded")
    _, h, gold, hop = unit
    view, status = row["view"], row["status"]
    bench.require(type(row["hop"]) is int and row["hop"] == hop, "wrong removal")
    bench.require(
        view in VIEWS
        and status in ("answered", "timeout", "error", "over_budget", "replay"),
        "invalid view or status",
    )
    pages, cites = row["pages"], row["cites"]
    bench.require(
        type(pages) is list and (view != "state" or not pages), "invalid search history"
    )
    history = (
        bench.removed(h, bench.evidence(gold)[hop - 1]) if view == "control" else h
    )
    required = {e["seq"] for e in bench.evidence(gold)}
    seen = set()
    characters = 0
    first = single = None
    for i, page in enumerate(pages, 1):
        hits = bench.found(history, page, gold)
        characters += sum(len(history[n - 1]["text"]) for n in page)
        if view == "original" and i <= cap:
            seen.update(hits)
            if first is None and required <= seen:
                first = i
            if single is None and required.issubset(hits):
                single = i
    complete = bench.score(history, cites, gold)
    shown = {seq for page in pages for seq in page}
    bench.require(set(cites).issubset(shown), "unseen citation")
    action, grounded = row["action"], row["grounded"]
    bench.require(
        all(v is None or type(v) is bool for v in (action, grounded)),
        "expected boolean or null",
    )
    bench.require(view != "state" or grounded is None, "state has no retrieval grade")
    replay = status == "replay"
    if replay:
        bench.require(
            view == "original"
            and not cites
            and action is None
            and grounded is None
            and len(pages) <= cap,
            "replay contains a solver grade or exceeds budget",
        )
    elif status != "answered" or len(pages) > cap:
        action = grounded = False
    supported = None
    if action is False or grounded is False:
        supported = False
    elif action and grounded:
        supported = complete if view == "original" else bool(cites)
    returned = frozenset(
        (seq, history[seq - 1]["text"]) for page in pages[:cap] for seq in page
    )
    return dict(
        action=action,
        supported=supported,
        first=first,
        single=single,
        cited=None
        if replay
        else complete and status == "answered" and len(pages) <= cap,
        characters=characters,
        returned=returned,
        prefix_chain=max(required) <= len(returned) if view == "original" else None,
        suffix_chain=min(required) > len(history) - len(returned) if view == "original" else None,
        searched=bool(pages),
        queries=len(pages),
        unique_events=len(shown),
        events=sum(map(len, pages)),
        status="over_budget" if len(pages) > cap else status,
    )


def summarize(units, values):
    # Average repeats within each task, then tasks within each family.
    by_family = defaultdict(lambda: defaultdict(list))
    for (task, repeat), (family, *_) in units.items():
        value = values.get((task, repeat))
        if value is not None:
            by_family[family][task].append(int(value))
    known = sum(v is not None for v in values.values())
    return dict(
        known=known,
        assigned=len(units),
        total=sum(v for v in values.values() if v is not None) if known else None,
        family_mean=mean(
            mean(mean(rs) for rs in tasks.values()) for tasks in by_family.values()
        )
        if known == len(units)
        else None,
    )


def shortcut_checks(unit, returned, tail_events):
    """Compare search with readers that ignore the question and share its recent context."""
    _, history, gold, _ = unit
    end = max(0, len(history) - tail_events)
    needed = {m["seq"] for m in bench.evidence(gold) if m["seq"] <= end}
    extra = {seq for seq, _ in returned if seq <= end}
    budget = len(extra)
    checks = dict(
        extra_events=budget,
        tail_only=not needed,
        search=needed <= extra,
        prefix=all(i <= budget for i in needed),
        recent=all(i > end - budget for i in needed),
    )
    tools = [r for r in history[:end] if r["kind"] == "tool_result"]
    for unit_name, size in (("chars", len), ("words", lambda text: len(text.split()))):
        lengths = [(size(r["text"]), r["seq"]) for r in tools]
        for order, sign in (("shortest", 1), ("longest", -1)):
            ranked = nsmallest(budget, ((sign * length, seq) for length, seq in lengths))
            checks[f"{order}_{unit_name}"] = needed <= {seq for _, seq in ranked}
    for field, matches in (("most_digits", str.isdigit), ("most_uppercase", str.isupper)):
        ranked = nsmallest(
            budget, ((-sum(map(matches, r["text"])), r["seq"]) for r in tools)
        )
        checks[field] = needed <= {seq for _, seq in ranked}
    return checks


def report(plan, observations, *, tail_events=None):
    if tail_events is not None:
        bench.require(type(tail_events) is int and tail_events >= 0, "invalid tail size")
    cap, units, report_group = _prepare(plan)
    records = {v: {} for v in VIEWS}
    for row in observations:
        bench.require(
            isinstance(row, dict)
            and isinstance(row.get("task"), str)
            and type(row.get("repeat")) is int,
            "invalid row",
        )
        k = row["task"], row["repeat"]
        bench.require(k in units, "unassigned observation")
        result = evaluate(row, units[k], cap)
        group = records[row["view"]]
        bench.require(k not in group, "duplicate observation")
        group[k] = result

    orig, ctrl, state = (records[v] for v in VIEWS)
    if any(r["status"] == "replay" for r in orig.values()):
        bench.require(
            not ctrl
            and not state
            and all(r["status"] == "replay" for r in orig.values()),
            "do not pool replays and live runs",
        )

    def measure(values):
        return summarize(units, values)

    def column(group, field):
        return measure({k: r[field] for k, r in group.items()})

    def curve(field):
        return {
            budget: measure(
                {
                    k: r[field] is not None and r[field] <= budget
                    for k, r in orig.items()
                }
            )
            for budget in sorted({1, min(3, cap), min(5, cap), cap})
        }

    same_returns = {}
    pairs = {}
    deltas = {}
    for k in units:
        a = orig.get(k, {})
        b = ctrl.get(k, {})
        base = state.get(k, {})
        if a and b:
            same_returns[k] = a["returned"] == b["returned"]
        if a.get("supported") is not None and b.get("supported") is not None:
            pairs[k] = a["supported"] and b["supported"]
        if a.get("action") is not None and base.get("action") is not None:
            deltas[k] = int(a["action"]) - int(base["action"])

    result = dict(
        query_cap=cap,
        report_group=report_group,
        families=len({unit[0] for unit in units.values()}),
        statuses={
            v: dict(
                Counter(x["status"] for x in group.values()),
                missing=len(units) - len(group),
            )
            for v, group in records.items()
        },
        paired_decision=measure(pairs),
        paired_same_returns=measure(same_returns),
        original_supported=column(orig, "supported"),
        control_supported=column(ctrl, "supported"),
        original_action=column(orig, "action"),
        state_action=column(state, "action"),
        action_lift=measure(deltas),
        matched_outcomes=dict(
            wins=sum(v == 1 for v in deltas.values()),
            losses=sum(v == -1 for v in deltas.values()),
            ties=sum(v == 0 for v in deltas.values()),
        ),
        original_chain_by_query=curve("first"),
        original_single_page_chain_by_query=curve("single"),
        original_prefix_chain=column(orig, "prefix_chain"),
        original_suffix_chain=column(orig, "suffix_chain"),
        original_chain_cited=column(orig, "cited"),
        original_searched=column(orig, "searched"),
        original_queries=column(orig, "queries"),
        original_unique_events=column(orig, "unique_events"),
        original_events_shown=column(orig, "events"),
        original_text_chars=column(orig, "characters"),
    )
    if tail_events is not None:
        checks = {
            k: shortcut_checks(units[k], row["returned"], tail_events)
            for k, row in orig.items()
        }
        result["shortcuts"] = dict(
            tail_events=tail_events,
            **{
                field: column(checks, field)
                for field in (
                    "extra_events", "tail_only", "search", "prefix", "recent",
                    "most_digits", "most_uppercase",
                    "shortest_chars", "longest_chars", "shortest_words", "longest_words",
                )
            },
        )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("observations", type=Path)
    parser.add_argument(
        "--tail-events", type=int,
        help="compare position and length shortcuts with N recent events already visible",
        metavar="N",
    )
    args = parser.parse_args()
    try:
        plan = json.loads(
            args.plan.read_text(encoding="utf8"), object_pairs_hook=bench.unique
        )
        with args.observations.open(encoding="utf8") as f:
            print(
                json.dumps(
                    report(
                        plan,
                        (
                            json.loads(line, object_pairs_hook=bench.unique)
                            for line in f
                        ),
                        tail_events=args.tail_events,
                    ),
                    indent=2,
                )
            )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

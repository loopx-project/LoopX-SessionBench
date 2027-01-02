"""Audit decision shortcuts on public execution views, a local panel or an external pack."""

import argparse
from collections import Counter, defaultdict
from fractions import Fraction
from functools import cache
import hashlib
from itertools import combinations
import json
from pathlib import Path
import re
import sys

import bench
import build_retriever
import private_pack
from executable import CASES, history_bytes, views


def public_labels():
    """Read validated public tasks once. Keep only the family, handoff and IDs."""
    for folder in sorted(bench.TASKS.iterdir()):
        if folder.is_dir():
            brief, task, _, gold = bench.load(folder.name)
            yield task["family"], brief, [m["seq"] for m in bench.evidence(gold)]


def predict_ids(brief, examples):
    """Look up a citation set without observing the target history or key."""

    def words(text):
        return set(re.findall(r"\w+", text.casefold()))

    query = words(brief)
    best = 0
    winners = set()
    for text, ids in examples:
        terms = words(text)
        if not query & terms:
            continue
        similarity = Fraction(len(query & terms), len(query | terms))
        if similarity > best:
            best = similarity
            winners.clear()
        if similarity == best:
            winners.add(frozenset(ids))
    return winners.pop() if len(winners) == 1 else None


def handoff_lookup(brief, family, ids, labels):
    """One probe per shared handoff. Family membership only selects the pool."""

    def probe(pool):
        prediction = predict_ids(brief, pool)
        return dict(
            candidates=len(pool),
            attempted=prediction is not None,
            exact=prediction == set(ids),
        )

    labels = list(labels)
    return dict(
        public=probe([(text, key) for _, text, key in labels]),
        without_family=probe([(text, key) for f, text, key in labels if f != family]),
    )


def unique_positions(keys):
    counts = Counter(keys)
    return {key: i for i, key in enumerate(keys, 1) if counts[key] == 1}


def published_evidence(refs, *, incompatible=None):
    """Keep original events, released replacements and background separate."""
    import case_review

    events, controls, spans = set(), set(), set()
    backgrounds = []
    for ref in refs:
        revision, slug = ref.split(":", 1)
        try:
            _, _, history, gold = case_review.read_case(revision, slug)
        except case_review.IncompatibleCase:
            if incompatible is None:
                raise
            incompatible.append(ref)
            continue
        keys = private_pack.event_keys(history)
        positions = unique_positions(keys)
        marked = set()
        for mark in bench.evidence(gold):
            marked.add(mark["seq"])
            key = keys[mark["seq"] - 1]
            events.add(key)
            controls.add(private_pack.event_key(mark["control_text"]))
            spans.add(mark["span"])
            positions.pop(key, None)
        backgrounds.append((marked, positions))
    return events, controls, spans, backgrounds


def archived_exposures(gaps):
    """Supplement content probes only. Keep every gap in the partial report."""
    import case_review

    recovered, texts, spans = [], set(), set()
    for ref in gaps:
        try:
            history, gold = case_review.read_archived_evidence(*ref.split(":", 1))
        except case_review.IncompatibleCase:
            continue
        recovered.append(ref)
        for mark in bench.evidence(gold):
            texts.add(private_pack.event_key(history[mark["seq"] - 1]["text"]))
            texts.add(private_pack.event_key(mark["control_text"]))
            spans.add(private_pack.collapse_whitespace(mark["span"]))
    return recovered, texts, spans


def background_predictions(keys, backgrounds):
    """Separate a unique alignment from several that predict identical addresses."""
    current = unique_positions(keys)
    votes = Counter(
        (index, current[key] - pos)
        for index, (_, positions) in enumerate(backgrounds)
        for key, pos in positions.items()
        if key in current
    )
    best = max(votes.values(), default=0)
    if best < 2:
        return None, None
    prediction = None
    tied = False
    for (index, delta), count in votes.items():
        if count != best:
            continue
        marked, _ = backgrounds[index]
        shifted = {pos + delta for pos in marked}
        if not all(1 <= pos <= len(keys) for pos in shifted):
            return None, None
        if prediction is not None:
            if prediction != shifted:
                return None, None
            tied = True
        prediction = shifted
    return (None, prediction) if tied else (prediction, None)


def shifted_ids(keys, backgrounds):
    """Keep the original unique-winner probe for standalone callers."""
    return background_predictions(keys, backgrounds)[0]


def reference_summary(refs):
    return dict(
        count=len(refs),
        refs_sha256=hashlib.sha256("\n".join(refs).encode()).hexdigest(),
    )


def audit_pack(pack, *, published=(), tips=()):
    """Test public handoffs and, optionally, text lookup across published cases."""
    refs = sorted(set(published))
    pins = sorted(set(tips))
    gaps = []
    if pins:
        import case_review

        bench.require(not refs, "choose public tips or explicit cases")
        refs = case_review.published_versions(pins)
    release = private_pack.inspect_pack(pack)
    develop = {r["family"] for r in build_retriever.groups() if r["stage"] == "develop"}
    labels = list(public_labels())
    pools = {
        "develop": [(text, ids) for f, text, ids in labels if f in develop],
        "public": [(text, ids) for _, text, ids in labels],
    }
    if refs:
        events, controls, spans, backgrounds = published_evidence(
            refs, incompatible=gaps if pins else None
        )
        refs = sorted(set(refs) - set(gaps))
        bench.require(refs, "no compatible published cases")
        collapsed = {private_pack.collapse_whitespace(s) for s in spans}
        recovered, old_texts, old_spans = archived_exposures(gaps)
    stages = {}
    for stage in ("checkpoint", "final"):
        targets = [r for r in release.rows if r["stage"] == stage]
        counts = dict(tasks=len(targets), families=len({r["family"] for r in targets}))
        hits = {name: set() for name in pools}
        for name, pool in pools.items():
            counts[name] = dict(candidates=len(pool), attempted=0, exact=0, complete=0)
        if refs:
            probes = [
                "published_text",
                "published_control",
                "published_text_or_control",
                "published_span",
                "published_span_collapsed",
                "published_background",
                "published_background_tie",
            ]
            if recovered:
                probes.extend(
                    ["with_archive_text_or_control", "with_archive_span_collapsed"]
                )
            for name in probes:
                hits[name] = set()
                counts[name] = dict(attempted=0, exact=0, complete=0, overflow=0)
        for row in targets:
            brief, _, history, gold = release.load(row["task"])
            ids = {m["seq"] for m in bench.evidence(gold)}
            predictions = {
                name: predict_ids(brief, pool) for name, pool in pools.items()
            }
            if refs:
                keys = private_pack.event_keys(history)
                (
                    predictions["published_background"],
                    predictions["published_background_tie"],
                ) = background_predictions(keys, backgrounds)
                matches = {i for i, key in enumerate(keys, 1) if key in events}
                replacements = {i for i, key in enumerate(keys, 1) if key in controls}
                predictions["published_text"] = matches or None
                predictions["published_control"] = replacements or None
                # Pool positions before scoring. Never use gold to trim overflow.
                predictions["published_text_or_control"] = (matches | replacements) or None
                # A timestamp or log wrapper changes the event key while leaving
                # the published quote searchable. Count each address only once.
                literal, reflowed, archived = set(), set(), set()
                for i, event in enumerate(history, 1):
                    text = event["text"]
                    if any(span in text for span in spans):
                        literal.add(i)
                    compact = private_pack.collapse_whitespace(text)
                    if any(span in compact for span in collapsed):
                        reflowed.add(i)
                    elif old_spans and any(span in compact for span in old_spans):
                        archived.add(i)
                if recovered:
                    extra = {i for i, key in enumerate(keys, 1) if key in old_texts}
                    predictions["with_archive_text_or_control"] = (
                        matches | replacements | extra
                    ) or None
                    predictions["with_archive_span_collapsed"] = (
                        reflowed | archived
                    ) or None
                predictions["published_span"] = literal or None
                predictions["published_span_collapsed"] = reflowed or None
            for name, prediction in predictions.items():
                if prediction is None:
                    continue
                counts[name]["attempted"] += 1
                counts[name]["exact"] += prediction == ids
                # Single-query scoring allows extra valid addresses. Use the
                # original scorer so out-of-range predictions still fail.
                score = build_retriever.score(
                    row, {"history": history}, gold, sorted(prediction)
                )
                if "overflow" in counts[name] and not score["valid"]:
                    # Matches are unique, in range and never trimmed using the key.
                    counts[name]["overflow"] += 1
                if score["complete"]:
                    counts[name]["complete"] += 1
                    hits[name].add(row["family"])
        for name, families in hits.items():
            counts[name]["families_with_complete"] = len(families)
        stages[stage] = counts
    if private_pack.verify(pack)[1] != release.digest:
        raise ValueError("pack changed during audit")
    report = dict(pack_sha256=release.digest, stages=stages)
    if refs:
        report["published_cases"] = reference_summary(refs)
    if pins:
        report["published_history"] = dict(
            tips=reference_summary(pins), incompatible=reference_summary(gaps)
        )
        if recovered:
            report["published_history"]["archived_evidence"] = reference_summary(
                recovered
            )
    return report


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


def _control_pairs(panel, keys, tails=None):
    """Classify each pair once. Sequence alignment is checked by _aligned_panel."""
    counts = dict(
        changed_target=0,
        unchanged_target=0,
        conflicting=0,
        repeated=0,
        multiple=0,
        unaligned_metadata=0,
    )
    if tails is not None:
        counts.update(
            same_tail=0, same_tail_and_layout=0, nonempty_same_tail_and_layout=0
        )
    positions = set()
    witnessed = [set() for _ in panel] if keys is not None else None
    for i, j in combinations(range(len(panel)), 2):
        left, a = panel[i]
        right, b = panel[j]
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
                if tails is not None and tails[i][0] == tails[j][0]:
                    counts["same_tail"] += 1
                    if tails[i][1] == tails[j][1]:
                        counts["same_tail_and_layout"] += 1
                        # Identical exported bytes imply the same window occupancy.
                        if tails[i][2]:
                            counts["nonempty_same_tail_and_layout"] += 1
                if witnessed is not None:
                    for index in (i, j):
                        if changes[0] in keys[index]:
                            witnessed[index].add(changes[0])
    result = dict(controls=dict(**counts, reversing_positions=len(positions)))
    if witnessed is not None:
        result["citation_reversals"] = dict(
            marks=sum(map(len, keys)),
            witnessed_marks=sum(map(len, witnessed)),
            fully_witnessed_views=sum(
                found == required for found, required in zip(witnessed, keys, strict=True)
            ),
        )
    return result


def _aligned_panel(examples):
    panel = list(examples)
    if len(panel) < 2:
        raise ValueError("compare at least two views of one decision")
    histories = [history for _, history in panel]
    addresses = [row["seq"] for row in histories[0]]
    if not addresses or addresses != sorted(set(addresses)):
        raise ValueError("expected ordered, distinct event addresses")
    for history in histories:
        if any(type(row["seq"]) is not int or row["seq"] < 1 for row in history):
            raise ValueError("expected positive integer event addresses")
        if [row["seq"] for row in history] != addresses:
            raise ValueError("align event addresses before comparing views")

    return panel


def _citation_support(panel, keys, varying_addresses):
    """Compare the same cited texts across views, ignoring the other view's IDs."""
    counts = dict(
        sufficient_views=0,
        minimal_views=0,
        alternative_minimal_views=0,
        single_swap_views=0,
        ambiguous_views=0,
        uncontrasted_views=0,
    )
    if len({label for label, _ in panel}) == 1:
        counts["uncontrasted_views"] = len(panel)
        return counts

    positions = {row["seq"]: i for i, row in enumerate(panel[0][1])}
    candidates = [positions[seq] for seq in varying_addresses]
    for (target, history), ids in zip(panel, keys, strict=True):
        indices = [positions[address] for address in ids]
        witnesses = defaultdict(list)
        for other, alternative in panel:
            if other == target:
                continue
            differences = [
                i for i in indices if history[i]["text"] != alternative[i]["text"]
            ]
            if not differences:
                counts["ambiguous_views"] += 1
                break
            # Dropping this one citation would make the two projections identical.
            if len(differences) == 1:
                witnesses[differences[0]].append(alternative)
        else:
            counts["sufficient_views"] += 1
            if len(witnesses) != len(ids):
                continue
            counts["minimal_views"] += 1
            # After dropping one mark, only its witnesses can still
            # conflict. Each needs some other difference for an alternative
            # to exist. A single swap needs the SAME position for them all.
            outside = [i for i in candidates if i not in witnesses]
            alternative_found = False
            for conflicts in witnesses.values():
                if any(
                    all(history[i]["text"] != row[i]["text"] for row in conflicts)
                    for i in outside
                ):
                    counts["single_swap_views"] += 1
                    alternative_found = True
                    break
                if not alternative_found:
                    alternative_found = all(
                        any(history[i]["text"] != row[i]["text"] for i in outside)
                        for row in conflicts
                    )
            counts["alternative_minimal_views"] += int(alternative_found)
    return counts


def _metadata(history):
    return tuple(
        (
            row.get("session"),
            row.get("kind"),
            len(row["text"]),
            len(row["text"].encode()),
        )
        for row in history
    )


def tail_bounds(examples, token_budget, encode):
    """Count best in-sample decisions given only the exported whole-event suffix."""
    return _tail_report(_aligned_panel(examples), token_budget, encode)[0]


def _tail_report(panel, token_budget, encode):
    """Keep group membership local so paired controls can use the same windows."""
    if not callable(encode):
        raise ValueError("supply an event text encoder")
    if type(token_budget) is not int or token_budget < 1:
        raise ValueError("expected a positive token budget")

    # Repeated views often share almost all their events. Keep only counts
    # across views, never full token arrays or a process-wide history cache.
    @cache
    def cost(text):
        return len(encode(text))

    groups, combined = {}, {}
    memberships = []

    def record(buckets, key, label):
        group, counts = buckets.setdefault(key, (len(buckets), Counter()))
        counts[label] += 1
        return group

    events, tokens = [], []
    for label, history in panel:
        used = 0
        start = len(history)
        for row in reversed(history):
            size = cost(row["text"])
            if used + size > token_budget:
                break
            used += size
            start -= 1
        suffix = history_bytes(history[start:])
        layout = (len(history_bytes(history)), _metadata(history))
        tail_group = record(groups, suffix, label)
        combined_group = record(combined, (suffix, layout), label)
        memberships.append((tail_group, combined_group, bool(suffix)))
        events.append(len(history) - start)
        tokens.append(used)
    return dict(
        token_budget=token_budget,
        views=len(panel),
        no_history=max(Counter(label for label, _ in panel).values()),
        correct=sum(max(counts.values()) for _, counts in groups.values()),
        with_layout=sum(max(counts.values()) for _, counts in combined.values()),
        events=[min(events), max(events)],
        tokens=[min(tokens), max(tokens)],
    ), memberships


def decision_bounds(examples, *, fixed=False):
    """Best in-sample counts for a reader that already knows the labeled panel."""
    return _bounds(_aligned_panel(examples), fixed=fixed)


def _bounds(panel, *, fixed, keys=None, tails=None):
    labels, histories = zip(*panel)

    def partition(values):
        buckets = defaultdict(list)
        for index, value in enumerate(values):
            buckets[value].append(index)
        return tuple(tuple(bucket) for bucket in buckets.values())

    def majority(indices, outcomes=labels):
        return max(Counter(outcomes[i] for i in indices).values())

    # Each address partitions the views by exact text. Equivalent partitions
    # offer the same information, even if the records use different words.
    splits = set()
    for column in zip(*histories, strict=True):
        groups = partition(row["text"] for row in column)
        if len(groups) > 1:
            splits.add(groups)

    pool = frozenset(range(len(panel)))
    lengths = [len(history_bytes(h)) for h in histories]
    sizes = partition(lengths)
    shapes = partition(_metadata(h) for h in histories)
    # A reader can see file size and record shape together before opening
    # any body. Optimize subsequent reads within each observable group.
    layout = defaultdict(set)
    for shape, indices in enumerate(shapes):
        for i in indices:
            layout[shape, lengths[i]].add(i)
    pools = [frozenset(group) for group in layout.values()]
    unordered = partition(tuple(sorted(r["text"] for r in h)) for h in histories)
    result = dict(
        views=len(panel),
        **_control_pairs(panel, keys, tails),
        unordered_text=sum(map(majority, unordered)),
        jsonl_bytes=sum(map(majority, sizes)),
        metadata=sum(map(majority, shapes)),
    )

    def adaptive(outcomes):
        @cache
        def best(pool, remaining):
            wins = majority(pool, outcomes)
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

        return dict(
            adaptive=[best(pool, depth) for depth in range(5)],
            adaptive_with_layout=[
                sum(best(group, depth) for group in pools) for depth in range(5)
            ],
        )

    result.update(adaptive(labels))
    if keys is not None:
        # One reading strategy must recover both. The address set is part
        # of the answer to guess, never an observation supplied to the reader.
        result["action_and_ids"] = adaptive(tuple(zip(labels, keys, strict=True)))
    if fixed:
        # A fixed reader commits to the same addresses in every branch.
        # Equal partitions never need to be read twice. Stop as soon as the
        # adaptive upper bound is reached, even if fewer reads suffice.
        codes = []
        for split in sorted(splits):
            column = [None] * len(panel)
            for group, members in enumerate(split):
                for index in members:
                    column[index] = group
            codes.append(column)
        scores = [majority(pool)]
        for depth, ceiling in enumerate(result["adaptive"][1:], 1):
            wins = scores[-1]
            if wins < ceiling:
                for columns in combinations(codes, depth):
                    groups = partition(zip(*columns))
                    wins = max(wins, sum(map(majority, groups)))
                    if wins == ceiling:
                        break
            scores.append(wins)
        result["fixed"] = scores
    return result


def audit_panel(data, *, tail_tokens=None, encode=None):
    """Compare aligned alternatives to one handoff. Return counts only."""
    if not isinstance(data, dict) or data.keys() != {"views", "withdraw"}:
        raise ValueError("expected views and withdraw")
    if not isinstance(data["views"], list) or not isinstance(data["withdraw"], list):
        raise ValueError("expected lists of views and withdrawal groups")

    def addresses(values, known):
        if (
            not isinstance(values, list)
            or not values
            or any(type(i) is not int or i not in known for i in values)
        ):
            raise ValueError("expected nonempty lists of known event addresses")
        if len(set(values)) != len(values):
            raise ValueError("duplicate event address")
        return frozenset(values)

    examples, keys = [], []
    for view in data["views"]:
        if not isinstance(view, dict) or view.keys() != {"target", "history", "ids"}:
            raise ValueError("expected target, history and ids")
        label, history = view["target"], view["history"]
        if (
            not isinstance(label, str)
            or not label.strip()
            or not isinstance(history, list)
        ):
            raise ValueError("expected a nonempty target and an event list")
        for row in history:
            if (
                not isinstance(row, dict)
                or row.keys() != {"seq", "session", "kind", "text"}
                or type(row["seq"]) is not int
                or any(not isinstance(row[k], str) for k in ("session", "kind", "text"))
            ):
                raise ValueError("expected typed history records")
        examples.append((label, history))
        keys.append(addresses(view["ids"], {r["seq"] for r in history}))

    panel = _aligned_panel(examples)
    known = {r["seq"] for r in panel[0][1]}
    groups = [addresses(g, known) for g in data["withdraw"]]
    if len(set(groups)) != len(groups):
        raise ValueError("duplicate withdrawal group")

    # Common records cannot distinguish aligned histories. Serialize once
    # and retain only varying columns, including any metadata differences.
    varying = []
    for column in zip(*(history for _, history in panel), strict=True):
        encoded = tuple(history_bytes([row]) for row in column)
        if len(set(encoded)) > 1:
            varying.append((column[0]["seq"], encoded, column))

    def lookup_hits(observations, answers):
        # A reader familiar with the panel can guess once per observable group.
        buckets = defaultdict(Counter)
        for observation, answer in zip(observations, answers, strict=True):
            buckets[observation][answer] += 1
        return sum(max(counts.values()) for counts in buckets.values())

    def ceiling(hidden, *, text_only=False):
        # Use the same mask in every view. Removing just the gold events
        # from each one can reveal the answer through the resulting holes.
        remaining = (
            tuple(
                rows[i]["text"] if text_only else values[i]
                for seq, values, rows in varying if seq not in hidden
            )
            for i in range(len(panel))
        )
        return lookup_hits(remaining, (label for label, _ in panel))

    opposite = [
        keys[i] == keys[j]
        for i, j in combinations(range(len(panel)), 2)
        if panel[i][0] != panel[j][0]
    ]
    report = tails = None
    if tail_tokens is not None:
        report, tails = _tail_report(panel, tail_tokens, encode)
    result = _bounds(panel, fixed=True, keys=keys, tails=tails)
    if report is not None:
        result["tail_bounds"] = report
    result["citations"] = dict(
        distinct_sets=len(set(keys)),
        fixed_hits=max(Counter(keys).values()),
        metadata_hits=lookup_hits((_metadata(h) for _, h in panel), keys),
        opposite_pairs=len(opposite),
        reusable_pairs=sum(opposite),
    )
    result["citation_support"] = _citation_support(
        panel, keys, (seq for seq, _, _ in varying)
    )
    result["full_history"] = ceiling(set())
    # Keep a common mask even when a view needs fewer citations. Otherwise
    # the missing addresses themselves can disclose which action to take.
    cited = frozenset().union(*keys)
    result["uncited"] = dict(
        hidden=len(cited),
        no_history=result["adaptive"][0],
        text=ceiling(cited, text_only=True),
        exported=ceiling(cited),
    )
    result["withdrawals"] = [
        dict(
            events=len(group),
            together=ceiling(group),
            individually=[ceiling({seq}) for seq in order],
        )
        for group, order in zip(groups, data["withdraw"], strict=True)
    ]
    return result


def audit(family, case, limit, *, tail_tokens=None, encode=None, labels=None):
    bound = list(views(case))
    pair = [(target, history) for target, history, _ in bound]
    results = []
    selections = []
    for expected, history, ids in bound:
        decisive = ids[case.change]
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
    result = dict(
        family=family,
        event_limit=limit,
        both_correct=both_correct,
        same_selection=len(selections) == 2 and selections[0] == selections[1],
        views=results,
        decision_bounds=decision_bounds(pair),
    )
    if labels is not None:
        labels = list(labels)
        if all(ids == bound[0][2] for _, _, ids in bound):
            result["handoff_lookup"] = handoff_lookup(case.brief, family, bound[0][2], labels)
        else:
            for row, (_, _, ids) in zip(results, bound, strict=True):
                row["handoff_lookup"] = handoff_lookup(case.brief, family, ids, labels)
    if tail_tokens is not None:
        result["tail_bounds"] = tail_bounds(pair, tail_tokens, encode)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--limit", type=int, help="Maximum matches returned per view")
    parser.add_argument(
        "--tail-tokens", type=int, help="Audit a whole-event suffix using o200k_base"
    )
    parser.add_argument(
        "--public-handoffs",
        action="store_true",
        help="also try copying public citation sets using only the handoff",
    )
    mode.add_argument(
        "--pack", type=Path, help="check a local evaluation pack for handoff shortcuts"
    )
    mode.add_argument(
        "--panel-stdin",
        action="store_true",
        help="audit one local JSON panel instead of the public execution pairs",
    )
    exposure = parser.add_mutually_exclusive_group()
    exposure.add_argument(
        "--published-tip",
        action="append",
        default=[],
        metavar="COMMIT",
        help="with --pack, include public task versions reachable from this commit (repeatable)",
    )
    exposure.add_argument(
        "--published-case",
        action="append",
        default=[],
        metavar="COMMIT:SLUG",
        help="with --pack, compare quotes and background with a public revision (repeatable)",
    )
    args = parser.parse_args()
    if args.published_tip and args.pack is None:
        parser.error("--published-tip requires --pack")
    if args.published_case and args.pack is None:
        parser.error("--published-case requires --pack")
    if args.panel_stdin:
        if args.limit is not None or args.public_handoffs:
            parser.error("run --panel-stdin without public audit options")
    if args.limit is None:
        args.limit = 5
    if args.pack is not None:
        if args.public_handoffs or args.tail_tokens is not None:
            parser.error("--pack only accepts public reference options")
        try:
            report = audit_pack(
                args.pack, published=args.published_case, tips=args.published_tip
            )
        except Exception:
            # Validation errors may include private paths, labels or task text.
            parser.error("invalid or changed evaluation pack or public references")
        print(json.dumps(report))
        if args.published_tip and report["published_history"]["incompatible"]["count"]:
            sys.exit(3)
        sys.exit(0)
    if args.limit < 1:
        parser.error("expected a positive event limit")
    encode = None
    if args.tail_tokens is not None:
        if args.tail_tokens < 1:
            parser.error("expected a positive tail token budget")
        try:
            import tiktoken
        except ImportError:
            parser.error("install tiktoken==0.12.0 for --tail-tokens")
        encode = tiktoken.get_encoding("o200k_base").encode_ordinary
    if args.panel_stdin:
        try:
            report = audit_panel(
                json.load(sys.stdin, object_pairs_hook=bench.unique),
                tail_tokens=args.tail_tokens,
                encode=encode,
            )
        except (ValueError, RecursionError):
            parser.error("invalid panel: check fields, aligned addresses and groups")
        if encode is not None:
            report["tail_bounds"]["tokenizer"] = "o200k_base"
        print(json.dumps(report))
        sys.exit(0)
    labels = list(public_labels()) if args.public_handoffs else None
    for name, case in CASES.items():
        result = audit(
            name,
            case,
            args.limit,
            tail_tokens=args.tail_tokens,
            encode=encode,
            labels=labels,
        )
        if encode is not None:
            result["tail_bounds"]["tokenizer"] = "o200k_base"
        print(json.dumps(result))

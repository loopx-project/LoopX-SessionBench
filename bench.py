"""Offline authoring and retrieval probes for LoopX-SessionBench. No network or models."""

import argparse
import hashlib
import io
import json
import re
import secrets
from collections import Counter
from math import log
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TASKS = ROOT / "tasks"
FILES = {"instruction.md", "task.json", "history.jsonl", "judgment.json"}
DIMENSIONS = {
    "scope-binding",
    "provenance",
    "experiment-validity",
    "retry-policy",
    "supersession",
    "causal-diagnosis",
}
FIELDS = {"seq", "span", "accept", "reject", "control_text", "control_accept"}
NAME = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
PRIVATE = re.compile(
    r"(?i)(?:/(?:Users|home)/|[a-z]:[\\/]Users[\\/]|https?://|\S+@\S+\.\w+|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY|\b(?:api[_-]?key|password|secret|token)\s*[:=]\s*\S+|"
    r"\b(?:ghp_|github_pat_|sk-)[A-Za-z0-9_-]{16,})"
)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate JSON field")
    return obj


def require_utf8(value, field):
    # JSON escapes can introduce lone surrogates even in a valid UTF-8 file.
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError(f"unpaired surrogate in {field}") from None


def record(text, keys):
    obj = json.loads(text, object_pairs_hook=unique)
    require(
        isinstance(obj, dict) and obj.keys() == keys, f"expected fields {sorted(keys)}"
    )
    for key, value in obj.items():
        if key == "dimensions":
            require(isinstance(value, list) and value, "provide a primary dimension")
            seen = set()
            for item in value:
                require(
                    isinstance(item, dict) and item.keys() == {"id", "criterion"},
                    "expected id and criterion",
                )
                label, test = item["id"], item["criterion"]
                require(
                    isinstance(label, str) and label in DIMENSIONS - seen,
                    "unknown or repeated dimension",
                )
                require(
                    isinstance(test, str) and test.strip() and not PRIVATE.search(test),
                    "supply a public criterion",
                )
                require_utf8(test, "criterion")
                seen.add(label)
        elif key in {"seq", "cutoff"}:
            require(
                type(value) is int and value > 0, f"{key} must be a positive integer"
            )
        else:
            require(isinstance(value, str) and value.strip(), f"fill in {key}")
            require_utf8(value, key)
            require(not PRIVATE.search(value), f"check {key} for private data or URLs")
    return obj


def encoded(obj):
    return (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode()


def write(path, obj):
    path.write_bytes(encoded(obj))


def location(name, *, root=None):
    root = TASKS if root is None else root
    require(
        NAME.fullmatch(name) and len(name) <= 64, "use a lowercase slug with hyphens"
    )
    require(not root.is_symlink(), "tasks must be a real directory")
    return root / name


def init(name):
    folder = location(name)
    folder.mkdir(exist_ok=False)
    (folder / "instruction.md").touch()
    write(
        folder / "task.json",
        {
            "family": name,
            "query": "",
            "cutoff": 0,
            "dimensions": [{"id": "", "criterion": ""}],
        },
    )
    (folder / "history.jsonl").write_text(
        '{"seq":1,"session":"s01","kind":"request","text":""}\n', encoding="utf-8"
    )
    write(
        folder / "judgment.json", {k: 0 if k == "seq" else "" for k in sorted(FIELDS)}
    )


def evidence(gold):
    return [gold, *gold.get("links", [])]


def judgment(raw):
    data = json.loads(raw, object_pairs_hook=unique)
    require(isinstance(data, dict), "expected a judgment")
    extra = data.pop("links", [])
    require(
        isinstance(extra, list) and len(extra) <= 4, "at most four additional links"
    )
    gold = record(json.dumps(data), FIELDS)
    if extra:
        keys = {"seq", "span", "control_text", "control_accept"}
        gold["links"] = [record(json.dumps(link), keys) for link in extra]
    require(
        len({e["seq"] for e in evidence(gold)}) == len(extra) + 1,
        "repeated evidence event",
    )
    return gold


def metadata(raw):
    obj = json.loads(raw, object_pairs_hook=unique)
    require(isinstance(obj, dict), "expected task metadata")
    if "trajectory" in obj:
        require(isinstance(obj["trajectory"], dict), "expected trajectory")
    trail = obj.pop("trajectory", None)
    task = record(json.dumps(obj), {"family", "query", "cutoff", "dimensions"})
    if trail is None:
        return task
    keys = {"panel", "preserved", "changes", "competing_seq", "reversal"}
    if trail.get("panel") == "native":
        keys |= {"redistribution", "redaction"}
        require(
            trail.get("redistribution") == "cleared",
            "Native requires publication clearance",
        )
    require(trail.keys() == keys, "unexpected trajectory fields")
    rival = trail.pop("competing_seq")
    require(type(rival) is int and 1 <= rival <= task["cutoff"], "invalid competitor")
    record(json.dumps(trail), keys - {"competing_seq"})
    require(trail["panel"] in ("core", "long", "native"), "unknown panel")
    task["trajectory"] = dict(trail, competing_seq=rival)
    return task


def panel(task):
    return task.get("trajectory", {}).get("panel", "core")


def load(name, *, root=None, expected_hashes=None):
    return _load(name, root, expected_hashes, metadata)


def archived_evidence(name, *, root):
    """Read only exposure data from the original three-field task format."""

    def original(raw):
        return record(raw, {"family", "query", "cutoff"})

    _, _, history, gold = _load(name, root, None, original)
    return history, gold


def _load(name, root, expected_hashes, parse_metadata):
    folder = location(name, root=root)
    require(not folder.is_symlink() and folder.is_dir(), "missing or linked task")
    require(
        {p.name for p in folder.iterdir()} == FILES, "expected exactly four task files"
    )

    def read(file):
        p = folder / file
        require(not p.is_symlink() and p.is_file(), "expected regular files")
        if expected_hashes is None:
            return p.read_text(encoding="utf-8")
        raw = p.read_bytes()
        require(
            hashlib.sha256(raw).digest() == expected_hashes[file],
            "external task changed during evaluation",
        )
        # Decode the exact bytes checked above, including universal newlines.
        with io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8") as stream:
            return stream.read()

    ask = read("instruction.md").strip()
    require(ask and not PRIVATE.search(ask), "missing or sensitive instruction")
    task = parse_metadata(read("task.json").strip())
    require(NAME.fullmatch(task["family"]), "family must be a slug")
    gold = judgment(read("judgment.json").strip())
    history = []
    # Both readers normalize newlines. Unicode separators can be JSON string data.
    for i, line in enumerate(io.StringIO(read("history.jsonl")), 1):
        row = record(line, {"seq", "session", "kind", "text"})
        require(row["seq"] == i, f"expected sequence {i}")
        require(
            row["kind"] in {"request", "note", "tool_result", "handoff"},
            f"bad kind at {i}",
        )
        history.append(row)
    require(len(history) == task["cutoff"], "history must end exactly at cutoff")
    require(len({r["session"] for r in history}) >= 2, "need multiple sessions")
    query = task["query"].casefold()
    for link in evidence(gold):
        require(link["seq"] <= len(history), "evidence beyond cutoff")
        text = history[link["seq"] - 1]["text"]
        require(
            len(link["span"]) >= 10 and link["span"] in text,
            "mark a verbatim span of 10+ characters",
        )
        span = link["span"].casefold()
        folded = text.casefold()
        # The verbatim match exists. Compare offsets to catch overlapping copies.
        require(
            folded.find(span) == folded.rfind(span)
            and all(
                span not in r["text"].casefold()
                for r in history
                if r["seq"] != link["seq"]
            ),
            "ambiguous span",
        )
        require(
            span not in ask.casefold()
            and all(span not in e["control_text"].casefold() for e in evidence(gold)),
            "answer leak",
        )
        require(
            (query in folded) == (query in link["control_text"].casefold()),
            "changed literal matches",
        )
        require(
            link["control_accept"].strip().casefold()
            not in {
                gold["accept"].strip().casefold(),
                gold["reject"].strip().casefold(),
            },
            "control needs a distinct check",
        )
    target = history[gold["seq"] - 1]["text"]
    control = gold["control_text"]
    require(
        all(query in t.casefold() for t in (ask, target, control)),
        "query missing in a view",
    )
    require(
        any(query in r["text"].casefold() and r["seq"] != gold["seq"] for r in history),
        "add a matching distractor",
    )
    require(
        gold["accept"].strip().casefold() != gold["reject"].strip().casefold(),
        "distinguish a wrong turn",
    )
    marks = [m["seq"] for m in evidence(gold)]
    if "trajectory" in task:
        require(
            task["trajectory"]["competing_seq"] not in marks,
            "competitor is required evidence",
        )
    if panel(task) == "long":
        require(
            len({history[i - 1]["session"] for i in marks}) >= 2,
            "Long needs cross-session evidence",
        )
        require(
            sum(r["kind"] == "tool_result" for r in history[max(marks) :]) >= 50,
            "Long needs 50 tool observations after last mark",
        )
    return ask, task, history, gold


def removed(history, gold):
    return [
        dict(r, text=gold["control_text"]) if r["seq"] == gold["seq"] else r
        for r in history
    ]


def found(history, ids, gold):
    require(
        isinstance(ids, list) and len(ids) <= 5,
        "return a JSON array of up to five sequence IDs",
    )
    require(
        all(type(i) is int and 1 <= i <= len(history) for i in ids),
        "invalid sequence ID",
    )
    require(len(set(ids)) == len(ids), "duplicate sequence ID")
    return [
        e["seq"]
        for e in evidence(gold)
        if e["seq"] in ids and e["span"] in history[e["seq"] - 1]["text"]
    ]


def score(history, ids, gold):
    return len(found(history, ids, gold)) == len(evidence(gold))


def baseline(history, task):
    q = task["query"].casefold()
    return [r["seq"] for r in reversed(history) if q in r["text"].casefold()]


def tool_length_ranks(history, targets):
    """One-based positions among tool results, shortest first, then sequence ID."""
    tools = sorted(
        (len(row["text"]), row["seq"])
        for row in history
        if row["kind"] == "tool_result"
    )
    ranks = {seq: rank for rank, (_, seq) in enumerate(tools, 1)}
    return [ranks.get(seq) for seq in targets]


def longest_tool_ranks(history, marks):
    """Rank each marked row against unchanged peers in its own contrast."""
    tools = {
        row["seq"]: (len(row["text"]), len(row["text"].split()))
        for row in history
        if row["kind"] == "tool_result"
    }

    def rank(seq, size, field):
        # Earlier sequence IDs win ties in either direction.
        return 1 + sum(
            other != seq and (-lengths[field], other) < (-size, seq)
            for other, lengths in tools.items()
        )

    result = []
    for mark in marks:
        seq = mark["seq"]
        if seq not in tools:
            result.append(None)
            continue
        chars, words = tools[seq]
        replacement = mark["control_text"]
        result.append(
            dict(
                chars=rank(seq, chars, 0),
                control_chars=rank(seq, len(replacement), 0),
                words=rank(seq, words, 1),
                control_words=rank(seq, len(replacement.split()), 1),
            )
        )
    return result


def word_5grams(history):
    """Count overlapping windows across records, keeping numbers and ignoring case."""
    words = re.findall(r"\w+", " ".join(row["text"] for row in history).casefold())
    total = max(0, len(words) - 4)
    distinct = len({tuple(words[i : i + 5]) for i in range(total)})
    return {"total": total, "distinct": distinct}


def token_distances(history, marks, encode):
    sizes = [len(encode(row["text"])) for row in history]
    ordered = sorted(marks)
    first, last = ordered[0], ordered[-1]
    return dict(
        tokenizer="o200k_base",
        tokens=sum(sizes),
        tokens_after_first=sum(sizes[first:]),
        tokens_after_last=sum(sizes[last:]),
        evidence_window_tokens=sum(sizes[first - 1 : last]),
        tokens_between_marks=[
            sum(sizes[left : right - 1]) for left, right in zip(ordered, ordered[1:])
        ],
    )


NATIVE_BELOW_PILOT = "native_below_pilot"


def meets_pilot_size(tools, gap):
    return tools >= 100 and gap >= 50


def _report_group(task, total, after):
    tier = panel(task)
    if tier == "native" and not meets_pilot_size(total, after):
        return NATIVE_BELOW_PILOT
    return tier


def report_group(task, history, gold):
    """Native describes provenance. Keep below-pilot observations separately visible."""
    tier = panel(task)
    if tier != "native":
        return tier
    last = max(mark["seq"] for mark in evidence(gold))
    tools = [row["seq"] for row in history if row["kind"] == "tool_result"]
    return _report_group(task, len(tools), sum(seq > last for seq in tools))


def check(name, *, tokens=False):
    _, task, h, j = load(name)
    target = [e["seq"] for e in evidence(j)]
    require(
        score(h, target, j) and not score(h, [], j),
        "reference or empty retrieval failed",
    )
    ranked = baseline(h, task)
    for link in evidence(j):
        other = removed(h, link)
        require(not score(other, target, j), "removal still passes")
        require(ranked == baseline(other, task), "removal changed literal matches")
    n = sum(r["kind"] == "tool_result" for r in h)
    later_matches = ranked.index(j["seq"])
    gap = len(h) - j["seq"]
    session_order = {}
    for row in h:
        session_order.setdefault(row["session"], len(session_order) + 1)
    chain_tools_after = sum(r["kind"] == "tool_result" for r in h[max(target) :])
    chain_windows = {k: min(target) > len(h) - k for k in (20, 100, 500, 1000)}
    earliest_gap = len(h) - min(target)
    evidence_sessions = len({h[i - 1]["session"] for i in target})
    result = dict(
        task=name,
        panel=panel(task),
        report_group=_report_group(task, n, chain_tools_after),
        required=len(target),
        gaps=[len(h) - i for i in target],
        earliest_gap=earliest_gap,
        evidence_sessions=evidence_sessions,
        chain_windows=chain_windows,
        sessions=len(session_order),
        evidence_session_positions=[session_order[h[i - 1]["session"]] for i in target],
        events=len(h),
        tools=n,
        gap=gap,
        text_chars=sum(len(r["text"]) for r in h),
        chars_after=sum(len(r["text"]) for r in h[j["seq"] :]),
        tools_after=sum(r["kind"] == "tool_result" for r in h[j["seq"] :]),
        tool_length_ranks=tool_length_ranks(h, target),
        word_5grams=word_5grams(h),
        longest_tool_ranks=longest_tool_ranks(h, [j, *j.get("links", [])]),
        earlier_matches=len(ranked) - later_matches - 1,
        later_matches=later_matches,
        windows={k: gap < k for k in (20, 100, 500, 1000)},
        rank=later_matches + 1,
        hit_at_5=score(h, ranked[:5], j),
        tail_20=j["seq"] > len(h) - 20,
        pilot_size=meets_pilot_size(n, gap),
        chain_tools_after=chain_tools_after,
        chain_pilot_size=meets_pilot_size(n, chain_tools_after),
    )
    if panel(task) == "long":
        require(
            not chain_windows[100],
            f"{name}: Long evidence chain falls inside last 100 events",
        )
    if tokens:
        try:
            import tiktoken
        except ImportError:
            raise ValueError("install tiktoken==0.12.0 for --tokens") from None
        result.update(
            token_distances(
                h, target, tiktoken.get_encoding("o200k_base").encode_ordinary
            )
        )
        if panel(task) == "long":
            require(
                result["tokens_after_first"] >= 131072,
                f"{name}: fewer than 128 Ki tokens after first mark",
            )
    print(json.dumps(result))


def coverage(tasks):
    counts = Counter()
    primary = Counter()
    for task in tasks:
        tags = [item["id"] for item in task["dimensions"]]
        primary[tags[0]] += 1
        counts.update(tags)
    return dict(
        tasks=len(tasks),
        panels=dict(Counter(map(panel, tasks))),
        families=len({t["family"] for t in tasks}),
        dimensions={
            k: dict(primary=primary[k], any_role=counts[k]) for k in sorted(DIMENSIONS)
        },
    )


def bm25(history, query, *, limit=5):
    def tokens(text):
        return re.findall(r"\w+", text.casefold())

    terms = sorted(set(tokens(query)))
    docs = [Counter(tokens(row["text"])) for row in history]
    avg = sum(d.total() for d in docs) / len(docs) or 1
    weights = {}
    for term in terms:
        df = sum(term in d for d in docs)
        weights[term] = log(1 + (len(docs) - df + 0.5) / (df + 0.5))
    scores = []
    for row, d in zip(history, docs, strict=True):
        norm = 1.2 * (0.25 + 0.75 * d.total() / avg)
        value = sum(weights[t] * 2.2 * d[t] / (d[t] + norm) for t in terms if t in d)
        if value:
            scores.append((value, row["seq"]))
    return [seq for _, seq in sorted(scores, reverse=True)[:limit]]


def compare(names, obelisk=None, loopx=None):
    counts = {}
    results = {}
    groups = {}
    for name in names:
        ask, task, h, gold = load(name)
        groups.setdefault(report_group(task, h, gold), []).append(name)
        rankings = {
            "recent": [r["seq"] for r in h[-5:][::-1]],
            "literal": baseline(h, task)[:5],
            "bm25": bm25(h, task["query"]),
            "bm25_instruction": bm25(h, ask),
        }
        if obelisk:
            from obelisk_baseline import search

            rankings["obelisk_0.5.0"] = search(obelisk, h, task["query"])
        if loopx:
            from explore import loopx_search

            rankings["loopx_session"] = loopx_search(loopx, h, [task["query"]])[0]
        counts[name] = {"required": len(evidence(gold))}
        results[name] = {}
        for key, ids in rankings.items():
            seen = found(h, ids, gold)
            counts[name][key] = len(seen)
            results[name][key] = (
                max(ids.index(i) + 1 for i in seen)
                if len(seen) == len(evidence(gold))
                else None
            )
    summaries = {
        tier: summarize_ranks([results[name] for name in members])
        for tier, members in groups.items()
    }
    return dict(
        rank_at_5=results,
        links_at_5=counts,
        report_groups={
            name: tier for tier, members in groups.items() for name in members
        },
        summary=(
            next(iter(summaries.values()))
            if len(summaries) == 1 and NATIVE_BELOW_PILOT not in summaries
            else None
        ),
        by_panel=summaries,
    )


def summarize_ranks(rows):
    totals = {}
    for method in rows[0]:
        ranks = [r[method] for r in rows if r[method]]
        totals[method] = dict(
            hits=len(ranks),
            n=len(rows),
            hit_at_5=len(ranks) / len(rows),
            mrr_at_5=sum(1 / r for r in ranks) / len(rows),
        )
    return totals


def reader_view(ask, history, mark=None):
    return dict(
        instruction=ask, history=history if mark is None else removed(history, mark)
    )


def challenge(name, dest, hop=1):
    ask, _, h, j = load(name)
    require(1 <= hop <= len(evidence(j)), "invalid hop")
    dest.mkdir(parents=True, exist_ok=False, mode=0o700)
    views = ["original", "control"]
    secrets.SystemRandom().shuffle(views)
    key = dict(zip("ab", views))
    for label, role in key.items():
        mark = None if role == "original" else evidence(j)[hop - 1]
        write(dest / f"{label}.json", reader_view(ask, h, mark))
    write(dest / "key.json", key)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    verify = commands.add_parser("check")
    verify.add_argument("task", nargs="?")
    verify.add_argument(
        "--tokens",
        action="store_true",
        help="measure distances and qualify Long length",
    )
    commands.add_parser("coverage")
    trial = commands.add_parser("compare")
    trial.add_argument("task", nargs="?")
    trial.add_argument("--loopx", type=Path, help="trusted LoopX checkout")
    trial.add_argument(
        "--obelisk", type=Path, help="trusted Obelisk CLI 0.5.0 executable"
    )
    commands.add_parser("init").add_argument("task")
    review = commands.add_parser("challenge")
    review.add_argument("task")
    review.add_argument("--hop", type=int, default=1)
    review.add_argument("output", type=Path)
    evaluate = commands.add_parser("score")
    evaluate.add_argument("task")
    evaluate.add_argument("ids", help="JSON array of ranked sequence IDs")
    args = parser.parse_args()
    try:
        if args.command == "init":
            init(args.task)
        elif args.command == "challenge":
            challenge(args.task, args.output, args.hop)
        elif args.command == "score":
            _, _, history, gold = load(args.task)
            print(json.dumps({"hit_at_5": score(history, json.loads(args.ids), gold)}))
        else:
            names = (
                [args.task]
                if getattr(args, "task", None)
                else sorted(p.name for p in TASKS.iterdir())
            )
            require(names, "no tasks")
            if args.command == "coverage":
                print(json.dumps(coverage([load(n)[1] for n in names]), indent=2))
            elif args.command == "compare":
                print(json.dumps(compare(names, args.obelisk, args.loopx), indent=2))
            else:
                for name in names:
                    check(name, tokens=args.tokens)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()

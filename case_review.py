"""Prepare or check an operator's evidence worksheet for one committed case."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile

import bench

# Claims describe the task being evaluated, not the size of its history.
PATCH = (
    "same_start",
    "both_repairs_pass",
    "swapped_repairs_fail",
    "shared_patch_fails",
)
CONTROLS = {
    "code_only": ("without_history",),
    "lookup": ("single_fact_suffices",),
    "multi_hop_decision": ("partial_support_ambiguous",),
    "changed_implementation": PATCH,
    "multi_stage_recovery": (*PATCH, "interrupted_run", "rollback", "revalidation"),
}


def git(*args):
    result = subprocess.run(
        ["git", "--no-replace-objects", *args],
        cwd=bench.ROOT,
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1"},
        capture_output=True,
        check=False,
    )
    bench.require(result.returncode == 0, "cannot read case from local Git objects")
    return result.stdout


class IncompatibleCase(ValueError):
    """The local blobs were available but failed the current data contract."""


def published_versions(tips):
    """One reproducible reference per (slug, tree) across all reachable parents."""
    pins = sorted(set(tips))
    bench.require(pins, "provide a public commit")
    bench.require(
        git("rev-parse", "--is-shallow-repository").strip() == b"false",
        "public history requires a full clone",
    )
    for tip in pins:
        require_commit(tip)
    commits = git("rev-list", "--full-history", *pins, "--", "tasks")
    versions = {}
    for head in sorted(commits.decode().splitlines()):
        entries = git("ls-tree", "-z", head, "--", "tasks/")
        for entry in entries.split(b"\0"):
            if not entry:
                continue
            meta, path = entry.decode().split("\t", 1)
            _, kind, oid = meta.split()
            if kind != "tree":
                continue  # e.g. tasks/INDEX.md
            slug = path.removeprefix("tasks/")
            bench.location(slug)
            versions.setdefault((slug, oid), f"{head}:{slug}")
    bench.require(versions, "no published task versions")
    return sorted(versions.values())


def require_commit(head):
    bench.require(re.fullmatch("[a-f0-9]{40}", head), "expected full commit ID")
    bench.require(git("cat-file", "-t", head).strip() == b"commit", "expected commit")


def read_case(head, slug):
    return _read_blobs(head, slug, bench.load)


def read_archived_evidence(head, slug):
    return _read_blobs(head, slug, bench.archived_evidence)


def _read_blobs(head, slug, reader):
    """Use only the four regular data blobs. Never check out the proposed runner."""
    require_commit(head)
    bench.location(slug)
    tree = git("ls-tree", "-z", f"{head}:tasks/{slug}")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = root / slug
        folder.mkdir()
        for entry in tree.rstrip(b"\0").split(b"\0"):
            meta, name = entry.decode().split("\t", 1)
            mode, kind, oid = meta.split()
            bench.require(
                mode == "100644" and kind == "blob" and name in bench.FILES,
                "expected four regular data files",
            )
            (folder / name).write_bytes(git("cat-file", "blob", oid))
        try:
            return reader(slug, root=root)
        except ValueError as exc:
            raise IncompatibleCase(str(exc)) from exc


def worksheet(head, slug, claim, *, omit_events=False):
    _, task, _, gold = read_case(head, slug)
    marks = bench.evidence(gold)
    if claim == "multi_hop_decision":
        bench.require(len(marks) >= 2, "mark each hop of the decision")
    profile = (bench.ROOT / ".loopx/pr-review-profile.json").read_bytes()
    fields = next(
        row["fields"]
        for row in json.loads(profile)["required_evidence_overlays"]
        if row["evidence_id"] == "session_case_quality"
    )
    decision = claim in ("lookup", "multi_hop_decision")
    case = dict(
        head=head,
        task=slug,
        family=task["family"],
        panel=bench.panel(task),
        dimensions=[d["id"] for d in task["dimensions"]],
        profile_sha256=hashlib.sha256(profile).hexdigest(),
        history_dependence=claim,
        surface="decision" if decision else "executable",
    )
    expanded = {
        "case_revision",
        "history_dependence",
        "each_removal",
        "negative_controls",
    }
    checks = [field for field in fields if field not in expanded]
    if not decision:
        checks.append("export_binding")
    checks.extend(f"removal_{i}" for i in range(1, len(marks) + 1))
    if omit_events:
        bench.require(decision, "event omissions require a decision claim")
        case["additional_control"] = "omit_event"
        checks.extend(f"omission_{i}" for i in range(1, len(marks) + 1))
    checks.extend(CONTROLS[claim])
    return dict(case=case, checks={k: dict(result="pending", ref="") for k in checks})


def packets(case, dest, *, verify):
    """One original, the authored replacements and optional whole-event omissions."""
    bench.require(case["surface"] == "decision", "use the decision claim for readers")
    ask, _, history, gold = read_case(case["head"], case["task"])
    marks = bench.evidence(gold)
    # Build one view at a time, including when emission order is randomized.
    count = 1 + len(marks)
    if case.get("additional_control") == "omit_event":
        count += len(marks)

    def view(index):
        if index == 0:
            return bench.reader_view(ask, history)
        if index <= len(marks):
            return bench.reader_view(ask, history, marks[index - 1])
        seq = marks[index - len(marks) - 1]["seq"]
        return bench.reader_view(ask, [r for r in history if r["seq"] != seq])

    key = dest / "key.json"
    if not verify:
        dest.mkdir(mode=0o700, parents=True, exist_ok=False)
        labels = [secrets.token_hex(12) for _ in range(count)]
        for label, index in sorted(zip(labels, range(count), strict=True)):
            bench.write(dest / f"{label}.json", view(index))
        bench.write(key, dict(case=case, labels=labels))
        return

    bench.require(
        not dest.is_symlink() and not key.is_symlink() and key.is_file(),
        "missing or linked packet key",
    )
    data = json.loads(key.read_bytes(), object_pairs_hook=bench.unique)
    bench.require(
        isinstance(data, dict)
        and set(data) == {"case", "labels"}
        and data["case"] == case,
        "packet revision changed",
    )
    labels = data["labels"]
    bench.require(
        isinstance(labels, list)
        and len(labels) == count
        and all(isinstance(x, str) and re.fullmatch(r"[0-9a-f]{24}", x) for x in labels)
        and len(set(labels)) == len(labels)
        and set(dest.iterdir()) == {key, *(dest / f"{x}.json" for x in labels)},
        "invalid packet inventory",
    )
    for index, label in enumerate(labels):
        path = dest / f"{label}.json"
        bench.require(
            not path.is_symlink()
            and path.is_file()
            and path.read_bytes() == bench.encoded(view(index)),
            "packet content changed",
        )


def inspect(expected, record):
    bench.require(
        isinstance(record, dict)
        and record.keys() == expected.keys()
        and record["case"] == expected["case"],
        "case, head, claim or profile changed",
    )
    checks = record["checks"]
    bench.require(
        isinstance(checks, dict) and checks.keys() == expected["checks"].keys(),
        "expected all review checks and claim controls",
    )
    gaps, failed = [], []
    for key, item in checks.items():
        bench.require(
            isinstance(item, dict) and item.keys() == {"result", "ref"}, "invalid check"
        )
        status, ref = item["result"], item["ref"]
        bench.require(
            status in ("pending", "supported", "limitation", "contradicted"),
            "invalid result",
        )
        bench.require(
            isinstance(ref, str)
            and (
                (status == "pending" and ref == "")
                or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}", ref)
            ),
            "use a local evidence ID",
        )
        if status == "contradicted":
            failed.append(key)
        elif status != "supported":
            gaps.append(key)
    return dict(case=record["case"], gaps=gaps, contradicted=failed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("head")
    parser.add_argument("slug")
    parser.add_argument("claim", choices=CONTROLS)
    parser.add_argument("--record", type=Path)
    parser.add_argument(
        "--packets",
        type=Path,
        help="create decision packets, or verify them with --record",
    )
    parser.add_argument(
        "--omit-events",
        action="store_true",
        help="also test each whole event missing, preserving other sequence IDs",
    )
    args = parser.parse_args()
    try:
        template = worksheet(
            args.head, args.slug, args.claim, omit_events=args.omit_events
        )
        if args.packets is not None:
            packets(template["case"], args.packets, verify=args.record is not None)
        if args.record is None:
            print(json.dumps(template, indent=2))
            return
        record = json.loads(
            args.record.read_text(encoding="utf-8"), object_pairs_hook=bench.unique
        )
        summary = inspect(template, record)
        print(json.dumps(summary))
        if summary["contradicted"]:
            raise SystemExit(1)
        if summary["gaps"]:
            raise SystemExit(3)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()

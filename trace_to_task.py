"""Offline trace-to-task compiler, commit miner, and external pack builder.

Uses only the Python standard library plus bench.py and private_pack.py.
No network, models, or modifications to existing repository tasks.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import bench
import private_pack

VALID_KINDS = {"request", "note", "tool_result", "handoff"}
PEM_BLOCK_RE = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----",
    re.DOTALL,
)
USER_PATH_RE = re.compile(
    r"(?i)(?:/(?:Users|home)/[^\s\"'`,;:\)\]]+|[a-z]:[\\/]Users[\\/][^\s\"'`,;:\)\]]+)"
)
URL_RE = re.compile(r"(?i)https?://[^\s\"'`,;\)\]]+")
EMAIL_RE = re.compile(r"\S+@\S+\.\w+")
KV_SECRET_RE = re.compile(
    r"(?i)\b(api[_-]?key|password|secret|token)(\s*[:=]\s*)\S+"
)
TOKEN_RE = re.compile(r"\b(?:ghp_|github_pat_|sk-)[A-Za-z0-9_-]{16,}")
REDACT_TOKEN = "[REDACTED]"
JSON_PREFIX_RE = re.compile(r'^\s*\{"([A-Za-z0-9_-]+)"\s*:')
DIRECTIVE_TAG_RE = re.compile(
    r"^\s*([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)(?:\s*:|\s+[a-z0-9_.-]+)"
)
CODE_LINE_PREFIXES = (
    "const ",
    "let ",
    "var ",
    "def ",
    "class ",
    "export ",
    "assert ",
    "import ",
    "from ",
)


def redact_text(text: str) -> str:
    """Deterministically scrub private patterns so bench.PRIVATE finds no match."""
    bench.require(isinstance(text, str), "expected text before redaction")
    cleaned = PEM_BLOCK_RE.sub(f"{REDACT_TOKEN}_KEY", text)
    cleaned = USER_PATH_RE.sub(f"{REDACT_TOKEN}_PATH", cleaned)
    cleaned = URL_RE.sub(f"{REDACT_TOKEN}_URL", cleaned)
    cleaned = KV_SECRET_RE.sub(rf"\1\2{REDACT_TOKEN}", cleaned)
    cleaned = TOKEN_RE.sub(REDACT_TOKEN, cleaned)
    cleaned = EMAIL_RE.sub(f"{REDACT_TOKEN}_EMAIL", cleaned)
    # Fail-closed final sweep against bench.PRIVATE verbatim.
    cleaned = bench.PRIVATE.sub(REDACT_TOKEN, cleaned)
    if bench.PRIVATE.search(cleaned):
        raise ValueError("redaction failed to clear bench.PRIVATE")
    return cleaned


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    return proc.stdout


def _matches_prefix(path: str, prefix: str) -> bool:
    clean = prefix.strip("/")
    return path == clean or path.startswith(clean + "/")


def mine_commits(
    repo: Path | str,
    *,
    limit: int = 20,
    impl_prefix: str = "loopx",
    test_prefix: str = "tests",
    max_impl_files: int = 4,
    max_test_files: int = 4,
    rev: str = "HEAD",
) -> list[dict]:
    """Find non-merge single-parent commits touching both impl and test trees.

    Returns public-safe records with repo-relative paths and Git SHAs only.
    """
    if limit <= 0:
        raise ValueError("limit must be positive")
    repo_path = Path(repo)
    raw = _git(
        repo_path,
        "log",
        "--no-merges",
        "--first-parent",
        "--format=%H%x1f%P",
        rev,
    )
    candidates: list[dict] = []
    for line in raw.splitlines():
        if not line.strip():
            continue
        parts = line.split("\x1f", 1)
        if len(parts) != 2:
            continue
        fix, parents_str = parts
        parents = parents_str.split()
        if len(parents) != 1:
            continue
        base = parents[0]
        diff_files = [
            f.strip()
            for f in _git(
                repo_path, "diff-tree", "--no-commit-id", "--name-only", "-r", fix
            ).splitlines()
            if f.strip()
        ]
        impl_paths = [p for p in diff_files if _matches_prefix(p, impl_prefix)]
        test_paths = [p for p in diff_files if _matches_prefix(p, test_prefix)]
        if (
            1 <= len(impl_paths) <= max_impl_files
            and 1 <= len(test_paths) <= max_test_files
        ):
            candidates.append(
                {
                    "fix": fix,
                    "base": base,
                    "impl_paths": impl_paths,
                    "test_paths": test_paths,
                    "diff_files": diff_files,
                }
            )
            if len(candidates) >= limit:
                break
    return candidates


def _diagnostics(task: dict, history: list[dict], gold: dict) -> dict:
    target = [e["seq"] for e in bench.evidence(gold)]
    ranked = bench.baseline(history, task)
    later_matches = ranked.index(gold["seq"])
    gap = len(history) - gold["seq"]
    session_order: dict[str, int] = {}
    for row in history:
        session_order.setdefault(row["session"], len(session_order) + 1)
    chain_tools_after = sum(
        r["kind"] == "tool_result" for r in history[max(target) :]
    )
    return {
        "panel": bench.panel(task),
        "events": len(history),
        "tools": sum(r["kind"] == "tool_result" for r in history),
        "sessions": len(session_order),
        "required": len(target),
        "gaps": [len(history) - i for i in target],
        "chain_windows": {
            str(k): min(target) > len(history) - k for k in (20, 100, 500, 1000)
        },
        "tail_20": gold["seq"] > len(history) - 20,
        "rank": later_matches + 1,
        "hit_at_5": bench.score(history, ranked[:5], gold),
        "chain_tools_after": chain_tools_after,
    }


def audit_anti_shortcut(
    task: dict,
    history: list[dict],
    gold: dict,
    *,
    min_native_events: int = 500,
    min_native_chars: int = 100_000,
    min_long_w5_ratio: float = 0.60,
    min_native_w5_ratio: float = 0.85,
    min_chain_tools_after: int = 50,
    require_hit_at_5_false: bool = True,
) -> dict:
    """Audit Long/Native scale, 5-gram diversity, and format/tag retrieval shortcuts."""
    diag = _diagnostics(task, history, gold)
    panel = diag["panel"]
    n = len(history)
    text_chars = sum(len(r["text"]) for r in history)
    w5 = bench.word_5grams(history)
    w5_distinct_ratio = (w5["distinct"] / w5["total"]) if w5["total"] else 0.0
    marks = [e["seq"] for e in bench.evidence(gold)]

    jp_counts: dict[str, int] = {}
    dir_counts: dict[str, int] = {}

    def _line_directives(text: str) -> set[str]:
        found: set[str] = set()
        for line in text.splitlines():
            stripped = line.lstrip()
            if not stripped or stripped.startswith(CODE_LINE_PREFIXES):
                continue
            m = DIRECTIVE_TAG_RE.match(line)
            if not m:
                continue
            tag = m.group(1)
            if len(tag) >= 6:
                found.add(tag)
        return found

    for row in history:
        m = JSON_PREFIX_RE.match(row["text"])
        if m:
            key = m.group(1)
            jp_counts[key] = jp_counts.get(key, 0) + 1
        for tag in _line_directives(row["text"]):
            dir_counts[tag] = dir_counts.get(tag, 0) + 1

    json_prefix_shortcuts: list[dict] = []
    directive_tag_shortcuts: list[dict] = []
    for seq in marks:
        txt = history[seq - 1]["text"]
        m = JSON_PREFIX_RE.match(txt)
        if m:
            key = m.group(1)
            cnt = jp_counts.get(key, 0)
            if cnt <= 25 and (n == 0 or cnt / n < 0.02):
                json_prefix_shortcuts.append({"seq": seq, "key": key, "count": cnt})
        for tag in sorted(_line_directives(txt)):
            cnt = dir_counts.get(tag, 0)
            if cnt <= 5 and (n == 0 or cnt / n < 0.02):
                directive_tag_shortcuts.append({"seq": seq, "tag": tag, "count": cnt})

    violations: list[str] = []
    if panel in {"long", "native"}:
        if diag["chain_windows"]["100"]:
            violations.append(
                f"{panel} panel violates chain_windows.100=false "
                f"(earliest mark seq={min(marks)}, events={n})"
            )
        if diag["tail_20"]:
            violations.append(f"{panel} panel leaks primary evidence in last 20 events")
        if diag["chain_tools_after"] < min_chain_tools_after:
            violations.append(
                f"{panel} chain_tools_after={diag['chain_tools_after']} < {min_chain_tools_after}"
            )
        if panel == "long" and w5_distinct_ratio < min_long_w5_ratio:
            violations.append(
                f"long word_5grams distinct ratio {w5_distinct_ratio:.3f} < {min_long_w5_ratio:.2f}"
            )
        if panel == "native":
            if n < min_native_events or text_chars < min_native_chars:
                violations.append(
                    f"native history below scale floor (events={n}, text_chars={text_chars})"
                )
            if w5_distinct_ratio < min_native_w5_ratio:
                violations.append(
                    f"native word_5grams distinct ratio {w5_distinct_ratio:.3f} < {min_native_w5_ratio:.2f}"
                )
        if require_hit_at_5_false and diag["hit_at_5"]:
            violations.append(f"{panel} literal baseline hit_at_5=true shortcut")
        if json_prefix_shortcuts:
            violations.append(
                f"{panel} rare JSON key-prefix shortcut: "
                + ", ".join(f"{s['key']}({s['count']})" for s in json_prefix_shortcuts[:3])
            )
        if directive_tag_shortcuts:
            violations.append(
                f"{panel} exclusive directive tag shortcut: "
                + ", ".join(f"{s['tag']}({s['count']})" for s in directive_tag_shortcuts[:3])
            )

    return {
        **diag,
        "text_chars": text_chars,
        "w5_distinct_ratio": round(w5_distinct_ratio, 4),
        "json_prefix_shortcuts": json_prefix_shortcuts,
        "directive_tag_shortcuts": directive_tag_shortcuts,
        "violations": violations,
        "passed": not violations,
    }


def audit_repo(
    tasks_dir: Path | str | None = None,
    *,
    panels: tuple[str, ...] = ("long", "native"),
) -> dict:
    """Run audit_anti_shortcut across all tasks in tasks_dir filtered by panels."""
    root = Path(tasks_dir) if tasks_dir is not None else bench.TASKS
    wanted = set(panels)
    results: list[dict] = []
    for folder in sorted(root.iterdir()):
        if not folder.is_dir():
            continue
        _, task, history, gold = bench.load(folder.name, root=root)
        if bench.panel(task) not in wanted:
            continue
        row = audit_anti_shortcut(task, history, gold)
        results.append({"task": folder.name, "family": task["family"], **row})
    passed = sum(1 for r in results if r["passed"])
    flagged = len(results) - passed
    return {
        "tasks_audited": len(results),
        "passed": passed,
        "flagged": flagged,
        "results": results,
    }


def _write_file_0644(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    os.chmod(path, 0o644)


def _label(value: object) -> str:
    bench.require(isinstance(value, str), "expected a string label")
    return value.strip()


def _normalize_history(raw_history: list[dict]) -> list[dict]:
    if not isinstance(raw_history, list) or not raw_history:
        raise ValueError("history must be a non-empty list")
    rows: list[dict] = []
    source_by_alias: dict[str, str] = {}
    for seq, item in enumerate(raw_history, 1):
        if not isinstance(item, dict):
            raise ValueError(f"history row {seq} must be an object")
        raw_session = item.get("session")
        bench.require(isinstance(raw_session, str), f"history row {seq} missing session")
        session = redact_text(raw_session).strip()
        kind = _label(item.get("kind"))
        text = redact_text(item.get("text", ""))
        if not session:
            raise ValueError(f"history row {seq} missing session")
        if source_by_alias.setdefault(session, raw_session) != raw_session:
            raise ValueError(
                f"history row {seq} has a session alias collision. Use distinct local aliases."
            )
        if kind not in VALID_KINDS:
            raise ValueError(f"history row {seq} invalid kind: {kind!r}")
        if not text.strip():
            raise ValueError(f"history row {seq} has empty text after redaction")
        rows.append({"seq": seq, "session": session, "kind": kind, "text": text})
    return rows


def _normalize_judgment(raw_evidence: list[dict]) -> dict:
    if not isinstance(raw_evidence, list) or not (1 <= len(raw_evidence) <= 5):
        raise ValueError("evidence must contain 1 to 5 items")
    primary = raw_evidence[0]
    for key in ("seq", "span", "control_text", "control_accept", "accept", "reject"):
        if key not in primary:
            raise ValueError(f"primary evidence missing {key}")
    gold: dict = {
        "seq": primary["seq"],
        "span": redact_text(primary["span"]),
        "accept": redact_text(primary["accept"]).strip(),
        "reject": redact_text(primary["reject"]).strip(),
        "control_text": redact_text(primary["control_text"]),
        "control_accept": redact_text(primary["control_accept"]).strip(),
    }
    if len(raw_evidence) > 1:
        links = []
        for idx, item in enumerate(raw_evidence[1:], 1):
            for key in ("seq", "span", "control_text", "control_accept"):
                if key not in item:
                    raise ValueError(f"evidence link {idx} missing {key}")
            links.append(
                {
                    "seq": item["seq"],
                    "span": redact_text(item["span"]),
                    "control_text": redact_text(item["control_text"]),
                    "control_accept": redact_text(item["control_accept"]).strip(),
                }
            )
        gold["links"] = links
    return gold


def _normalize_task(spec: dict, cutoff: int) -> dict:
    dimensions = []
    for item in spec["dimensions"]:
        dimensions.append(
            {
                "id": _label(item["id"]),
                "criterion": redact_text(item["criterion"]).strip(),
            }
        )
    task: dict = {
        "family": _label(spec["family"]),
        "query": redact_text(spec["query"]).strip(),
        "cutoff": cutoff,
        "dimensions": dimensions,
    }
    if "trajectory" in spec and spec["trajectory"] is not None:
        raw_t = spec["trajectory"]
        bench.require(isinstance(raw_t, dict), "trajectory must be an object")
        trail: dict = {
            "panel": _label(raw_t["panel"]),
            "preserved": redact_text(raw_t["preserved"]).strip(),
            "changes": redact_text(raw_t["changes"]).strip(),
            "competing_seq": raw_t["competing_seq"],
            "reversal": redact_text(raw_t["reversal"]).strip(),
        }
        if trail["panel"] == "native":
            trail["redistribution"] = _label(raw_t.get("redistribution"))
            trail["redaction"] = redact_text(raw_t.get("redaction", "")).strip()
        task["trajectory"] = trail
    return task


def compile_spec(
    specs: dict | list[dict],
    out_root: Path | str,
    *,
    enforce_long_gap_100: bool = True,
    enforce_anti_shortcut: bool = True,
) -> dict:
    """Compile one or more task specs into bench-validated 4-file directories."""
    items = [specs] if isinstance(specs, dict) else list(specs)
    root = Path(out_root)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    accepted: list[dict] = []
    rejected: list[dict] = []

    for spec in items:
        slug = ""
        folder = None
        created = False
        try:
            if not isinstance(spec, dict):
                raise ValueError("task spec must be a JSON object")
            for key in ("slug", "family", "instruction", "query", "dimensions", "history", "evidence"):
                if key not in spec:
                    raise ValueError(f"missing spec field: {key}")
            slug = _label(spec["slug"])
            bench.require(
                bench.NAME.fullmatch(slug) and len(slug) <= 64,
                "use a lowercase slug with hyphens",
            )
            folder = root / slug
            if folder.exists():
                raise ValueError(f"output task directory already exists: {slug}")
            history = _normalize_history(spec["history"])
            task = _normalize_task(spec, len(history))
            gold = _normalize_judgment(spec["evidence"])
            instruction = redact_text(spec["instruction"]).strip()

            folder.mkdir(mode=0o755, parents=False, exist_ok=False)
            created = True
            _write_file_0644(folder / "instruction.md", instruction + "\n")
            _write_file_0644(
                folder / "task.json",
                json.dumps(task, indent=2, ensure_ascii=False) + "\n",
            )
            _write_file_0644(
                folder / "history.jsonl",
                "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in history),
            )
            _write_file_0644(
                folder / "judgment.json",
                json.dumps(gold, indent=2, ensure_ascii=False) + "\n",
            )

            _, loaded_task, loaded_history, loaded_gold = bench.load(slug, root=root)
            target = [e["seq"] for e in bench.evidence(loaded_gold)]
            bench.require(
                bench.score(loaded_history, target, loaded_gold)
                and not bench.score(loaded_history, [], loaded_gold),
                "reference or empty retrieval failed",
            )
            ranked = bench.baseline(loaded_history, loaded_task)
            for link in bench.evidence(loaded_gold):
                other = bench.removed(loaded_history, link)
                bench.require(
                    not bench.score(other, target, loaded_gold),
                    "removal still passes",
                )
                bench.require(
                    ranked == bench.baseline(other, loaded_task),
                    "removal changed literal matches",
                )

            audit = audit_anti_shortcut(loaded_task, loaded_history, loaded_gold)
            if enforce_long_gap_100 and audit["panel"] in {"long", "native"}:
                if audit["chain_windows"]["100"]:
                    raise ValueError(
                        f"{audit['panel']} panel violates chain_windows.100=false "
                        f"(earliest mark seq={min(target)}, events={len(loaded_history)})"
                    )
                if audit["tail_20"]:
                    raise ValueError(
                        f"{audit['panel']} panel leaks primary evidence in last 20 events"
                    )
            if enforce_anti_shortcut and audit["panel"] in {"long", "native"} and audit["violations"]:
                raise ValueError("; ".join(audit["violations"]))
            accepted.append({"slug": slug, "family": loaded_task["family"], **audit})
        except Exception as exc:
            if created and folder is not None and folder.exists():
                shutil.rmtree(folder)
            rejected.append({"slug": slug or "<unknown>", "reason": str(exc)})

    return {"accepted": accepted, "rejected": rejected}


def build_pack(
    tasks_dir: Path | str,
    groups_path: Path | str,
    out_dir: Path | str,
) -> dict:
    """Build a data-only external pack and verify it with private_pack.verify()."""
    src_tasks = Path(tasks_dir)
    src_groups = Path(groups_path)
    dest = Path(out_dir)
    if dest.resolve().is_relative_to(bench.ROOT):
        raise ValueError("external pack must be outside repository root")
    if dest.exists() or dest.is_symlink():
        raise ValueError(f"pack destination already exists: {dest}")
    for parent in (src_tasks.resolve().parent, src_groups.resolve().parent):
        lineage = parent / "lineage.json"
        if lineage.exists() or lineage.is_symlink():
            raise ValueError("refusing to drop lineage.json")
    if dest.resolve().is_relative_to(src_tasks.resolve()):
        raise ValueError("pack destination inside input tasks")

    assignment = json.loads(
        src_groups.read_text(encoding="utf-8"), object_pairs_hook=bench.unique
    )
    dest.mkdir(mode=0o700, parents=True, exist_ok=False)
    try:
        dest_tasks = dest / "tasks"
        dest_tasks.mkdir(mode=0o700, parents=False, exist_ok=False)
        _write_file_0644(
            dest / "groups.json",
            json.dumps(assignment, indent=2, ensure_ascii=False) + "\n",
        )

        for folder in sorted(src_tasks.iterdir()):
            if not folder.is_dir():
                continue
            if folder.is_symlink():
                raise ValueError(f"symlink task directory refused: {folder.name}")
            target_folder = dest_tasks / folder.name
            target_folder.mkdir(mode=0o700, parents=False, exist_ok=False)
            for name in sorted(bench.FILES):
                src_file = folder / name
                if src_file.is_symlink() or not src_file.is_file():
                    raise ValueError(f"missing or invalid task file: {folder.name}/{name}")
                dst_file = target_folder / name
                shutil.copyfile(src_file, dst_file)
                os.chmod(dst_file, 0o644)

        rows, digest = private_pack.verify(dest)
    except BaseException:
        shutil.rmtree(dest)
        raise
    stages: dict[str, int] = {}
    for row in rows:
        stages[row["stage"]] = stages.get(row["stage"], 0) + 1
    return {
        "rows": rows,
        "sha256": digest,
        "tasks": len(rows),
        "families": len({r["family"] for r in rows}),
        "stages": stages,
    }


def _cmd_mine_commits(args: argparse.Namespace) -> int:
    results = mine_commits(
        args.repo,
        limit=args.limit,
        impl_prefix=args.impl_prefix,
        test_prefix=args.test_prefix,
        max_impl_files=args.max_impl_files,
        max_test_files=args.max_test_files,
        rev=args.rev,
    )
    print(json.dumps(results, indent=2, ensure_ascii=False))
    return 0


def _cmd_compile(args: argparse.Namespace) -> int:
    raw = json.loads(Path(args.spec).read_text(encoding="utf-8"), object_pairs_hook=bench.unique)
    report = compile_spec(
        raw,
        args.out,
        enforce_long_gap_100=not args.allow_short_long_gap,
        enforce_anti_shortcut=not args.allow_shortcut_warnings,
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 1 if report["rejected"] and not report["accepted"] else 0


def _cmd_audit_repo(args: argparse.Namespace) -> int:
    panels = tuple(p.strip() for p in args.panel.split(",") if p.strip())
    report = audit_repo(args.tasks_dir, panels=panels)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


def _cmd_pack(args: argparse.Namespace) -> int:
    report = build_pack(
        args.tasks, args.groups, args.out
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    mine = sub.add_parser(
        "mine-commits", help="Mine single-parent impl+test commits from a Git repo"
    )
    mine.add_argument("--repo", required=True)
    mine.add_argument("--rev", default="HEAD")
    mine.add_argument("--limit", type=int, default=20)
    mine.add_argument("--impl-prefix", default="loopx")
    mine.add_argument("--test-prefix", default="tests")
    mine.add_argument("--max-impl-files", type=int, default=4)
    mine.add_argument("--max-test-files", type=int, default=4)
    mine.set_defaults(func=_cmd_mine_commits)

    comp = sub.add_parser(
        "compile", help="Compile JSON task spec(s) into bench-validated directories"
    )
    comp.add_argument("--spec", required=True)
    comp.add_argument("--out", required=True)
    comp.add_argument("--allow-short-long-gap", action="store_true")
    comp.add_argument("--allow-shortcut-warnings", action="store_true")
    comp.set_defaults(func=_cmd_compile)

    audit = sub.add_parser(
        "audit-repo",
        help="Audit Long/Native tasks for scale, diversity, and shortcut risks",
    )
    audit.add_argument("--tasks-dir", default=None)
    audit.add_argument("--panel", default="long,native")
    audit.set_defaults(func=_cmd_audit_repo)

    pack = sub.add_parser(
        "pack", help="Build and verify a data-only external operator pack"
    )
    pack.add_argument("--tasks", required=True)
    pack.add_argument("--groups", required=True)
    pack.add_argument("--out", required=True)
    pack.set_defaults(func=_cmd_pack)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())

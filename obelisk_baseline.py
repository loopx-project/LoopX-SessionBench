"""Optional process adapter for a trusted Obelisk CLI. Only use synthetic tasks."""

import json
import os
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

HIT_LIMIT = 5


def project(home, history, *, event_roles=False):
    sessions = home / ".codex/sessions"
    paths, messages, counts = {}, {}, {}
    for row in history:
        label = row["session"]
        instant = datetime(2025, 1, 1, tzinfo=timezone.utc) + timedelta(
            seconds=row["seq"]
        )
        ts = instant.isoformat(timespec="milliseconds").replace("+00:00", "Z")
        if label not in paths:
            uid = str(UUID(int=len(paths) + 1, version=4))
            sid = "codex:" + uid
            folder = sessions / instant.strftime("%Y/%m/%d")
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"rollout-{instant:%Y-%m-%dT%H-%M-%S}-{uid}.jsonl"
            meta = dict(
                timestamp=ts,
                type="session_meta",
                payload=dict(id=uid, timestamp=ts, cwd="/synthetic"),
            )
            path.write_text(json.dumps(meta) + "\n", encoding="utf-8")
            paths[label] = (sid, path)
            counts[sid] = 0
        sid, path = paths[label]
        counts[sid] += 1
        text = row["text"]
        role = "user"
        if event_roles:
            kind = row["kind"]
            role = {"request": "user", "note": "assistant", "handoff": "assistant",
                    "tool_result": "tool"}[kind]
            text = f"[{kind}] {text}"
        content_type = "output_text" if role == "assistant" else "input_text"
        payload = dict(
            type="message", role=role, content=[dict(type=content_type, text=text)]
        )
        with path.open("a", encoding="utf-8") as out:
            print(
                json.dumps(dict(timestamp=ts, type="response_item", payload=payload)),
                file=out,
            )
        messages[f"{sid}:{counts[sid] + 1:06}"] = (sid, text, row["seq"])
    return counts, messages


def validate_inventory(counts, index):
    if (
        len(index) != len(counts)
        or {s["id"]: s["message_count"] for s in index} != counts
    ):
        raise ValueError("Obelisk session inventory differs from projection")


def map_hits(counts, messages, index, hits):
    validate_inventory(counts, index)
    if not isinstance(hits, list) or len(hits) > HIT_LIMIT:
        raise ValueError("invalid Obelisk search page")
    result = []
    for hit in hits:
        msg = hit["message"]
        sid, text, seq = messages[msg["uuid"]]
        if sid != hit["session"]["id"] or msg["text"] != text:
            raise ValueError("Obelisk returned a mismatched event")
        if seq in result:
            raise ValueError("Obelisk returned a duplicate event")
        result.append(seq)
    return result


def search(cli, history, query):
    return search_many(cli, history, [query])[0]


def search_many(cli, history, queries):
    """Build once per frozen history and preserve query order, including repeats."""
    queries = list(queries)
    if not queries:
        return []
    if any(query.startswith("-") for query in queries):
        raise ValueError("Obelisk adapter requires a query without a leading dash")
    binary = cli.resolve(strict=True)
    with TemporaryDirectory() as tmp:
        home = Path(tmp).resolve()
        env = dict(
            HOME=str(home),
            CODEX_HOME=str(home / ".codex"),
            OBELISK_HOME=str(home / ".obelisk"),
            PATH=os.environ["PATH"],
        )

        def run(*args):
            try:
                return subprocess.run(
                    [binary, *args],
                    cwd=home,
                    env=env,
                    check=True,
                    capture_output=True,
                    timeout=90,
                    encoding="utf-8",
                ).stdout.strip()
            except subprocess.SubprocessError:
                raise ValueError(f"Obelisk failed at {args[0]}") from None

        if run("--version") != "0.5.0":
            raise ValueError("expected Obelisk CLI 0.5.0")
        counts, messages = project(home, history)
        (home / "inventory.js").write_text(
            "return sessions({limit:1000})", encoding="utf-8"
        )
        try:
            if json.loads(run("--build"))["ok"] is not True:
                raise ValueError("Obelisk build failed")
            index = json.loads(run("--query", "inventory.js"))
            results = []
            for query in queries:
                output = run(
                    "--search", query, "--limit", str(HIT_LIMIT), "--context-limit", "0"
                )
                hits = json.loads(output)
                results.append(map_hits(counts, messages, index, hits))
            return results
        except (KeyError, TypeError, IndexError):
            raise ValueError("unexpected Obelisk response or unknown event") from None

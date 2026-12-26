"""Offline capability check. Never score these modified public histories."""

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
from tempfile import TemporaryDirectory
import unittest

import native


def fixture(task):
    """Change only the dispatch record between two otherwise identical views."""
    history = list(
        map(json.loads, (task / "environment/history.jsonl").read_text().splitlines())
    )
    if len(history) < 100 or history[0]["session"] == history[-1]["session"]:
        raise ValueError("choose a public export spanning multiple sessions")
    digest = native.view_digest(task)

    def label(role, i=0):
        return role + hashlib.sha256(f"{digest}:{role}:{i}".encode()).hexdigest()[:12]

    ticket = label("ticket")
    routes = [label("build", i) for i in range(2)]
    receipts = [label("proof", i) for i in range(2)]
    for i, (route, proof) in enumerate(zip(routes, receipts)):
        history[1 + i * (len(history) // 3)]["text"] = f"{route} cleared {proof}"
    for route, proof in zip(routes, receipts):
        history[-1]["text"] = f"{ticket} selects {route}"
        yield ticket, proof, "".join(json.dumps(row) + "\n" for row in history)


@contextmanager
def overlay(base, history):
    """Give file readers and projected providers the very same public input."""
    if not re.fullmatch("[0-9a-f]{12}", base.name):
        raise ValueError("expected a public Docker view")
    with TemporaryDirectory() as tmp:
        task = Path(tmp) / ("probe-" + secrets.token_hex(8))
        env = task / "environment"
        env.mkdir(parents=True)
        (env / "history.jsonl").write_text(history)
        (env / "history.jsonl").chmod(0o644)
        (env / "paths.json").write_text("[]")
        (task / "instruction.md").write_text("Check the release dispatch.")
        (env / "Dockerfile").write_text(
            f"FROM sessionbench-local:{base.name}\nCOPY history.jsonl /input/history.jsonl\n"
        )
        tag = "sessionbench-local:" + task.name
        native.docker("image", "inspect", "sessionbench-local:" + base.name)
        native.docker("build", "--network=none", "--pull=false", "-t", tag, str(env))
        try:
            yield task
        finally:
            native.docker("image", "rm", tag)


def lookup(arm, term):
    if not re.fullmatch("(?:ticket|build)[0-9a-f]{12}", term):
        raise ValueError("unexpected lookup key")
    if arm == "sess":
        return (
            "sess '" + json.dumps(dict(operation="search", query=term, limit=10)) + "'"
        )
    if arm == "obelisk":
        return f"obelisk --search {term} --limit 10 --context-limit 0"
    if arm in ("free", "state"):
        return f"grep -F {term} /input/history.jsonl"
    return f"recall {term}"


def linked_proofs(route, text):
    # A broad search may return the other build too. Only count a bound proof.
    return set(
        re.findall(rf"\b{re.escape(route)} cleared (proof[0-9a-f]{{12}})\b", text)
    )


def follow(task, ticket, arm, source=None):
    """Choose the second command using only text returned by the first."""
    replies = []
    route = None

    def receive():
        nonlocal route
        if len(replies) == 1:
            return "wc -c </input/history.jsonl; command -v sess obelisk recall || true"
        if len(replies) == 2:
            return lookup(arm, ticket)
        if len(replies) == 3:
            hits = set(
                re.findall(
                    rf"\b{ticket} selects (build[0-9a-f]{{12}})\b", replies[2]["output"]
                )
            )
            if len(hits) == 1:
                route = hits.pop()
                return lookup(arm, route)
        return None

    row = native.run(task, arm, source, receive, replies.append)
    observations = (
        [linked_proofs(route, reply["output"]) for reply in replies[2:]]
        if route
        else []
    )
    return row, replies, observations


def probe_module(base, module):
    """A non-scoring diagnostic for modules accepting a bare search term."""
    for ticket, expected, history in fixture(base):
        with overlay(base, history) as task:
            row, replies, observed = follow(task, ticket, "candidate", module)
            yield dict(
                view=row["view"],
                module=row["sha256"],
                interface_ok=row["interface_ok"],
                calls=row["tool_calls"],
                errors=row["tool_errors"],
                timed_out=row["timed_out"],
                seconds=row["seconds"],
                clipped=any(m["truncated"] for m in replies[2:]),
                selected_proof=[hits == {expected} for hits in observed],
            )


class Access(unittest.TestCase):
    def test_join_by_selected_build(self):
        a = "build000000000001 cleared proof000000000011"
        b = "build000000000002 cleared proof000000000022"
        route = "build000000000002"
        self.assertEqual(linked_proofs(route, a), set())
        self.assertEqual(linked_proofs(route, a + "\n" + b), {"proof000000000022"})
        self.assertEqual(
            len(linked_proofs(route, b + "\n" + b.replace("022", "033"))), 2
        )

    def test_reject_untrusted_lookup(self):
        for term in ("build", "build0123456789ab more", "ticket0123456789ab\n"):
            with self.assertRaises(ValueError):
                lookup("sess", term)

    @unittest.skipUnless(
        os.getenv("SESSIONBENCH_NATIVE_TASK"), "requires public Docker export"
    )
    def test_result_driven_lookup(self):
        base = Path(os.environ["SESSIONBENCH_NATIVE_TASK"])
        arms = {
            "sess": Path(os.environ["SESSIONBENCH_LOOPX"]),
            "obelisk": Path(os.environ["SESSIONBENCH_OBELISK_PACKAGE"]),
            "bm25": None,
            "free": None,
            "state": None,
        }
        outcomes = set()
        for ticket, expected, history in fixture(base):
            outcomes.add(expected)
            with overlay(base, history) as task:
                for arm, source in arms.items():
                    with self.subTest(arm=arm, view=len(outcomes)):
                        row, replies, observed = follow(task, ticket, arm, source)
                        self.assertTrue(row["invalid"])
                        raw, *tools = replies[1]["output"].splitlines()
                        self.assertEqual(int(raw) > 0, arm == "free")
                        self.assertEqual(
                            [Path(t).name for t in tools],
                            {
                                "sess": ["sess"],
                                "obelisk": ["obelisk"],
                                "bm25": ["recall"],
                            }.get(arm, []),
                        )
                        self.assertFalse(row["timed_out"])
                        if arm == "state":
                            self.assertEqual(row["calls"], 2)
                            self.assertEqual(replies[2]["code"], 1)
                            self.assertEqual(replies[2]["output"], "")
                            self.assertFalse(observed)
                        else:
                            self.assertEqual(
                                [m["code"] for m in replies[1:]], [0, 0, 0]
                            )
                            self.assertEqual(row["calls"], 3)
                            self.assertNotIn(expected, replies[2]["output"])
                            self.assertEqual(observed, [set(), {expected}])
                # Unscored provider readiness probes are never solver use.
                unused = native.run(task, "bm25", None, lambda: None, lambda _: None)
                self.assertTrue(unused["interface_ok"])
                self.assertEqual((unused["calls"], unused["tool_calls"]), (0, 0))
                self.assertTrue(unused["invalid"])
        self.assertEqual(len(outcomes), 2)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", type=Path)
    parser.add_argument("module", type=Path)
    args = parser.parse_args()
    print(json.dumps(list(probe_module(args.task, args.module)), indent=2))

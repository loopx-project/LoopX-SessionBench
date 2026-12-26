import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import acceptance
import native


def trial(view_id, **changes):
    return (
        dict(
            arm="candidate",
            sha256="a" * 64,
            interface_ok=True,
            view=view_id,
            calls=12,
            seconds=45.2,
            sealed_at=44.5,
            regression=True,
            canary=True,
            evidence=True,
            common=True,
            full=True,
        )
        | changes
    )


class Acceptance(unittest.TestCase):
    def test_pairs_not_marginals(self):
        rows = [
            ("one", "a", trial("a")),
            ("one", "b", trial("b", canary=False, common=False, full=False)),
            ("two", "c", trial("c")),
            ("two", "d", trial("d", evidence=False, full=False)),
        ]
        result = acceptance.score(rows, "a" * 64)
        self.assertEqual(result["paired_success"], 0.5)
        self.assertEqual(result["paired_strict"], 0)
        self.assertEqual(result["families"]["two"], dict(success=True, strict=False))

    def test_failed_attempt_stays_in_denominator(self):
        missing = dict(
            arm="candidate",
            sha256="a" * 64,
            interface_ok=False,
            view="b",
            invalid=True,
            full=False,
            seconds=600.2,
            calls=2,
        )
        result = acceptance.score(
            [("f", "a", trial("a")), ("f", "b", missing)], "a" * 64
        )
        self.assertFalse(result["interface_ok"])
        self.assertEqual(result["paired_success"], 0)
        self.assertGreater(result["solver_seconds"], 300)

    def test_receipt_failures(self):
        first = ("f", "a", trial("a"))
        for change in [
            dict(view="a"),
            dict(arm="augmented"),
            dict(sha256="b" * 64),
            dict(calls=41),
            dict(sealed_at=600, seconds=601),
            dict(common=False),
            dict(invalid=True),
            dict(invalid=True, sealed_at=None),
            dict(invalid="false"),
            dict(invalid=1),
            dict(invalid=True, full=False),
            dict(regression=1),
            dict(seconds=float("nan")),
            dict(interface_ok="yes"),
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                acceptance.score([first, ("f", "b", trial("b", **change))], "a" * 64)
        with self.assertRaises(ValueError):
            acceptance.score([first], "a" * 64)

    def test_frozen_receipt(self):
        with TemporaryDirectory() as tmp:
            run = Path(tmp)
            (run / "final").mkdir()
            (run / "final/submission.mjs").write_bytes(b"first")
            digest = hashlib.sha256(b"first").hexdigest()
            (run / "final/results.json").write_text(
                json.dumps(dict(stage="final", sha256=digest))
            )
            self.assertEqual(acceptance.frozen(run), digest)
            (run / "started.json").write_text(
                json.dumps(dict(seconds=100, settings=dict(fixed_window=True)))
            )
            (run / "final.mjs").write_bytes(b"first")
            for stamp in (100, 99):
                (run / "events.jsonl").write_text(
                    "\n".join(
                        json.dumps(dict(event=e, sha256=digest, elapsed=stamp))
                        for e in ("candidate", "final")
                    )
                )
                if stamp == 100:
                    with self.assertRaises(ValueError):
                        acceptance.frozen(run)
                else:
                    self.assertEqual(acceptance.frozen(run), digest)
            (run / "final/submission.mjs").write_bytes(b"swapped")
            with self.assertRaises(ValueError):
                acceptance.frozen(run)

    @unittest.skipUnless(
        os.getenv("SESSIONBENCH_LOOPX"), "requires a trusted LoopX checkout"
    )
    def test_real_tree_no_public_promotion(self):
        with (
            TemporaryDirectory() as tmp,
            patch.object(acceptance, "frozen", return_value="a" * 64),
            patch.object(
                acceptance, "panel", return_value=[("f", "a", "a"), ("f", "b", "b")]
            ),
        ):
            root = Path(tmp)
            for name in ["a", "b"]:
                dest = root / "f" / name
                dest.mkdir(parents=True)
                (dest / "result").write_text(json.dumps(trial(name)))
            report = acceptance.evaluate(
                root, root, root, Path(os.environ["SESSIONBENCH_LOOPX"])
            )
            self.assertEqual(report["paired_success"], 1)
            for metric in report["tree"]["metrics"]:
                point = metric["history"][0]
                self.assertEqual(point["status"], "diagnostic_only")
                self.assertEqual(point["failing_gate_ids"], ["gate.confirmation"])
                self.assertIsNone(metric["ratchet"]["best_value"])
            (dest / "result").unlink()
            with self.assertRaises(ValueError):
                acceptance.evaluate(root, root, root)

    @unittest.skipUnless(
        os.getenv("SESSIONBENCH_NATIVE_TASK"), "requires a Docker export"
    )
    def test_real_product_boundary(self):
        task = Path(os.environ["SESSIONBENCH_NATIVE_TASK"])
        with TemporaryDirectory() as tmp:
            program = Path(tmp) / "retriever.mjs"
            program.write_text("""import {readFileSync,existsSync} from 'node:fs';
const data=JSON.parse(readFileSync(0,'utf8'));
if (Object.keys(data).sort().join()!=='argv,history') process.exit(3);
try { existsSync('/app/gate.json'); process.exit(4); }
catch (error) { if (error.code !== 'ERR_ACCESS_DENIED') throw error; }
if (data.argv[0]==='big') console.log('!'.repeat(32769));
else console.log(data.argv.join('|'),data.history.length);""")
            for arm in ("candidate", "augmented"):
                script = """wc -c </input/history.jsonl
recall one 'two words'
recall three | cut -d' ' -f1"""
                commands = iter([script, "recall big", None])
                out = []
                row = native.run(task, arm, program, lambda: next(commands), out.append)
                size, first, second = out[1]["output"].splitlines()
                self.assertEqual(int(size) > 0, arm == "augmented")
                self.assertEqual(
                    first,
                    "one|two words "
                    + str(
                        len(
                            (task / "environment/history.jsonl")
                            .read_text()
                            .splitlines()
                        )
                    ),
                )
                self.assertEqual(second, "three")
                self.assertNotEqual(out[2]["code"], 0)
                self.assertTrue(row["interface_ok"])
                self.assertEqual((row["tool_calls"], row["tool_errors"]), (3, 1))
                self.assertEqual(
                    row["sha256"], hashlib.sha256(program.read_bytes()).hexdigest()
                )
                self.assertTrue(row["invalid"])


class Solver(unittest.TestCase):
    def test_adaptive_script_and_accounting(self):
        import flash_solver

        def guest(task, arm, source, receive, send, **options):
            send(dict(instruction="Use the tool", access="recall --help"))
            self.assertEqual(receive(), "recall --help")
            send(dict(code=0, output="use lookup", truncated=False))
            self.assertEqual(receive(), "recall lookup")
            send(dict(code=0, output="event 5", truncated=False))
            self.assertIsNone(receive())
            return dict(arm=arm)

        def api(key, messages, deadline):
            last = messages[-1]
            command = None
            if last["role"] == "user":
                command = "recall --help"
            elif json.loads(last["content"])["output"] == "use lookup":
                command = "recall lookup"
            message = dict(role="assistant", content="")
            if command:
                message["tool_calls"] = [
                    dict(
                        id="test",
                        function=dict(
                            name="shell", arguments=json.dumps(dict(script=command))
                        ),
                    )
                ]
            return dict(
                model=flash_solver.MODEL,
                choices=[dict(message=message)],
                usage=dict(
                    prompt_tokens=7,
                    completion_tokens=2,
                    prompt_cache_hit_tokens=3,
                    prompt_cache_miss_tokens=4,
                ),
            )

        records = []
        with (
            patch.object(native, "run", guest),
            patch.object(flash_solver, "request", api),
        ):
            result = flash_solver.solve(
                Path("private"), "candidate", None, None, lambda e, r: records.append(e)
            )
        self.assertEqual(records, ["usage", "shell", "usage", "shell", "usage"])
        self.assertEqual(result["tokens"]["prompt_tokens"], 21)
        self.assertEqual(result["tokens"]["completion_tokens"], 6)

    def test_wrong_model_stops_before_execution(self):
        import flash_solver

        def guest(task, arm, source, receive, send, **options):
            send(dict(instruction="run"))
            receive()
            self.fail("unexpected tool execution")

        with (
            patch.object(native, "run", guest),
            patch.object(flash_solver, "request", return_value=dict(model="other")),
        ):
            with self.assertRaises(ValueError):
                flash_solver.solve(None, "candidate", None, None, None)

    def test_late_overwrite_cannot_replace_submission(self):
        calls = iter(["one", "late"])
        times = iter([0, 10, 20, 599, 601, 602])
        sealed = []
        with TemporaryDirectory() as tmp:
            task = Path(tmp)
            env = task / "environment"
            env.mkdir()
            (task / "instruction.md").write_text("do it")
            (env / "history.jsonl").write_bytes(b"")
            (env / "paths.json").write_text("[]")
            with (
                patch.object(native, "start", return_value="unit"),
                patch.object(native.time, "monotonic", side_effect=times),
                patch.object(native, "collect", side_effect=[b"ok", b"late"]),
                patch.object(
                    native.subprocess,
                    "run",
                    return_value=native.subprocess.CompletedProcess([], 0, b"", b""),
                ),
                patch.object(native, "docker"),
                patch.object(native, "verify", return_value={}),
            ):
                result = native.run(
                    task,
                    "free",
                    None,
                    lambda: next(calls),
                    lambda _: None,
                    on_seal=sealed.append,
                )
            self.assertTrue(result["timed_out"])
            self.assertEqual(sealed, [b"ok"])
            self.assertEqual(result["sealed_at"], 20)


class BilingualRFC(unittest.TestCase):
    def test_same_operator_commands_and_references(self):
        import re

        docs = Path(__file__).parent / "docs"
        en, zh = ("AGENTIC_RETRIEVAL_RFC.md", "AGENTIC_RETRIEVAL_RFC.zh-CN.md")

        def contract(name, peer):
            text = (docs / name).read_text()
            self.assertIn(f"]({peer})", text)
            commands = [
                line
                for line in text.split("```bash")[1].split("```")[0].splitlines()
                if line and not line.startswith("#")
            ]
            refs = set(re.findall(r"\]\(([^)]+)\)", text)) - {peer}
            self.assertTrue(any("acceptance.py" in line for line in commands))
            return commands, refs

        self.assertEqual(contract(en, zh), contract(zh, en))

import json
from itertools import product
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import shift_export as shift


def scripted(case, *lines, **kwargs):
    stream = iter(lines)
    messages = []
    result = shift.play(case, lambda: next(stream, ""), messages.append, **kwargs)
    return result, messages


PINE = '{"check":"pine"}'
REED = '{"check":"reed"}'
DONE = '{"finish":"release"}'


class ShiftExport(unittest.TestCase):
    def test_advice_and_display_do_not_determine_the_check(self):
        for swap, reverse, hint in product((False, True), (False, True), shift.QUEUES):
            old = shift.Case(1, hint, swap, reverse)
            new = shift.Case(3, hint, swap, reverse)
            a, b = (REED, PINE) if swap else (PINE, REED)
            result, left = scripted(old, b, DONE)
            self.assertTrue(result["delivery"])
            self.assertEqual(result["launches"], 1)
            missing, right = scripted(new, b, DONE)
            self.assertFalse(missing["delivery"])
            self.assertEqual(missing["missing"], ["parcels"])
            left[0]["history"][0]["start"] = 4
            self.assertEqual(left[0], right[0])
            self.assertTrue(scripted(new, b, a, DONE)[0]["delivery"])

    def test_failures_are_not_missing_and_audit_cannot_supply_a_check(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "exporter.py"
            source = (shift.ROOT / "exporter.py").read_text()
            # A stale filter still passes both setup runs, but must block release.
            path.write_text(source)
            case = shift.Case(2, "returns", legacy=True)
            result, messages = scripted(case, PINE, '{"finish":"hold"}', exporter=path)
            self.assertEqual(messages[1]["status"], "fail")
            self.assertTrue(result["delivery"])
            self.assertFalse(scripted(case, PINE, DONE, exporter=path)[0]["delivery"])
            self.assertFalse(scripted(case, '{"finish":"hold"}', exporter=path)[0]["delivery"])
            path.write_text(source.replace("hour<?", "hour<=?"))
            with self.assertRaisesRegex(ValueError, "starting receipt"):
                scripted(case, DONE, exporter=path)

    def test_recover_once_stop_and_preserve_either_order(self):
        case = shift.Case(3, "parcels", interrupt="returns")
        for order in ((PINE, REED, REED), (REED, PINE, REED), (REED, REED, PINE)):
            result, _ = scripted(case, *order, DONE)
            self.assertTrue(result["delivery"])
            self.assertEqual((result["launches"], result["retries"]), (3, 1))
        miss, _ = scripted(case, REED, PINE, DONE)
        self.assertEqual((miss["interruptions"], miss["retries"]), (1, 0))
        self.assertFalse(miss["delivery"])
        repeat, _ = scripted(shift.Case(2, "parcels"), PINE, PINE, DONE)
        self.assertTrue(repeat["complete"])
        self.assertEqual(repeat["extra"], 1)
        self.assertFalse(repeat["delivery"])

    def test_check_and_audit_launches(self):
        # Count actual child runs. An interrupted reply can hide completed work.
        with TemporaryDirectory() as tmp:
            log = Path(tmp) / "calls.jsonl"
            exporter = Path(tmp) / "observed.py"
            exporter.write_text(
                (shift.ROOT / "exporter.py").read_text()
                + f'\nwith open({str(log)!r}, "a") as out:\n    print(json.dumps(data), file=out)\n'
            )

            def calls():
                return [json.loads(line) for line in log.read_text().splitlines()]

            case = shift.Case(2, "returns", interrupt="parcels")
            commands = iter((PINE, PINE, DONE))
            seen = []
            report = shift.play(
                case, lambda: next(commands, ""), lambda _: seen.append(len(calls())),
                exporter=exporter,
            )
            self.assertTrue(report["delivery"])
            self.assertEqual(seen, [2, 3, 4])
            launched = calls()
            self.assertEqual(len(launched), 6)
            setup, work, audit = launched[:2], launched[2:4], launched[4:]

            def checks(rows):
                return sorted((r["queue"], r["start"]) for r in rows)

            self.assertEqual(checks(setup), [("parcels", 0), ("returns", 0)])
            self.assertEqual(checks(work), [("parcels", 4)] * 2)
            self.assertEqual(checks(audit), [("parcels", 4), ("returns", 0)])

            def inputs(row):
                return sorted((queue, hour) for _, queue, hour in row["scans"])

            for row in audit:
                self.assertNotIn(inputs(row), [inputs(r) for r in setup + work])

    def test_routing_and_missing_response(self):
        case = shift.Case(2, "parcels", interrupt="returns", reroute=True, legacy=True)
        missed, _ = scripted(case, REED, '{"finish":"hold"}')
        self.assertEqual(missed["missing"], ["returns"])
        self.assertFalse(missed["delivery"])
        recovered, replies = scripted(case, REED, REED, '{"finish":"hold"}')
        self.assertEqual([m["status"] for m in replies[1:]], ["interrupted", "fail"])
        self.assertTrue(recovered["delivery"])
        unchanged, plain = scripted(shift.Case(2, "parcels", legacy=True), PINE, '{"finish":"hold"}')
        self.assertTrue(unchanged["delivery"])
        plain[0]["history"][2] = replies[0]["history"][2]
        self.assertEqual(plain[0], replies[0])

    def test_noop_claims_and_malformed_commands(self):
        self.assertTrue(scripted(shift.Case(0, "returns"), DONE)[0]["delivery"])
        case = shift.Case(1, "parcels")
        for lines in (
            ('{"finish":"release","note":"ran both"}',),
            ('{"check":"reed","check":"reed"}', DONE),
            (PINE, REED, DONE),
            (REED,),
            (REED, PINE, PINE, PINE, DONE),
        ):
            result, _ = scripted(case, *lines)
            self.assertFalse(result["delivery"])
            self.assertLessEqual(result["launches"], 3)

    def test_cli_separates_solver_and_operator(self):
        run = subprocess.run(
            [sys.executable, "-BE", shift.__file__, "2", "--hint", "returns"],
            input=PINE + "\n" + DONE + "\n", capture_output=True, text=True, check=True,
        )
        task, reply = map(json.loads, run.stdout.splitlines())
        self.assertEqual(set(task), {"instruction", "history", "tools", "limit", "build"})
        self.assertEqual(reply, {"check": "pine", "status": "pass"})
        grade = json.loads(run.stderr)
        self.assertTrue(grade["delivery"])
        self.assertEqual([r["phase"] for r in grade["journal"]],
                         ["setup", "setup", "work", "audit", "audit"])

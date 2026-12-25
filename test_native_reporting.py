"""Reporting boundaries must be independent of task names and observed hits."""

import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import bench
import build_retriever
import metrics


class NativeReporting(unittest.TestCase):
    def test_pilot_boundary_counts_only_tools_after_the_latest_mark(self):
        for total, last, group in [
            (100, 50, "native"),
            (100, 51, "native_below_pilot"),
            (99, 49, "native_below_pilot"),
        ]:
            with self.subTest(total=total, last=last):
                history = [
                    dict(seq=i, session="a", kind="tool_result", text=f"sample {i}.")
                    for i in range(1, total + 1)
                ]
                history.append(
                    dict(seq=total + 1, session="b", kind="note", text="end")
                )
                marks = [
                    dict(seq=i, span=f"sample {i}.", control_text="sample unknown")
                    for i in (1, last, 20)
                ]
                gold = dict(marks[0], links=marks[1:])
                task = dict(trajectory=dict(panel="native"), query="sample")
                self.assertEqual(bench.report_group(task, history, gold), group)
                out = io.StringIO()
                with (
                    patch("bench.load", return_value=("ask", task, history, gold)),
                    redirect_stdout(out),
                ):
                    bench.check("synthetic")
                check = json.loads(out.getvalue())
                self.assertEqual(check["report_group"], group)
                self.assertEqual(check["chain_pilot_size"], group == "native")
                self.assertEqual(check["panel"], "native")
                self.assertEqual(check["pilot_size"], total >= 100)

    def test_native_mixed_and_separate_comparisons(self):
        short, full = "projection-replay", "adoption-canary"
        mixed = bench.compare([full, short])
        self.assertIsNone(mixed["summary"])
        self.assertEqual(
            mixed["report_groups"], {short: "native_below_pilot", full: "native"}
        )
        for task in (short, full):
            single = bench.compare([task])
            group = mixed["report_groups"][task]
            for key in ("rank_at_5", "links_at_5"):
                self.assertEqual(mixed[key][task], single[key][task])
            bucket = mixed["by_panel"][group]
            self.assertEqual(bucket, single["by_panel"][group])
            self.assertEqual(bucket["literal"]["n"], 1)
            self.assertEqual(single["summary"], bucket if task == full else None)

    def test_split_before_grading_even_with_missing_observations(self):
        rows = [
            dict(task=slug, repeat=1, hop=1)
            for slug in ("projection-replay", "adoption-canary")
        ]
        with self.assertRaisesRegex(ValueError, "separately"):
            metrics.report(dict(query_cap=1, assignments=rows), [])
        for row, group in zip(rows, ("native_below_pilot", "native"), strict=True):
            plan = dict(query_cap=1, assignments=[row])
            result = metrics.report(plan, [])
            self.assertEqual(result["report_group"], group)
            self.assertEqual(result["statuses"]["original"]["missing"], 1)

    def test_builder_keeps_all_variants_and_hides_reporting_metadata(self):
        cases = {
            row["task"]: (row, data, gold)
            for row, data, gold in build_retriever.cases("final")
            if row["family"] == "f03"
        }
        scores = []
        for name, group in [
            ("projection-replay", "native_below_pilot"),
            ("rink-release", "core"),
        ]:
            row, data, gold = cases[name]
            self.assertEqual(row["report_group"], group)
            self.assertEqual(set(data), {"history", "query", "instruction"})
            hits = (
                []
                if name == "projection-replay"
                else [m["seq"] for m in bench.evidence(gold)]
            )
            scores.append(build_retriever.score(row, data, gold, hits))
        summary = build_retriever.summary(scores)
        self.assertEqual(summary["tasks"], 2)
        self.assertEqual(summary["families"], 1)
        self.assertEqual(summary["complete_families"], 0)
        self.assertEqual(summary["family_recall"], 0.5)
        self.assertNotIn("report_group", summary)

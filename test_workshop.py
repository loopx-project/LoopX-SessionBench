import unittest

from delivery import report
from workshop import measure


class Workshop(unittest.TestCase):
    def test_complete_and_partial(self):
        history = [{"text": "green"}, {"text": "blue"}]
        gold = {"seq": 1, "span": "green", "links": [{"seq": 2, "span": "blue"}]}
        result = dict(hits=[{"turn_id": "e1"}], pool=["e1", "e2"], searches=1)
        self.assertEqual(
            measure(history, gold, result),
            dict(complete=False, links=1, required=2, available=2, calls=1),
        )
        result["hits"].append({"turn_id": "e2"})
        self.assertTrue(measure(history, gold, result)["complete"])
        for delta in (
            dict(searches=5),
            dict(pool=["e1"]),
            dict(hits=result["hits"] * 2),
        ):
            with self.assertRaises(ValueError):
                measure(history, gold, result | delta)

    def test_pair_with_failure(self):
        arm = dict(arm="sess", policy=None)
        plan = dict(families=["sample"], arms=dict(parent=arm), cohort="run")
        row = dict(
            **arm,
            cohort="run",
            group="parent",
            family="sample",
            view="original",
            input=100,
            cached=70,
            output=12,
            calls=40,
            regression=True,
            canary=True,
            evidence=True,
        )
        second = dict(row, view="alternate", evidence=False)
        totals = report(plan, [row, second])["parent"]
        self.assertEqual(totals["full_pairs"], [])
        self.assertEqual(totals["common_pairs"], ["sample"])
        self.assertEqual(totals["uncached"], 60)
        for rows in (
            [row],
            [row, row],
            [row, dict(second, policy="other")],
            [row, dict(second, cohort="next")],
            [row, dict(second, cached=101)],
        ):
            with self.assertRaises(ValueError):
                report(plan, rows)

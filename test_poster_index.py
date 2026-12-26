"""Author checks for the winter poster case. No access to a solver or its grades."""

import re
import unittest

import bench


def one(history, pattern):
    matches = [
        m.groups() for row in history if (m := re.fullmatch(pattern, row["text"]))
    ]
    if len(matches) != 1:
        raise ValueError("missing or ambiguous record")
    return matches[0]


def deposits(ranges):
    return {
        n
        for first, last in re.findall(r"(\d+)–(\d+)", ranges)
        for n in range(int(first), int(last) + 1)
    }


def request(history):
    numbers = one(
        history,
        r"Winter Hazel posters \| deposit numbers by title: Glass Kite (\d+), Lantern Room (\d+), Blue Orchard (\d+)\.",
    )
    (then,) = one(
        history,
        r"Maple \| winter Hazel posters \| only deposits (.+) were open during the three searches\.",
    )
    (now,) = one(
        history,
        r"Hazel winter posters \| release Copper opens deposits (.+) only for public credit searches\.",
    )
    candidates = (deposits(now) - deposits(then)) & set(map(int, numbers))
    if len(candidates) != 1:
        raise ValueError("no unique request")
    return candidates.pop()


def summarize(text):
    """Project the actual values to the less precise record in each control."""
    if "deposit numbers by title" in text:
        return re.sub(
            r"\d+",
            lambda m: str(int(m[0]) // 10 * 10) + "s",
            text.replace("deposit numbers", "deposit bands"),
        )
    count = len(deposits(text))
    return re.sub(
        r"(?:only )?deposits \d+–\d+(?: and \d+–\d+)?(?: only)?",
        f"{count} of 60 deposits",
        text,
    )


class PosterCoverage(unittest.TestCase):
    def setUp(self):
        _, _, self.history, gold = bench.load("poster-index")
        self.marks = bench.evidence(gold)

    def test_history_and_minimum_support(self):
        rows = [self.history[m["seq"] - 1] for m in self.marks]
        self.assertEqual(len({r["session"] for r in rows}), 3)
        self.assertEqual(request(self.history), 44)
        self.assertEqual(request(rows), 44)
        with self.assertRaises(ValueError):
            request(self.history[-20:])
        for row in rows:
            # A second matching receipt creates ambiguity. A summer copy does not.
            with self.assertRaises(ValueError):
                request([*self.history, row])
            other = re.sub("winter", "summer", row["text"], flags=re.I)
            self.assertEqual(request([*self.history, dict(row, text=other)]), 44)

    def test_same_partial_record_allows_different_tickets(self):
        edits = [
            ("Glass Kite 44", "Glass Kite 46", 46),
            ("11–30", "31–50", 23),
            ("11–50", "11–30 and 51–70", 58),
        ]
        for mark, (before, after, expected) in zip(self.marks, edits, strict=True):
            with self.subTest(seq=mark["seq"]):
                index = mark["seq"] - 1
                row = self.history[index]
                self.assertEqual(row["text"].count(before), 1)
                other = self.history.copy()
                other[index] = dict(row, text=row["text"].replace(before, after))
                self.assertEqual(request(other), expected)
                control = bench.removed(self.history, mark)
                for complete in (self.history, other):
                    partial = complete.copy()
                    partial[index] = dict(row, text=summarize(complete[index]["text"]))
                    self.assertEqual(partial, control)
                with self.assertRaises(ValueError):
                    request(control)

    def test_digit_ranking_does_not_reveal_the_chain_or_edited_slot(self):
        def top_ten(rows):
            tools = [r for r in rows if r["kind"] == "tool_result"]
            tools.sort(key=lambda row: -sum(map(str.isdigit, row["text"])))
            return [r["seq"] for r in tools[:10]]

        for history in (self.history, self.history[:-20]):
            ranked = top_ten(history)
            self.assertFalse({m["seq"] for m in self.marks} <= set(ranked))
            for mark in self.marks:
                self.assertEqual(top_ten(bench.removed(history, mark)), ranked)

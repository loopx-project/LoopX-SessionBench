"""Offline checks for Obelisk search pages using synthetic message IDs."""

import unittest

from obelisk_baseline import map_hits


class ObeliskPages(unittest.TestCase):
    def setUp(self):
        self.messages = {f"m{i}": ("s", "same", i) for i in range(1, 7)}
        self.hits = [
            dict(session=dict(id="s"), message=dict(uuid=uid, text="same"))
            for uid in self.messages
        ]

    def mapped(self, hits):
        index = [dict(id="s", message_count=6)]
        return map_hits({"s": 6}, self.messages, index, hits)

    def test_empty_page_and_ranked_equal_text_events(self):
        self.assertEqual(self.mapped([]), [])
        page = self.hits[5:] + self.hits[:4]
        self.assertEqual(self.mapped(page), [6, 1, 2, 3, 4])
        self.assertEqual(self.mapped(page[:1]), [6])

    def test_non_arrays_are_not_empty_searches(self):
        for hits in ({}, ""):
            with self.subTest(hits=hits), self.assertRaises(ValueError):
                self.mapped(hits)

    def test_six_distinct_hits_exceed_the_page_limit(self):
        with self.assertRaises(ValueError):
            self.mapped(self.hits)

    def test_repeated_event_within_one_page(self):
        with self.assertRaises(ValueError):
            self.mapped(self.hits[:4] + self.hits[:1])

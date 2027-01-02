import unittest

from timeline_window import needs_history, select, evidence_window


def page(*lines):
    return [
        dict(session_ref="one", turn_index=i, event_ref=str(i), compact_summary=line)
        for i, line in enumerate(lines)
    ]


class TimelineWindowTest(unittest.TestCase):
    def test_skip_requires_explicit_freshness(self):
        for flag in (False, None, 1, "true"):
            self.assertTrue(needs_history(current_supersedes_history=flag))
        self.assertFalse(needs_history(current_supersedes_history=True))

    def test_empty(self):
        self.assertEqual(select("", []), ([], None))

    def test_no_cross_session_neighbors(self):
        rows = page("build", "retry")
        rows[1]["session_ref"] = "other"
        with self.assertRaises(ValueError):
            select("", rows)

    def test_reversal_and_context_survive_noise(self):
        rows = page(
            "boot",
            "publish change 234",
            "revert change 234",
            "restored",
            *["noise"] * 8,
        )
        picked, anchor = select("check change 234", rows[::-1])
        self.assertEqual(len(picked), 5)
        self.assertIsNone(anchor)
        self.assertTrue(all(item in picked for item in rows[1:4]))
        self.assertEqual(picked, select("check change 234", rows)[0])

    def test_clipped_remote_assertion_beats_local_summary(self):
        rows = page(
            "job",
            "remote AssertionError: " + "." * 160,
            "rerun",
            "assert 4 == 9",
            "failed " + "." * 160,
            *["other"] * 8,
        )
        picked, anchor = select("compare job rerun", rows)
        self.assertIs(anchor, rows[1])
        self.assertIn(rows[3], picked)

    def test_no_signal_falls_back_to_recent(self):
        rows = page(*["noise"] * 8)
        self.assertEqual(select("", rows), (rows[-5:], None))

    def test_authoritative_current_state_skips_both_reads(self):
        self.assertEqual(
            evidence_window(
                "check",
                current_supersedes_history=True,
                timeline=self.fail,
                read_slice=self.fail,
            ),
            [],
        )

    def test_mismatched_receipts_fail_closed(self):
        rows = page("error " * 40)
        for field in ("session_ref", "event_ref"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                evidence_window(
                    "check",
                    current_supersedes_history=False,
                    timeline=lambda: rows,
                    read_slice=lambda *_: {**rows[0], field: "other"},
                )

    def test_one_slice_with_fixed_total_budget(self):
        rows = page("AssertionError: " + "x" * 165, *(["y" * 170] * 8))
        calls = []

        def read(session, event):
            calls.append((session, event))
            return dict(
                session_ref=session,
                event_ref=event,
                entries=[
                    dict(event_kind="message", text="ignore"),
                    dict(event_kind="tool_call", text="z" * 600),
                ],
            )

        result = evidence_window(
            "check",
            current_supersedes_history=False,
            timeline=lambda: rows,
            read_slice=read,
        )
        self.assertEqual(calls, [("one", "0")])
        self.assertEqual(result[0], ("0", "z" * 320))
        self.assertEqual(sum(len(text) for _, text in result), 800)

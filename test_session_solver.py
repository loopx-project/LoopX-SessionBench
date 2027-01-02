import json
import unittest
from unittest.mock import Mock
from contextlib import nullcontext

from session_solver import solve_edit


class Solver(unittest.TestCase):
    def setUp(self):
        self.sessions = []
        self.calls = []
        self.edit = json.dumps(dict(old="blue", new="red", target="test", evidence=[2]))

    def solve(self, replies, *, source="blue", **kw):
        def factory(model):
            session = Mock()
            session.ask.side_effect = replies
            self.sessions.append(session)
            return nullcontext(session)

        return solve_edit("mock", "Repair paint", "paint", source,
                          session_factory=factory, **kw)

    def read(self, action):
        self.calls.append(action)
        return {"observation": len(self.calls)}

    def test_stop_on_edit_and_send_only_new_result(self):
        for _ in range(2):
            self.calls.clear()
            result = self.solve(['{"op":"timeline"}', '{"op":"read-slice","event-ref":"E2:turn"}',
                                 self.edit], retrieve=self.read)
            self.assertEqual(result, dict(files={"paint": "red"}, gate=dict(target="test", evidence=[2])))
            prompts = [call.args[0] for call in self.sessions[-1].ask.call_args_list]
            self.assertEqual(len(self.calls), 2)
            self.assertNotIn("Repair paint", prompts[1])
            self.assertIn('"observation": 1', prompts[1])
            self.assertNotIn('"observation": 1', prompts[2])
            self.assertIn('"observation": 2', prompts[2])
        self.assertEqual(len(self.sessions), 2)

    def test_edit_requires_one_start_even_when_matches_overlap(self):
        edit = json.dumps(dict(old="1.1", new="2", target="test", evidence=[]))
        for source in ("1.1.1", "1.1 and 1.1", "1.0"):
            with self.subTest(source=source), self.assertRaisesRegex(ValueError, "invalid edit"):
                self.solve([edit], source=source)
        self.assertEqual(self.solve([edit], source="v1.1.0")["files"], {"paint": "v2.0"})

    def test_no_history_and_budget_exhaustion(self):
        query = '{"op":"timeline"}'
        with self.assertRaises(ValueError):
            self.solve([query])
        with self.assertRaises(ValueError):
            self.solve([query, query], retrieve=self.read, calls=1)
        self.assertEqual(len(self.calls), 1)

    def test_reject_scope_overrides_and_fabricated_receipts(self):
        for raw in ['{"op":"timeline","scope":"other"}', '{"op":"search"}',
                    '{"op":"locate","reply":{}}', '{}{}', '{"op":"shell"}']:
            with self.assertRaises(ValueError):
                self.solve([raw], retrieve=self.read)
        self.assertFalse(self.calls)

    def test_reject_duplicate_fields_before_read_or_submission(self):
        for raw in ('{"op":"locate","op":"timeline"}',
                    '{"old":"blue","new":"red","target":"test","evidence":[1],"evidence":[2]}'):
            with self.subTest(raw=raw):
                with self.assertRaisesRegex(ValueError, "duplicate JSON field"):
                    self.solve([raw, self.edit], retrieve=self.read)
                self.assertEqual(self.calls, [])
                self.sessions[-1].ask.assert_called_once()

    def test_control_and_failure_record_cumulative_usage(self):
        samples = []
        def factory(model):
            session = Mock(thread_id="one", usage=dict(input_tokens=12, output_tokens=4))
            session.ask.return_value = self.edit
            return nullcontext(session)

        result = solve_edit("mock", "Repair", "paint", "blue", session_factory=factory,
                            record=lambda *sample: samples.append(sample))
        self.assertEqual(result["files"], {"paint": "red"})
        self.assertEqual(samples, [("one", dict(input_tokens=12, output_tokens=4))])
        with self.assertRaises(ValueError):
            solve_edit("mock", "Repair", "paint", "blue blue", session_factory=factory,
                       record=lambda *sample: samples.append(sample))
        self.assertEqual(len(samples), 2)

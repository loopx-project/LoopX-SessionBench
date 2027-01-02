import unittest

from execution.verify import check_gate
from joint_diagnostics import diagnose_joint


class JointDiagnostics(unittest.TestCase):
    def trial(self, cited, *, passed=True, target="hold"):
        expected = [2, 5, 8, 11]
        canary, evidence = check_gate(
            dict(target=target, evidence=cited), dict(target="hold", ids=expected)
        )
        checks = dict(regression=passed, canary=canary, evidence=evidence)
        return diagnose_joint(
            checks=checks, reward=int(all(checks.values())),
            expected=expected, required=[5, 11], cited=cited,
        )

    def test_original_gate_and_delivery_are_independent(self):
        ids = [11, 5, 2, 8]
        self.assertEqual(self.trial(ids)["original_reward"], 1)
        for options in [dict(target="go"), dict(passed=False)]:
            result = self.trial(ids, **options)
            self.assertTrue(result["evidence_exact"])
            self.assertFalse(result["delivery"])
            self.assertEqual(result["original_reward"], 0)

    def test_substitution_never_earns_credit(self):
        result = self.trial([2, 5, 9, 11])
        self.assertEqual(result["original_reward"], 0)
        self.assertTrue(result["delivery"])
        self.assertTrue(result["critical_covered"])
        self.assertFalse(result["auxiliary_exact"])
        self.assertIsNone(result["auxiliary_sufficient"])
        self.assertEqual(result["missing"], [8])
        self.assertEqual(result["extra"], [9])

    def test_all_distinguishing_ids_required(self):
        result = self.trial([2, 5, 8])
        self.assertFalse(result["critical_covered"])
        self.assertTrue(result["auxiliary_exact"])
        self.assertEqual(result["original_reward"], 0)
        self.assertFalse(self.trial([])["critical_covered"])

    def test_invalid_inputs_and_conflicting_receipts(self):
        checks = dict(regression=True, canary=True, evidence=True)
        valid = dict(checks=checks, reward=1, expected=[1, 2], required=[2], cited=[2, 1])
        for change in [
            dict(reward=True), dict(reward=0), dict(cited=[1]),
            dict(cited=[1, 2, 2]), dict(cited=[True, 2]), dict(expected=[0, 2]),
            dict(required=[]), dict(required=[3]), dict(checks={}),
            dict(checks=dict(checks, regression=1)),
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                diagnose_joint(**(valid | change))

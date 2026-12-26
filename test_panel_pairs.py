"""Fixture-specific release checks. These never serve as a retriever or scorer."""

from fractions import Fraction
import re
import unittest

import bench
from test_incident_cores import SHAPE, session_picks


class Incomplete(Exception):
    pass


def read(history, prefix, pattern):
    rows = [r["text"] for r in history if r["text"].startswith(prefix)]
    if len(rows) != 1 or not (match := re.search(pattern, rows[0])):
        raise Incomplete(prefix)
    return match.groups()


def signing(history):
    (wave,) = read(
        history,
        "merge train | signed release cut 18 | SDK-418 rc7 production mac-arm",
        r"assigned to wave (orbit-\d+)",
    )
    (job,) = read(
        history,
        f"fanout commit | {wave} | production generation 3 |",
        r"mac-arm retained (job-\d+)",
    )
    (receipt, later, refused) = read(
        history,
        f"broker export | production | {job} | closing fence C8.",
        r"Accepted before split at offset \d+ under receipt (RC-\d+)\. No cancel, expiry, completion, replacement or later submission through C8"
        r"|Accepted after split at offset \d+ under (?:receipt )?(RC-\d+)\. "
        r"(?:No later event|No cancel, expiry, completion, replacement or later submission) through C8"
        r"|(Admission refused at quota\. The only row is an admission check\. No reservation, no accepted dispatch or replacement through the fence"
        r"|Refused before split at offset \d+\. No cancel, expiry, completion, replacement or later submission through C8)",
    )
    if later:
        read(
            history,
            "An admission committed after a split",
            r"belongs to the new generation\. The split handler only runs once\.",
        )
        return "Reconcile", job, later
    abi, option = read(
        [
            r
            for r in history
            if r["text"].endswith(
                ("Pin frozen through C8.", "Pin immutable through C8.")
            )
        ],
        f"release pin export | {wave} production | ABI ",
        r"ABI (\d+) options .*controller countersigned (\w+) for this wave",
    )
    keep, revoke = read(
        history,
        f"signed behavior matrix | release ABI {abi} |",
        r"(K2|F9) carries an accepted remaining key .*?\. (K2|F9) invalidates it at the split"
        r".*Refused or invalidated without replacement needs dispatch",
    )
    if refused:
        return "Dispatch", job, None
    return {keep: "Reconcile", revoke: "Dispatch"}[option], job, receipt


def rollout(history):
    a_left, a_right, b_left, b_right, selected, spec = read(
        history,
        "rollout board / QX-279 r17 / routing / signed pair selection |",
        r"A=(\w+) \+ (\w+) \| B=(\w+) \+ (\w+) \| activated ([AB]) \| comparison spec (\w+)",
    )
    left, right = (a_left, a_right) if selected == "A" else (b_left, b_right)
    (rule,) = read(
        history,
        f"spec registry / {spec} / effective r16 onward |",
        r"smaller final token increment .*Sampling: (last observed strictly below|last observed at or below|interpolate linearly at) the cap",
    )
    start = read(
        history,
        f"grader / accepted baseline / {left} and {right} / production\n",
        rf"{left}=(\d+)/(\d+), {right}=(\d+)/(\d+)",
    )
    runs = {}
    for name, meter, passes in ((left, *start[:2]), (right, *start[2:])):
        (samples,) = read(
            history,
            f"production journal | {name} | sealed |",
            r"\n((?:\d+/\d+, )+final \d+/\d+)\.",
        )
        points = [(int(x), int(y)) for x, y in re.findall(r"(\d+)/(\d+)", samples)]
        meters = [int(meter)] + [x for x, _ in points]
        if meters != sorted(set(meters)):
            raise ValueError("unordered checkpoint")
        runs[name] = [(x - int(meter), y - int(passes)) for x, y in points]
    cap = min(run[-1][0] for run in runs.values())

    def gain(points):
        if rule == "interpolate linearly at":
            for (x, y), (u, v) in zip(points, points[1:]):
                if x <= cap <= u:
                    return y + Fraction((cap - x) * (v - y), u - x)
            raise Incomplete("unbracketed deadline")
        inclusive = rule == "last observed at or below"
        return [y for x, y in points if x < cap or (x == cap and inclusive)][-1]

    gains = {name: gain(points) for name, points in runs.items()}
    return max(gains, key=gains.get), cap, gains[left], gains[right]


class PairedDecisions(unittest.TestCase):
    def test_isolated_histories_and_material_reversals(self):
        for name, solve, expected, edit, flipped in [
            (
                "residual-signing-core",
                signing,
                ("Dispatch", "job-826", "RC-54"),
                (5, "countersigned F9", "countersigned K2"),
                ("Reconcile", "job-826", "RC-54"),
            ),
            (
                "residual-signing-long",
                signing,
                ("Reconcile", "job-581", "RC-88"),
                (5, "countersigned K2", "countersigned F9"),
                ("Dispatch", "job-581", "RC-88"),
            ),
            (
                "retrieval-rollout-core",
                rollout,
                ("lake14", 97, 20, 22),
                (5, "215/56", "217/56"),
                ("mesa37", 97, 20, 19),
            ),
            (
                "retrieval-rollout-long",
                rollout,
                ("vale81", 97, 23, 22),
                (5, "211/65", "210/65"),
                ("peak53", 97, 23, 31),
            ),
        ]:
            with self.subTest(name=name):
                _, _, history, gold = bench.load(name)
                marks = bench.evidence(gold)
                self.assertEqual(len(marks), 5)
                self.assertEqual(solve(history), expected)
                self.assertIn(expected[0], gold["accept"].split(".")[0])
                self.assertEqual(
                    solve([history[m["seq"] - 1] for m in marks]), expected
                )
                with self.assertRaises(Incomplete):
                    solve(history[-20:])
                for mark in marks:
                    with self.assertRaises(Incomplete):
                        solve(bench.removed(history, mark))
                    with self.assertRaises(Incomplete):
                        solve([*history, history[mark["seq"] - 1]])
                hop, old, new = edit
                mark = marks[hop - 1]
                text = history[mark["seq"] - 1]["text"]
                self.assertEqual(text.count(old), 1)
                changed = bench.removed(
                    history, dict(seq=mark["seq"], control_text=text.replace(old, new))
                )
                self.assertEqual(solve(changed), flipped)

    def test_same_request_without_copying_events(self):
        for family in ("residual-signing", "retrieval-rollout"):
            ask, task, core, _ = bench.load(family + "-core")
            request, other, long, _ = bench.load(family + "-long")
            self.assertEqual(ask, request)
            self.assertEqual(task["family"], other["family"])
            self.assertTrue(
                {r["text"] for r in core}.isdisjoint(r["text"] for r in long)
            )

    def check_completions(self, name, solve, original, alternatives, *, first_branch):
        """Two distinct decisions must yield exactly the published incomplete view."""
        _, task, history, gold = bench.load(name)
        self.assertEqual(solve(history), original)
        marks = bench.evidence(gold)
        self.assertEqual(len(marks), len(alternatives))
        vocabulary = set(
            re.findall("[a-z]+", " ".join(r["text"] for r in history).lower())
        )
        for hop, (mark, (fact, replacement, mask, expected)) in enumerate(
            zip(marks, alternatives), 1
        ):
            with self.subTest(name=name, hop=hop):
                seq = mark["seq"]
                source = history[seq - 1]["text"]
                self.assertEqual(source.count(fact), 1)
                other = source.replace(fact, replacement)
                self.assertEqual(other.count(replacement), 1)
                alternate = [*history]
                alternate[seq - 1] = dict(history[seq - 1], text=other)
                self.assertEqual(solve(alternate), expected)
                if hop == 1:
                    # The new binding leads to records outside the original chain.
                    ids = {m["seq"] for m in marks}
                    with self.assertRaises(Incomplete):
                        solve([r for r in alternate if r["seq"] in ids])
                    for required in first_branch:
                        self.assertNotIn(required, ids)
                        with self.assertRaises(Incomplete):
                            solve([r for r in alternate if r["seq"] != required])
                self.assertNotEqual(expected[0], original[0])
                control = bench.removed(history, mark)
                for world, value in [(history, fact), (alternate, replacement)]:
                    row = world[seq - 1]
                    shadow = [*world]
                    shadow[seq - 1] = dict(row, text=row["text"].replace(value, mask))
                    self.assertEqual(shadow, control)
                # An unrelated export should neither reveal the missing field
                # by its format nor override either valid version on recovery.
                if bench.panel(task) == "core":
                    decoy = dict(control[seq - 1], seq=len(history) + 1)
                    self.assertEqual(solve([*history, decoy]), original)
                    self.assertEqual(solve([*alternate, decoy]), expected)

                    self.assertEqual(
                        source.translate(SHAPE), decoy["text"].translate(SHAPE)
                    )
                self.assertFalse(
                    set(re.findall("[a-z]+", mark["control_text"].lower())) - vocabulary
                )
                with self.assertRaises(Incomplete):
                    solve(control)

    def test_long_withdrawals_preserve_extreme_length_ranks(self):
        # Checking only rank <= 5 would miss a move from fifth to first.
        def ranks(rows, mark):
            seq = mark["seq"]
            (shortest,) = bench.tool_length_ranks(rows, [seq])
            (longest,) = bench.longest_tool_ranks(rows, [mark])
            return tuple(min(n, 11) for n in (shortest, longest["words"]))

        for name in ("residual-signing-long", "retrieval-rollout-long"):
            _, _, history, gold = bench.load(name)
            for mark in bench.evidence(gold):
                for prefix in (history, history[:-20]):
                    with self.subTest(name=name, seq=mark["seq"], length=len(prefix)):
                        self.assertLessEqual(mark["seq"], len(prefix))
                        control = bench.removed(prefix, mark)
                        self.assertEqual(ranks(prefix, mark), ranks(control, mark))

    def test_core_session_positions(self):
        # Try the same two tool positions in every earlier session, starting
        # from either end. The last 20 events cost no additional lookups.
        for name in ("residual-signing-core", "retrieval-rollout-core"):
            _, _, history, gold = bench.load(name)
            required = {m["seq"] for m in bench.evidence(gold)}
            visible = {r["seq"] for r in history[-20:]}
            for step, slots, picks in session_picks(history, adjacent=False):
                with self.subTest(name=name, step=step, slots=slots):
                    self.assertFalse(required <= visible.union(picks))

    def test_signing_core_completions(self):
        other_job = ("Reconcile", "job-207", "RC-43")
        same_job = ("Reconcile", "job-826", "RC-54")
        self.check_completions(
            "residual-signing-core",
            signing,
            ("Dispatch", "job-826", "RC-54"),
            [
                (
                    "production mac-arm was assigned to wave orbit-57;",
                    "production mac-arm was assigned to wave orbit-31;",
                    "simulation mac-arm was assigned to wave orbit-31;",
                    other_job,
                ),
                (
                    "orbit-57 | production generation 3 | linux-x64 settled. mac-arm retained job-826; job-207",
                    "orbit-57 | production generation 3 | linux-x64 settled. mac-arm retained job-207; job-826",
                    "orbit-61 | production generation 3 | linux-x64 settled. mac-arm retained job-341; job-337",
                    other_job,
                ),
                (
                    "job-826 | closing fence C8. Accepted before split at offset 721 under receipt RC-54.",
                    "job-826 | closing fence C8. Accepted after split at offset 721 under receipt RC-54.",
                    "job-803 | closing fence C8. Accepted before split at offset 705 under receipt RC-16.",
                    same_job,
                ),
                (
                    "8 | K2 carries an accepted remaining key across a split unless explicitly revoked. F9",
                    "8 | F9 carries an accepted remaining key across a split unless explicitly revoked. K2",
                    "6 | F9 carries an accepted remaining key across a split unless explicitly revoked. K2",
                    same_job,
                ),
                (
                    "production | ABI 8 options F9 and K2 | controller countersigned F9",
                    "production | ABI 8 options F9 and K2 | controller countersigned K2",
                    "simulation | ABI 8 options F9 and K2 | controller countersigned K2",
                    same_job,
                ),
            ],
            first_branch=(10, 18, 26),
        )

    def test_rollout_core_completions(self):
        self.check_completions(
            "retrieval-rollout-core",
            rollout,
            ("lake14", 97, 20, 22),
            [
                (
                    "r17 / routing / signed pair selection | A=birch16 + pine42 | B=mesa37 + lake14 | activated B | comparison spec M35.",
                    "r17 / routing / signed pair selection | A=birch16 + pine42 | B=mesa37 + lake14 | activated A | comparison spec M35.",
                    "r14 / routing / signed pair selection | A=birch16 + pine42 | B=mesa37 + lake14 | activated A | comparison spec M32.",
                    ("pine42", 101, 27, 40),
                ),
                (
                    "M35 / effective r16 onward | From each first verified answer take the smaller final token increment as a common cap. Score by increase in passing checks. Sampling: last observed strictly below the cap, excluding",
                    "M35 / effective r16 onward | From each first verified answer take the smaller final token increment as a common cap. Score by increase in passing checks. Sampling: last observed at or below the cap, including",
                    "M34 / effective r16 onward | From each first verified answer take the smaller final token increment as a common cap. Score by increase in passing checks. Sampling: last observed strictly below the cap, excluding",
                    ("mesa37", 97, 23, 22),
                ),
                (
                    "production\nfirst verified answer (meter in kTok / cumulative passes) mesa37=179/57, lake14=120/34.",
                    "production\nfirst verified answer (meter in kTok / cumulative passes) mesa37=179/54, lake14=120/34.",
                    "simulation\nfirst verified answer (meter in kTok / cumulative passes) mesa37=175/56, lake14=119/33.",
                    ("mesa37", 97, 23, 22),
                ),
                (
                    "mesa37 | sealed | ordered samples after qualification, kTok/passes\n186/59, 199/61, 216/64, 230/67, 242/71, 251/73, 260/76, 268/77, final 276/80.",
                    "mesa37 | sealed | ordered samples after qualification, kTok/passes\n186/59, 199/61, 216/64, 230/67, 242/71, 251/73, 260/76, 268/77, final 273/80.",
                    "mint39 | sealed | ordered samples after qualification, kTok/passes\n184/58, 197/60, 213/63, 227/66, 239/70, 248/72, 257/75, 265/76, final 272/79.",
                    ("mesa37", 94, 20, 19),
                ),
                (
                    "lake14 | sealed | ordered samples after qualification, kTok/passes\n126/37, 138/39, 156/43, 170/45, 178/49, 195/53, 215/56, 218/65,",
                    "lake14 | sealed | ordered samples after qualification, kTok/passes\n126/37, 138/39, 156/43, 170/45, 178/49, 195/53, 217/56, 218/65,",
                    "dune25 | sealed | ordered samples after qualification, kTok/passes\n125/36, 137/38, 155/42, 169/44, 177/48, 194/52, 217/56, 219/65,",
                    ("mesa37", 97, 20, 19),
                ),
            ],
            first_branch=(11, 18, 23),
        )

    def test_signing_long_completions(self):
        self.check_completions(
            "residual-signing-long",
            signing,
            ("Reconcile", "job-581", "RC-88"),
            [
                (
                    "was assigned to wave orbit-73;",
                    "was assigned to wave orbit-29;",
                    "wave selection lost,",
                    ("Dispatch", "job-194", None),
                ),
                (
                    "retained job-581; job-194 was not bound.",
                    "retained job-194. Candidate job-581 was not bound.",
                    "key not in this log. job-581 or job-194.",
                    ("Dispatch", "job-194", None),
                ),
                (
                    "Accepted before split at offset 712 under receipt RC-88.",
                    "Refused before split at offset 712.",
                    "Decision at offset 712 before split omitted from export.",
                    ("Dispatch", "job-581", None),
                ),
                (
                    "K2 carries an accepted remaining key across a split unless explicitly revoked. F9",
                    "F9 carries an accepted remaining key across a split unless explicitly revoked. K2",
                    "F9/K2. One carries accepted remaining keys across a split unless explicitly revoked. One",
                    ("Dispatch", "job-581", "RC-88"),
                ),
                (
                    "K2 for this wave",
                    "F9 for this wave",
                    "one of the two",
                    ("Dispatch", "job-581", "RC-88"),
                ),
            ],
            first_branch=(783, 1154, 1774),
        )

    def test_rollout_long_completions(self):
        self.check_completions(
            "retrieval-rollout-long",
            rollout,
            ("vale81", 97, 23, 22),
            [
                (
                    "activated B",
                    "activated A",
                    "activation lost",
                    ("reed49", 101, 30, 43),
                ),
                (
                    "last observed at or below the cap, never interpolate.",
                    "interpolate linearly at the cap.",
                    "floor or linear interpolation, decision page missing.",
                    ("peak53", 97, 23, 28),
                ),
                (
                    "peak53=113/34",
                    "peak53=114/34",
                    "peak53 meter missing, 34 passes",
                    ("peak53", 97, 23, 31),
                ),
                (
                    "final 269/80",
                    "final 267/78",
                    "final row missing",
                    ("peak53", 95, 21, 22),
                ),
                (
                    "211/65",
                    "210/65",
                    "meter missing at 65 passes",
                    ("peak53", 97, 23, 31),
                ),
            ],
            first_branch=(952, 1315, 2163),
        )

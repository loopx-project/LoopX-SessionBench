import hashlib
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import acceptance
import audit_roster
import autonomous
import build_retriever as build
import paired


class Roster(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.paths = {}
        self.roster = {}
        with patch.object(build, "cases", return_value=[]):
            autonomous.prepare(
                self.root / "seed", self.root / "brief", 60, fixed_window=True
            )
        self.add("left", 1)
        self.add("right", 2)

    def add(self, label, repeat, seconds=60, **options):
        run = shutil.copytree(self.root / "seed", self.root / label)
        work = shutil.copytree(self.root / "brief", self.root / (label + "-work"))
        study = self.root / (label + "-study")
        study.mkdir()
        self.paths[label] = dict(run=run.name, study=study.name)
        settings = dict(
            arm="turn",
            entry="loopx-planned",
            model="local",
            effort="high",
            workload="fixture",
            revision="test",
            fixed_window=True,
            assignment_sha256=autonomous.assignment_digest(label),
        )
        settings.update(options)
        self.roster[label] = dict(
            arm=settings["arm"], entry=settings["entry"], repeat=repeat, seconds=seconds
        )
        with patch.object(
            autonomous, "time", SimpleNamespace(monotonic=lambda: 1, time=lambda: 1)
        ):
            trial = autonomous.Trial(run, work, seconds, settings)
            shutil.copyfile(work / "retriever.mjs", work / "candidate.mjs")
            final = trial.collect(lambda: False)
        with patch.object(build, "evaluate", return_value=({}, [])):
            build.submit(run, "final", final, autonomous=True)
        with (
            patch("acceptance.panel", return_value=[("a", "v", "view")]),
            patch("paired.fixture", return_value="fixture"),
            patch("native.freeze_image", return_value="sha256:" + "a" * 64),
        ):
            plan = paired.freeze(
                self.root,
                run,
                {"a": "one"},
                2,
                "solver",
                "high",
                [2, 1, 4],
                {},
                two_layer=True,
                expect_assignment=label,
            )
        (study / "study.json").write_text(json.dumps(plan))

    def audit(self, **options):
        roster = self.root / "roster.json"
        paths = self.root / "paths.json"
        roster.write_text(json.dumps(self.roster))
        paths.write_text(json.dumps(self.paths))
        return audit_roster.audit(roster, paths, **options)

    def design(self):
        # Construct expectations from the prepared inputs, not the trial records.
        def sha(path):
            return hashlib.sha256(path.read_bytes()).hexdigest()

        settings = dict(
            arm="turn",
            entry="loopx-planned",
            model="local",
            effort="high",
            workload="fixture",
            revision="test",
            fixed_window=True,
        )
        return dict(
            grid={
                label: dict(
                    slot=dict(arm="turn", entry="loopx-planned", repeat=i, seconds=60),
                    settings=settings,
                )
                for i, label in enumerate(("left", "right"), 1)
            },
            inputs=dict(
                version=(self.root / "seed/version").read_text(),
                brief=sha(self.root / "brief/instruction.md"),
                client=sha(autonomous.CLIENT),
            ),
            common=dict(
                protocol=paired.native.PROTOCOL,
                product="candidate",
                two_layer=True,
                runtime=paired.runtime(),
                views={"a/v": dict(view="view", fixture="fixture")},
                images={"a/v": "sha256:" + "a" * 64},
                lineages={"a": "one"},
                repeats=2,
                model="solver",
                effort="high",
                rates=[2, 1, 4],
                providers={},
            ),
        )

    def test_curve_follows_operator_time_including_a_revert(self):
        run = self.root / "left"
        digest = acceptance.frozen(run, expect_assignment="left")
        events = run / "events.jsonl"
        first, seal = map(json.loads, events.read_bytes().splitlines())
        other = b"export default () => []"
        middle = hashlib.sha256(other).hexdigest()
        module = run / "candidates" / middle
        module.write_bytes(other)
        rows = [
            dict(first, elapsed=10),
            dict(first, elapsed=20, sha256=middle),
            dict(first, elapsed=21),
            dict(seal, elapsed=22, remaining=38),
        ]
        raw = b"".join(json.dumps(row).encode() + b"\n" for row in rows)
        events.write_bytes(raw)

        def replay(times, label="left"):
            return audit_roster.capture_curve(
                run,
                times,
                expect_assignment=label,
                expect_events_sha256=hashlib.sha256(raw).hexdigest(),
            )

        self.assertEqual(
            replay([5, 10, 19, 20, 21, 60]),
            {5: None, 10: digest, 19: digest, 20: middle, 21: digest, 60: digest},
        )
        with self.assertRaises(ValueError):
            replay([10], "right")
        with self.assertRaises(ValueError):
            replay([10], None)
        for invalid in ([], [0], [True], [61], [10, 10], [11, 10], [1.5]):
            with self.subTest(times=invalid), self.assertRaises(ValueError):
                replay(invalid)

        # Each change still permits the original final-only audit.
        for replacement in ([], [dict(rows[1], elapsed=20.5)]):
            changed = rows[:1] + replacement + rows[2:]
            events.write_text("".join(json.dumps(e) + "\n" for e in changed))
            self.audit()
            with self.assertRaisesRegex(ValueError, "journal"):
                replay([20])
        events.write_bytes(raw)
        for damaged in (None, b"changed"):
            if damaged is None:
                module.unlink()
            else:
                module.write_bytes(damaged)
            self.audit()
            with self.assertRaisesRegex(ValueError, "candidate"):
                replay([10, 60])
        module.write_bytes(other)
        self.assertEqual(replay([60]), {60: digest})

    def test_pin_detects_a_consistent_subset_or_shared_drift(self):
        pin = audit_roster.design_sha256(self.design())
        self.paths = dict(reversed(self.paths.items()))
        self.assertEqual(
            self.audit(expect_design_sha256=pin), dict(self.audit(), design_sha256=pin)
        )
        del self.paths["right"], self.roster["right"]
        self.assertEqual(self.audit()["assignments"], 1)
        with self.assertRaisesRegex(ValueError, "predeclared"):
            self.audit(expect_design_sha256=pin)
        self.add("replacement", 2)
        for item in self.paths.values():
            filename = self.root / item["study"] / "study.json"
            data = json.loads(filename.read_bytes())
            del data["two_layer"]
            filename.write_text(json.dumps(data))
        design = self.design()
        design["grid"]["replacement"] = design["grid"].pop("right")
        self.assertEqual(self.audit()["assignments"], 2)
        with self.assertRaisesRegex(ValueError, "predeclared"):
            self.audit(expect_design_sha256=audit_roster.design_sha256(design))

    def test_pin_covers_inputs_profiles_and_slot_assignments(self):
        for field in ("grid", "inputs", "common", "repeat"):
            design = self.design()
            if field == "grid":
                design["grid"]["left"]["settings"]["fixed_window"] = 1
            elif field == "inputs":
                design["inputs"]["client"] = "0" * 64
            elif field == "common":
                design["common"]["rates"][0] += 1
            else:
                left, right = design["grid"].values()
                left["slot"]["repeat"], right["slot"]["repeat"] = 2, 1
            with (
                self.subTest(field=field),
                self.assertRaisesRegex(ValueError, "predeclared"),
            ):
                self.audit(expect_design_sha256=audit_roster.design_sha256(design))

    def test_independent_repeats_can_deliver_the_same_file(self):
        self.add("plain", 1, arm="plain", entry="seeded-todo")
        self.paths = dict(reversed(self.paths.items()))
        self.assertEqual(self.audit(), dict(assignments=3, distinct_modules=1))
        for field in ("run", "study"):
            with (
                self.subTest(field=field),
                patch.dict(self.paths["right"], {field: self.paths["left"][field]}),
            ):
                with self.assertRaisesRegex(ValueError, "assignment|assigned build"):
                    self.audit()
        del self.paths["right"]
        with self.assertRaisesRegex(ValueError, "each assignment"):
            self.audit()

    def test_duplicate_label_cannot_silently_replace_an_attempt(self):
        self.audit()
        roster = self.root / "roster.json"
        roster.write_text('{"left":{},' + roster.read_text()[1:])
        with self.assertRaisesRegex(ValueError, "duplicate JSON"):
            audit_roster.audit(roster, self.root / "paths.json")

    def test_roster_slots_and_builder_settings(self):
        for edit in [
            dict(repeat=1),
            dict(repeat=True),
            dict(entry="seeded-todo"),
            dict(seconds=61),
        ]:
            with self.subTest(edit=edit), patch.dict(self.roster["right"], edit):
                with self.assertRaises(ValueError):
                    self.audit()
        self.add("third", 3, delivery="changed")
        with self.assertRaisesRegex(ValueError, "settings across repeats"):
            self.audit()

    def test_separately_valid_builds_with_different_windows(self):
        self.add("short", 3, seconds=59)
        with self.assertRaisesRegex(ValueError, "different build inputs"):
            self.audit()

    def test_single_study_drift(self):
        filename = self.root / "right-study/study.json"
        base = json.loads(filename.read_bytes())
        edits = [
            dict(repeats=3),
            dict(effort="low"),
            dict(model="different"),
            dict(two_layer=False),
            dict(lineages={"a": "two"}),
            dict(images={"a/v": "sha256:" + "b" * 64}),
            dict(rates=[2, 1, 5]),
            dict(views={}),
            dict(runtime="changed"),
            dict(providers=dict(base["providers"], sess="other")),
            dict(providers=dict(candidate="a" * 64)),
            dict(
                id=json.loads((self.root / "left-study/study.json").read_bytes())["id"]
            ),
        ]
        for edit in edits:
            filename.write_text(json.dumps(dict(base, **edit)))
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                self.audit()

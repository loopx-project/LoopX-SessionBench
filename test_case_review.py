"""Case-level claims belong to the reviewed head, never to solver input."""

from copy import deepcopy
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import audit_decisions
import bench
import case_review as review


class Worksheet(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.slug = "adoption-canary"
        self.case = self.root / "tasks" / self.slug
        shutil.copytree(bench.TASKS / self.slug, self.case)
        self.profile = self.root / ".loopx/pr-review-profile.json"
        self.profile.parent.mkdir()
        shutil.copyfile(bench.ROOT / ".loopx/pr-review-profile.json", self.profile)
        self.git("init", "-q")
        self.head = self.commit()
        trust = patch.object(bench, "ROOT", self.root)
        trust.start()
        self.addCleanup(trust.stop)

    def git(self, *args):
        return (
            subprocess.check_output(
                [
                    "git",
                    "-c",
                    "user.name=Example",
                    "-c",
                    "user.email=test@example.invalid",
                    "-c",
                    "commit.gpgsign=false",
                    "-c",
                    "core.hooksPath=/dev/null",
                    *args,
                ],
                cwd=self.root,
            )
            .decode()
            .strip()
        )

    def commit(self):
        self.git("add", "--", "tasks", ".loopx/pr-review-profile.json")
        self.git("commit", "-q", "-m", "case")
        return self.git("rev-parse", "HEAD")

    def sheet(self, claim="multi_hop_decision"):
        return review.worksheet(self.head, self.slug, claim)

    def test_public_tips_include_discarded_merge_parent_and_only_pinned_heads(self):
        instruction = self.case / "instruction.md"
        instruction.write_text("A revision later dropped in a merge.")
        discarded = self.commit()
        tree = self.git("rev-parse", self.head + "^{tree}")
        merge = self.git(
            "commit-tree", tree, "-p", self.head, "-p", discarded, "-m", "merge"
        )
        instruction.write_text("Unmerged public proposal.")
        proposal = self.commit()
        refs = review.published_versions([merge])
        self.assertEqual(len(refs), 2)
        self.assertIn(f"{discarded}:{self.slug}", refs)
        self.assertNotIn(f"{proposal}:{self.slug}", refs)
        expanded = review.published_versions([merge, proposal, merge])
        self.assertEqual(expanded, sorted([*refs, f"{proposal}:{self.slug}"]))
        self.assertEqual(review.published_versions([proposal, merge]), expanded)
        self.assertEqual(self.git("rev-parse", "HEAD"), proposal)

    def test_incompatible_history_is_separate_from_missing_objects(self):
        from test_private_pack import example

        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        pack = Path(tmp.name) / "pack"
        example(pack)
        (self.case / "task.json").write_text("{}")
        legacy = self.commit()
        ref = f"{legacy}:{self.slug}"
        with self.assertRaises(review.IncompatibleCase):
            audit_decisions.audit_pack(pack, published=[ref])
        report = audit_decisions.audit_pack(pack, tips=[legacy, legacy])
        self.assertEqual(report["published_cases"]["count"], 1)
        self.assertEqual(
            report["published_history"]["incompatible"],
            audit_decisions.reference_summary([ref]),
        )
        self.assertNotIn(self.slug, json.dumps(report))
        self.assertNotIn(legacy, json.dumps(report))
        for bad in (
            "HEAD",
            self.head[:8],
            "0" * 40,
            self.git("rev-parse", "HEAD^{tree}"),
        ):
            with self.assertRaises(ValueError):
                review.published_versions([legacy, bad])
        (self.root / ".git/shallow").write_text(legacy + "\n")
        with self.assertRaisesRegex(ValueError, "full clone"):
            review.published_versions([legacy])

    @patch("audit_decisions.build_retriever.groups", lambda: [])
    def test_old_evidence_is_visible_only_in_supplementary_probes(self):
        from test_private_pack import example, write_history

        # Isolate the pinned history from the moving checkout.
        current = self.root / "current"
        current.mkdir()
        tasks = patch.object(bench, "TASKS", current)
        tasks.start()
        self.addCleanup(tasks.stop)
        external = TemporaryDirectory()
        self.addCleanup(external.cleanup)
        pack = Path(external.name) / "pack"
        example(pack)
        old = self.root / "tasks" / "old"
        shutil.copytree(pack / "tasks/east", old)
        write_history(old, ["bridge inspected span west", "bridge closed"])
        meta = dict(family="old", query="bridge", cutoff=2)
        bench.write(old / "task.json", meta)
        # Its archived control is now the first event in the checkpoint.
        gold = json.loads((old / "judgment.json").read_text())
        gold.update(
            span="inspected span west", control_text="bridge inspected span east"
        )
        bench.write(old / "judgment.json", gold)
        head = self.commit()
        ref = head + ":old"
        with self.assertRaises(review.IncompatibleCase):
            audit_decisions.audit_pack(pack, published=[ref])
        with self.assertRaises(ValueError):
            bench.load("old", root=self.root / "tasks")

        # Unknown fields and broken evidence stay out of the supplement.
        bench.write(old / "task.json", dict(meta, dimensions=[]))
        wrong_fields = self.commit()
        bench.write(old / "task.json", meta)
        bench.write(old / "judgment.json", dict(gold, seq=3))
        broken = self.commit()
        report = audit_decisions.audit_pack(pack, tips=[broken])
        info = report["published_history"]
        self.assertEqual(
            info["archived_evidence"], audit_decisions.reference_summary([ref])
        )
        gaps = sorted(h + ":old" for h in (head, wrong_fields, broken))
        self.assertEqual(info["incompatible"], audit_decisions.reference_summary(gaps))
        self.assertEqual(report["published_cases"]["count"], 1)
        for stage in ("checkpoint", "final"):
            data = report["stages"][stage]
            self.assertEqual(data["published_text_or_control"]["complete"], 0)
            self.assertEqual(data["with_archive_text_or_control"]["complete"], 1)
            self.assertEqual(
                data["with_archive_span_collapsed"]["complete"], int(stage == "final")
            )
        self.assertNotIn("inspected span", json.dumps(report))
        self.assertNotIn(head, json.dumps(report))

        # Repeated matches cannot be trimmed to the correct address.
        p = pack / "tasks/west/judgment.json"
        bench.write(
            p,
            dict(gold, span="inspected span west only", control_text="bridge waiting"),
        )
        write_history(
            pack / "tasks/west",
            ["bridge inspected span west only"] + ["bridge inspected span west"] * 6,
        )
        data = audit_decisions.audit_pack(pack, tips=[head])["stages"]["final"]
        for key in ("with_archive_text_or_control", "with_archive_span_collapsed"):
            self.assertEqual(data[key]["overflow"], 1)
            self.assertEqual(data[key]["complete"], 0)

    def test_reader_inputs_follow_the_reviewed_commit(self):
        dest = self.root / "packets"
        case = self.sheet()["case"]
        (self.case / "instruction.md").write_text("uncommitted instruction")
        review.packets(case, dest, verify=False)
        with self.assertRaises(FileExistsError):
            review.packets(case, dest, verify=False)
        review.packets(case, dest, verify=True)
        labels = json.loads((dest / "key.json").read_bytes())["labels"]
        paths = [dest / f"{label}.json" for label in labels]
        self.assertEqual(len(paths), 6)
        original = json.loads(paths[0].read_bytes())
        self.assertEqual(set(original), {"instruction", "history"})
        self.assertNotEqual(original["instruction"], "uncommitted instruction")
        changes = set()
        for path in paths[1:]:
            view = json.loads(path.read_bytes())
            self.assertEqual(set(view), set(original))
            self.assertEqual(view["instruction"], original["instruction"])
            (seq,) = [
                a["seq"]
                for a, b in zip(original["history"], view["history"], strict=True)
                if a != b
            ]
            changes.add(seq)
        self.assertEqual(len(changes), 5)
        with self.assertRaisesRegex(ValueError, "revision"):
            review.packets(dict(case, profile_sha256="0" * 64), dest, verify=True)
        paths[1].write_bytes(paths[0].read_bytes())
        with self.assertRaisesRegex(ValueError, "content"):
            review.packets(case, dest, verify=True)
        paths[1].unlink()
        with self.assertRaisesRegex(ValueError, "inventory"):
            review.packets(case, dest, verify=True)
        with self.assertRaisesRegex(ValueError, "decision"):
            review.packets(
                self.sheet("changed_implementation")["case"], dest, verify=False
            )

    def test_omissions_distinguish_a_new_decision_from_missing_evidence(self):
        from test_batch_handoffs import Unresolved, telemetry

        slug = "harbour-reading"
        shutil.copytree(bench.TASKS / slug, self.root / "tasks" / slug)
        head = self.commit()
        plain = review.worksheet(head, slug, "multi_hop_decision")
        sheet = review.worksheet(head, slug, "multi_hop_decision", omit_events=True)
        with self.assertRaisesRegex(ValueError, "decision"):
            review.worksheet(head, slug, "changed_implementation", omit_events=True)
        with self.assertRaisesRegex(ValueError, "changed"):
            review.inspect(sheet, plain)
        dest = self.root / "contrast"
        review.packets(sheet["case"], dest, verify=False)
        review.packets(sheet["case"], dest, verify=True)
        with self.assertRaisesRegex(ValueError, "revision"):
            review.packets(plain["case"], dest, verify=True)

        labels = json.loads((dest / "key.json").read_bytes())["labels"]
        paths = [dest / f"{label}.json" for label in labels]
        self.assertEqual(len(paths), 9)
        original = json.loads(paths[0].read_bytes())
        self.assertEqual(telemetry(original["history"])[0], "validation")
        marks = bench.evidence(bench.load(slug)[3])
        for i, mark in enumerate(marks, 1):
            changed = json.loads(paths[i].read_bytes())
            missing = json.loads(paths[i + 4].read_bytes())
            self.assertEqual(telemetry(changed["history"])[0], "egress")
            with self.assertRaises(Unresolved):
                telemetry(missing["history"])
            for full in (original, changed):
                kept = [r for r in full["history"] if r["seq"] != mark["seq"]]
                self.assertEqual(missing, dict(full, history=kept))
            self.assertIn(f"omission_{i}", review.inspect(sheet, sheet)["gaps"])
        paths[-1].write_bytes(paths[4].read_bytes())
        with self.assertRaisesRegex(ValueError, "content"):
            review.packets(sheet["case"], dest, verify=True)

    def test_same_native_history_distinct_claims(self):
        decision = self.sheet()
        repair = self.sheet("changed_implementation")
        recovery = self.sheet("multi_stage_recovery")
        self.assertEqual(decision["case"]["panel"], "native")
        self.assertEqual(decision["case"]["surface"], "decision")
        self.assertEqual(repair["case"]["surface"], "executable")
        self.assertIn("partial_support_ambiguous", decision["checks"])
        self.assertNotIn("shared_patch_fails", decision["checks"])
        self.assertIn("swapped_repairs_fail", repair["checks"])
        self.assertIn("export_binding", repair["checks"])
        self.assertIn("rollback", recovery["checks"])
        self.assertNotIn("rollback", repair["checks"])
        self.assertIn("removal_5", repair["checks"])
        self.assertNotIn("control_text", json.dumps(repair))
        with self.assertRaises(ValueError):
            review.inspect(repair, decision)

    def test_pending_contradicted_and_missing_checks(self):
        template = self.sheet("changed_implementation")
        record = deepcopy(template)
        checks = record["checks"]
        checks["shared_patch_fails"].update(result="contradicted", ref="trial-8")
        summary = review.inspect(template, record)
        self.assertEqual(summary["contradicted"], ["shared_patch_fails"])
        self.assertIn("independent_challenge", summary["gaps"])
        self.assertNotIn("trial-8", json.dumps(summary))
        for row in checks.values():
            row.update(result="supported", ref="fixture-1")
        self.assertEqual(
            review.inspect(template, record),
            dict(case=template["case"], gaps=[], contradicted=[]),
        )
        for key in ("removal_2", "source_overlap_and_rights", "swapped_repairs_fail"):
            bad = deepcopy(record)
            del bad["checks"][key]
            with self.assertRaises(ValueError):
                review.inspect(template, bad)
        for ref in ("", "/some/local/file"):
            checks["removal_2"]["ref"] = ref
            with self.assertRaises(ValueError):
                review.inspect(template, record)

    def test_one_fact_does_not_make_a_multi_hop_decision(self):
        with patch.object(
            review,
            "read_case",
            return_value=("", dict(family="foo", dimensions=[]), [], dict(seq=1)),
        ):
            with self.assertRaisesRegex(ValueError, "each hop"):
                self.sheet()
            self.assertIn("single_fact_suffices", self.sheet("lookup")["checks"])
            self.assertIn("without_history", self.sheet("code_only")["checks"])

    def test_revision_and_trusted_profile(self):
        record = self.sheet()
        self.profile.write_text(self.profile.read_text() + "\n")
        with self.assertRaises(ValueError):
            review.inspect(self.sheet(), record)
        self.profile.write_text(self.profile.read_text()[:-1])
        (self.root / "bench.py").write_text("raise RuntimeError()")
        self.git("add", "--", "bench.py")
        self.head = self.commit()
        with self.assertRaises(ValueError):
            review.inspect(self.sheet(), record)

    def test_reads_only_regular_blobs_at_commit(self):
        before = self.sheet()
        instruction = self.case / "instruction.md"
        instruction.unlink()
        instruction.symlink_to("judgment.json")
        self.assertEqual(self.sheet(), before)
        self.head = self.commit()
        with self.assertRaisesRegex(ValueError, "regular data"):
            self.sheet()
        for head, slug in [("HEAD", self.slug), (self.head, "../tasks")]:
            with self.assertRaises(ValueError):
                review.read_case(head, slug)

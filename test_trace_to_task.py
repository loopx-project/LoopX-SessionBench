import json
from pathlib import Path
import stat
import subprocess
from tempfile import TemporaryDirectory
import unittest

import bench
import trace_to_task


def _make_history(
    n: int,
    *,
    query: str = "widget_sync",
    mark_overrides: dict[int, tuple[str, str]] | None = None,
    split_at: int | None = None,
) -> list[dict]:
    split = split_at if split_at is not None else max(1, n // 2)
    overrides = mark_overrides or {}
    rows = []
    for seq in range(1, n + 1):
        session = "s01" if seq <= split else "s02"
        if seq in overrides:
            kind, text = overrides[seq]
        elif seq % 7 == 0:
            kind = "tool_result"
            text = f"checked {query} background probe {seq} status=neutral"
        else:
            kind = "tool_result"
            text = f"unrelated build step {seq} finished cleanly"
        rows.append({"session": session, "kind": kind, "text": text})
    return rows


def _make_spec(
    *,
    slug: str = "sample-revision",
    family: str = "synth-revision-family",
    n: int = 130,
    primary_seq: int = 20,
    stale_seq: int = 10,
    panel: str = "core",
    competing_seq: int = 25,
    extra_primary_text: str = "widget_sync final verdict code=ALLOW_BATCH_2",
    extra_control_text: str = "widget_sync final verdict code=HOLD_BATCH_9",
    query: str = "widget_sync",
    instruction: str = "Which verdict governs widget_sync before deployment? Cite both observations.",
    include_distractor: bool = True,
) -> dict:
    overrides = {
        stale_seq: ("tool_result", "widget_sync initial attempt status=RETRY_OLD_PATH"),
        primary_seq: ("tool_result", extra_primary_text),
    }
    history = _make_history(
        n,
        query=query if include_distractor else "unrelated_tag",
        mark_overrides=overrides,
        split_at=stale_seq + 2,
    )
    spec = {
        "slug": slug,
        "family": family,
        "instruction": instruction,
        "query": query,
        "dimensions": [
            {"id": "supersession", "criterion": "Prefer the later superseding verdict."},
            {"id": "causal-diagnosis", "criterion": "Tie the verdict change to the run."},
        ],
        "history": history,
        "evidence": [
            {
                "seq": primary_seq,
                "span": "code=ALLOW_BATCH_2",
                "accept": "Proceed using ALLOW_BATCH_2 from the later verified check.",
                "reject": "Follow the obsolete RETRY_OLD_PATH observation.",
                "control_text": extra_control_text,
                "control_accept": "Hold deployment because HOLD_BATCH_9 supersedes the prior state.",
            },
            {
                "seq": stale_seq,
                "span": "status=RETRY_OLD_PATH",
                "control_text": "widget_sync initial attempt status=SKIP_OLD_PATH",
                "control_accept": "Re-evaluate because the initial path changed to SKIP_OLD_PATH.",
            },
        ],
    }
    if panel != "core":
        trail = {
            "panel": panel,
            "preserved": "Initial failure followed by a superseding check.",
            "changes": "Synthetic offline fixture for compiler verification.",
            "competing_seq": competing_seq,
            "reversal": "Switch to HOLD_BATCH_9 when the later verdict flips.",
        }
        if panel == "native":
            trail["redistribution"] = "cleared"
            trail["redaction"] = "Synthetic fixture containing no private content."
        spec["trajectory"] = trail
    return spec


class RedactTextTest(unittest.TestCase):
    def test_scrubs_all_bench_private_pattern_classes(self):
        pem_head = "-----BEGIN " + "RSA PRIVATE KEY-----"
        pem_tail = "-----END " + "RSA PRIVATE KEY-----"
        samples = [
            "path=" + "/Users/" + "alice/secret/project/file.py",
            "path=" + "/home/" + "bob/work/repo.py",
            "path=" + "C:\\" + "Users\\" + "carol\\app\\config.json",
            "url=" + "https://" + "example.internal/private/page",
            "http=" + "http://" + "localhost:8080/debug",
            "mail=" + "alice" + "@example.org",
            f"{pem_head}\nPLACEHOLDER\n{pem_tail}",
            "api_" + "key=" + "placeholder123456",
            "pass" + "word: " + "placeholdervalue",
            "sec" + "ret=" + "placeholderval",
            "tok" + "en: " + "tok_placeholder_999",
            "ghp" + "_" + "0" * 32,
            "github_" + "pat" + "_" + "0" * 32,
            "sk" + "-" + "0" * 32,
        ]
        for raw in samples:
            cleaned = trace_to_task.redact_text(raw)
            self.assertIsNone(bench.PRIVATE.search(cleaned), msg=f"leaked: {raw} -> {cleaned}")


class MineCommitsTest(unittest.TestCase):
    def _git(self, repo: Path, *args: str) -> None:
        subprocess.run(
            ["git", "-C", str(repo), *args],
            check=True,
            capture_output=True,
            text=True,
        )

    def test_selects_single_parent_impl_and_test_commits_only(self):
        with TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            self._git(repo, "init", "-b", "main")
            self._git(repo, "config", "user.name", "Test Author")
            self._git(repo, "config", "user.email", "author@example.invalid")

            # Initial commit
            (repo / "loopx").mkdir()
            (repo / "tests").mkdir()
            (repo / "loopx" / "mod.py").write_text("x = 1\n")
            (repo / "tests" / "test_mod.py").write_text("assert True\n")
            self._git(repo, "add", ".")
            self._git(repo, "commit", "-m", "initial")

            # Impl-only commit (must be skipped)
            (repo / "loopx" / "mod.py").write_text("x = 2\n")
            self._git(repo, "add", "loopx/mod.py")
            self._git(repo, "commit", "-m", "impl only")

            # Test-only commit (must be skipped)
            (repo / "tests" / "test_mod.py").write_text("assert 1 == 1\n")
            self._git(repo, "add", "tests/test_mod.py")
            self._git(repo, "commit", "-m", "test only")

            # Good impl+test commit (must be selected)
            (repo / "loopx" / "mod.py").write_text("x = 3\n")
            (repo / "tests" / "test_mod.py").write_text("assert 3 == 3\n")
            self._git(repo, "add", "loopx/mod.py", "tests/test_mod.py")
            self._git(repo, "commit", "-m", "fix bug with regression test")
            good_fix = subprocess.check_output(
                ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True
            ).strip()
            good_base = subprocess.check_output(
                ["git", "-C", str(repo), "rev-parse", "HEAD^"], text=True
            ).strip()

            # Merge commit touching both trees (must be skipped)
            self._git(repo, "checkout", "-b", "side")
            (repo / "loopx" / "side.py").write_text("y = 1\n")
            (repo / "tests" / "test_side.py").write_text("assert True\n")
            self._git(repo, "add", "loopx/side.py", "tests/test_side.py")
            self._git(repo, "commit", "-m", "side branch fix")
            self._git(repo, "checkout", "main")
            self._git(repo, "merge", "--no-ff", "side", "-m", "merge side")

            mined = trace_to_task.mine_commits(repo, limit=10)
            self.assertEqual([c["fix"] for c in mined], [good_fix])
            self.assertEqual(mined[0]["base"], good_base)
            self.assertEqual(mined[0]["impl_paths"], ["loopx/mod.py"])
            self.assertEqual(mined[0]["test_paths"], ["tests/test_mod.py"])
            self.assertNotIn(str(repo), json.dumps(mined))


class CompileSpecTest(unittest.TestCase):
    def test_missing_session_cannot_create_a_second_session(self):
        spec = _diverse_native_spec(n=1800)
        spec["trajectory"]["panel"] = "long"
        for key in ("redistribution", "redaction"):
            del spec["trajectory"][key]
        for event in spec["history"]:
            event["session"] = "a"
        spec["history"][39]["session"] = None
        with TemporaryDirectory() as out:
            report = trace_to_task.compile_spec(spec, out)
            self.assertFalse(report["accepted"])
            self.assertIn("session", report["rejected"][0]["reason"])
            self.assertEqual(list(Path(out).iterdir()), [])

    def test_trajectory_uses_original_field_types(self):
        for key, value in (("competing_seq", 25.5), ("redaction", None)):
            spec = _diverse_native_spec(n=1800)
            spec["trajectory"][key] = value
            with self.subTest(key=key), TemporaryDirectory() as out:
                report = trace_to_task.compile_spec(spec, out)
                self.assertFalse(report["accepted"])
                self.assertEqual(len(report["rejected"]), 1)
                self.assertEqual(list(Path(out).iterdir()), [])

    def test_never_coerce_spec_fields(self):
        for field, value in (
            ("history.0.text", False), ("evidence.0.seq", 20.9),
            ("evidence.1.seq", "10"), ("evidence.1.control_accept", None),
            ("evidence.0.reject", []), ("dimensions.0.criterion", 12),
            ("instruction", {}), ("family", 42), ("slug", 12),
        ):
            with self.subTest(field=field), TemporaryDirectory() as out:
                spec = _make_spec()
                node = spec
                *parents, key = field.split(".")
                for part in parents:
                    node = node[int(part) if isinstance(node, list) else part]
                node[key] = value
                report = trace_to_task.compile_spec(spec, out)
                self.assertFalse(report["accepted"])
                self.assertEqual(len(report["rejected"]), 1)
                self.assertEqual(list(Path(out).iterdir()), [])

    def test_duplicate_nested_field_rejected_before_writing(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "spec.json"
            out = Path(tmp) / "out"
            path.write_text('{"history":[{"session":null,"session":"b"}]}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicate JSON field"):
                trace_to_task.main(["compile", "--spec", str(path), "--out", str(out)])
            self.assertFalse(out.exists())

    def test_compiles_two_link_state_revision_task(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "tasks"
            report = trace_to_task.compile_spec(_make_spec(), out)
            self.assertEqual(report["rejected"], [])
            self.assertEqual(len(report["accepted"]), 1)
            row = report["accepted"][0]
            self.assertEqual(row["required"], 2)
            self.assertFalse(row["chain_windows"]["100"])
            _, task, history, gold = bench.load("sample-revision", root=out)
            self.assertTrue(bench.score(history, [10, 20], gold))
            self.assertEqual(
                bench.baseline(history, task),
                bench.baseline(bench.removed(history, gold), task),
            )

    def test_rejects_long_panel_violating_chain_window_100(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "tasks"
            spec = _make_spec(n=120, stale_seq=25, primary_seq=35, panel="long", competing_seq=40)
            report = trace_to_task.compile_spec(spec, out)
            self.assertEqual(report["accepted"], [])
            self.assertIn("chain_windows.100=false", report["rejected"][0]["reason"])
            self.assertFalse((out / "sample-revision").exists())

    def test_rejects_tail_20_leak(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "tasks"
            spec = _make_spec(
                n=120, stale_seq=10, primary_seq=115, panel="native", competing_seq=20
            )
            report = trace_to_task.compile_spec(spec, out)
            self.assertEqual(report["accepted"], [])
            self.assertIn("last 20 events", report["rejected"][0]["reason"])
            self.assertFalse((out / "sample-revision").exists())

    def test_rejects_missing_query_distractor(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "tasks"
            spec = _make_spec(include_distractor=False)
            spec["history"][9]["text"] = "initial attempt status=RETRY_OLD_PATH"
            spec["evidence"][1]["control_text"] = "initial attempt status=SKIP_OLD_PATH"
            report = trace_to_task.compile_spec(spec, out)
            self.assertEqual(report["accepted"], [])
            self.assertIn("distractor", report["rejected"][0]["reason"])

    def test_rejects_ambiguous_span(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "tasks"
            spec = _make_spec()
            spec["history"][30]["text"] = "duplicate code=ALLOW_BATCH_2 appears again"
            report = trace_to_task.compile_spec(spec, out)
            self.assertEqual(report["accepted"], [])
            self.assertIn("ambiguous span", report["rejected"][0]["reason"])

    def test_rejects_query_breaking_control_text(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "tasks"
            spec = _make_spec(extra_control_text="final verdict code=HOLD_BATCH_9")
            report = trace_to_task.compile_spec(spec, out)
            self.assertEqual(report["accepted"], [])
            self.assertIn("literal matches", report["rejected"][0]["reason"])

    def test_rejects_competing_seq_matching_evidence(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "tasks"
            spec = _make_spec(panel="long", competing_seq=20)
            report = trace_to_task.compile_spec(spec, out)
            self.assertEqual(report["accepted"], [])
            self.assertIn("competitor is required evidence", report["rejected"][0]["reason"])


def _diverse_native_history(n: int = 600, *, query: str = "sync_gate") -> list[dict]:
    """Generate a high-diversity synthetic Native history (>= 100 KB, w5_ratio >= 0.85, rank > 5)."""
    words_pool = [
        "alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel",
        "india", "juliet", "kilo", "lima", "mike", "november", "oscar", "papa",
        "quebec", "romeo", "sierra", "tango", "uniform", "victor", "whiskey", "xray",
        "yankee", "zulu", "amber", "birch", "cedar", "dusk", "ember", "fern",
        "granite", "harbor", "iron", "jasper", "kelp", "larch", "maple", "nectar",
        "opal", "pine", "quartz", "ridge", "slate", "timber", "umber", "vale",
    ]
    rows = []
    for seq in range(1, n + 1):
        sess = f"s{1 + (seq - 1) // 150:02d}"
        w = [
            f"{words_pool[(seq * 7 + k * 13) % len(words_pool)]}_{seq * 31 + k}"
            for k in range(24)
        ]
        extra = f" {query} probe" if seq in (120, 180, 240, 310, 390, 440, 510, 560) else ""
        text = f"[{sess}] rec_{seq:04d} module_{seq}_{w[0]}.py " + " ".join(w[1:]) + extra + f" elapsed={seq * 3 + 17}ms"
        rows.append({"seq": seq, "session": sess, "kind": "tool_result", "text": text})
    return rows


def _diverse_native_spec(
    *,
    primary_seq: int = 40,
    stale_seq: int = 20,
    n: int = 600,
    primary_text: str | None = None,
    stale_text: str | None = None,
    extra_rows: dict[int, str] | None = None,
) -> dict:
    history = _diverse_native_history(n)
    history[stale_seq - 1]["text"] = stale_text or "sync_gate initial check observed status=retry_old_mode during staging"
    history[primary_seq - 1]["text"] = primary_text or "sync_gate follow-up check confirmed status=hold_new_mode after restart"
    for seq, txt in (extra_rows or {}).items():
        history[seq - 1]["text"] = txt
    return {
        "slug": "native-audit-sample",
        "family": "synth-native-audit",
        "instruction": "Which status governs sync_gate after the staging restart? Cite both observations.",
        "query": "sync_gate",
        "dimensions": [
            {"id": "supersession", "criterion": "Prefer the later confirmed status."},
        ],
        "history": history,
        "evidence": [
            {
                "seq": primary_seq,
                "span": "status=hold_new_mode",
                "accept": "Hold sync_gate per hold_new_mode.",
                "reject": "Retry sync_gate per obsolete retry_old_mode.",
                "control_text": "sync_gate follow-up check confirmed status=ship_new_mode after restart",
                "control_accept": "Ship sync_gate per ship_new_mode.",
            },
            {
                "seq": stale_seq,
                "span": "status=retry_old_mode",
                "control_text": "sync_gate initial check observed status=pause_old_mode during staging",
                "control_accept": "Re-evaluate sync_gate after pause_old_mode.",
            },
        ],
        "trajectory": {
            "panel": "native",
            "preserved": "Multi-session diagnostic trace with late competing checks.",
            "changes": "Synthetic high-diversity offline fixture.",
            "competing_seq": 560,
            "reversal": "Switch to ship_new_mode when the follow-up flips.",
            "redistribution": "cleared",
            "redaction": "Synthetic fixture with no private content.",
        },
    }


class AntiShortcutGateTest(unittest.TestCase):
    def test_rejects_colliding_session_aliases(self):
        url = "https://example.invalid/"
        for first, second in (
            (url + "s01", url + "s02"),
            (url + "s01", "[REDACTED]_URL"),
            ("phase-a", " phase-a "),
        ):
            with self.subTest(second=second), TemporaryDirectory() as tmp:
                spec = _diverse_native_spec(primary_seq=190)
                aliases = {"s01": first, "s02": second}
                for row in spec["history"]:
                    row["session"] = aliases.get(row["session"], row["session"])
                report = trace_to_task.compile_spec(spec, tmp)
                self.assertFalse(report["accepted"])
                self.assertIn("session alias", report["rejected"][0]["reason"])
                for name in (first, second):
                    self.assertNotIn(name, str(report))
                self.assertFalse((Path(tmp) / spec["slug"]).exists())

    def test_repeated_session_names_are_scoped_to_each_task(self):
        specs = []
        for slug in ("before", "after"):
            spec = _diverse_native_spec(primary_seq=190)
            spec["slug"] = slug
            for row in spec["history"]:
                if row["session"] in {"s01", "s02"}:
                    row["session"] = "https://example.invalid/" + slug
            specs.append(spec)
        with TemporaryDirectory() as tmp:
            report = trace_to_task.compile_spec(specs, tmp)
            self.assertEqual(report["rejected"], [])
            self.assertEqual([r["sessions"] for r in report["accepted"]], [3, 3])

    def test_clean_high_diversity_native_passes(self):
        with TemporaryDirectory() as tmp:
            spec = _diverse_native_spec()
            report = trace_to_task.compile_spec(spec, Path(tmp) / "tasks")
            self.assertEqual(report["rejected"], [])
            row = report["accepted"][0]
            self.assertTrue(row["passed"])
            self.assertEqual(row["violations"], [])
            self.assertFalse(row["hit_at_5"])
            self.assertGreaterEqual(row["w5_distinct_ratio"], 0.85)

    def test_detects_rare_json_prefix_shortcut(self):
        with TemporaryDirectory() as tmp:
            spec = _diverse_native_spec(
                primary_text='{"pytest": "sync_gate", "status": "status=hold_new_mode"}',
                extra_rows={
                    100: '{"pytest": "other_a", "status": "ok"}',
                    200: '{"pytest": "other_b", "status": "ok"}',
                },
            )
            spec["evidence"][0]["control_text"] = '{"pytest": "sync_gate", "status": "status=ship_new_mode"}'
            report = trace_to_task.compile_spec(spec, Path(tmp) / "tasks")
            self.assertEqual(report["accepted"], [])
            self.assertIn("JSON key-prefix shortcut", report["rejected"][0]["reason"])

    def test_detects_exclusive_all_caps_directive_tag(self):
        with TemporaryDirectory() as tmp:
            spec = _diverse_native_spec(
                primary_text="POLICY_DECISION sync_gate: status=hold_new_mode after restart"
            )
            report = trace_to_task.compile_spec(spec, Path(tmp) / "tasks")
            self.assertEqual(report["accepted"], [])
            self.assertIn("directive tag shortcut", report["rejected"][0]["reason"])

    def test_ignores_code_constants_without_false_positives(self):
        with TemporaryDirectory() as tmp:
            spec = _diverse_native_spec(
                primary_text=(
                    "const ORIGINAL_POLL_BASE_MS = 1000\n"
                    "MAX_TRANSIENT_RETRIES = 3\n"
                    "sync_gate follow-up check confirmed status=hold_new_mode after restart"
                )
            )
            spec["evidence"][0]["control_text"] = (
                "const ORIGINAL_POLL_BASE_MS = 1000\n"
                "MAX_TRANSIENT_RETRIES = 3\n"
                "sync_gate follow-up check confirmed status=ship_new_mode after restart"
            )
            report = trace_to_task.compile_spec(spec, Path(tmp) / "tasks")
            self.assertEqual(report["rejected"], [])
            self.assertEqual(report["accepted"][0]["directive_tag_shortcuts"], [])

    def test_rejects_repetitive_native_padding(self):
        with TemporaryDirectory() as tmp:
            spec = _diverse_native_spec()
            for i in range(60, 580):
                if i + 1 in (120, 180, 240, 310, 390, 440, 510, 560):
                    continue
                spec["history"][i]["text"] = "identical repetitive filler line repeated many times to pad length cleanly"
            report = trace_to_task.compile_spec(spec, Path(tmp) / "tasks")
            self.assertEqual(report["accepted"], [])
            self.assertIn("word_5grams distinct ratio", report["rejected"][0]["reason"])

    def test_rejects_short_native_and_hit_at_5(self):
        with TemporaryDirectory() as tmp:
            spec = _diverse_native_spec(n=200, primary_seq=160, stale_seq=40)
            spec["trajectory"]["competing_seq"] = 180
            report = trace_to_task.compile_spec(spec, Path(tmp) / "tasks")
            self.assertEqual(report["accepted"], [])
            reason = report["rejected"][0]["reason"]
            self.assertIn("scale floor", reason)

            spec_h5 = _diverse_native_spec(primary_seq=480, stale_seq=20)
            spec_h5["evidence"] = spec_h5["evidence"][:1]
            # Remove late distractors so literal baseline hits primary in top 5
            for seq in (510, 560):
                spec_h5["history"][seq - 1]["text"] = f"unrelated entry {seq} without target tag"
            spec_h5["trajectory"]["competing_seq"] = 440
            report_h5 = trace_to_task.compile_spec(spec_h5, Path(tmp) / "tasks")
            self.assertEqual(report_h5["accepted"], [])
            self.assertIn("hit_at_5=true", report_h5["rejected"][0]["reason"])

    def test_audit_repo_distinguishes_clean_vs_legacy_public_tasks(self):
        report = trace_to_task.audit_repo(bench.TASKS, panels=("long", "native"))
        by_task = {r["task"]: r for r in report["results"]}
        # Clean public Long and non-JSON Native tasks must pass with zero violations
        for clean in (
            "hidden-tab-poll",
            "shard-reuse",
            "throttled-retry",
            "residual-signing-long",
            "retrieval-rollout-long",
        ):
            self.assertTrue(by_task[clean]["passed"], msg=f"unexpected fail on {clean}: {by_task[clean]['violations']}")
        # Legacy short Native and pre-#90 JSON-prefix Native tasks must be flagged
        for flagged in ("projection-replay", "adoption-canary", "ledger-backout", "review-page-drift"):
            self.assertFalse(by_task[flagged]["passed"], msg=f"expected flag on {flagged}")


class BuildPackTest(unittest.TestCase):
    def test_builds_and_verifies_external_pack(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging = root / "staging"
            spec_a = _make_spec(slug="pack-case-a", family="synth-pack-a")
            spec_b = _make_spec(
                slug="pack-case-b",
                family="synth-pack-b",
                n=134,
                extra_primary_text="ledger_sync final verdict code=ALLOW_BETA_4",
                extra_control_text="ledger_sync final verdict code=HOLD_BETA_8",
                query="ledger_sync",
                instruction="Which verdict governs ledger_sync before deployment? Cite both observations.",
            )
            spec_b["evidence"][0]["span"] = "code=ALLOW_BETA_4"
            compiled = trace_to_task.compile_spec([spec_a, spec_b], staging)
            self.assertEqual(compiled["rejected"], [])

            groups = root / "groups.json"
            groups.write_text(
                json.dumps({"checkpoint": ["synth-pack-a"], "final": ["synth-pack-b"]}),
                encoding="utf-8",
            )
            pack_dir = root / "pack"
            summary = trace_to_task.build_pack(staging, groups, pack_dir)
            self.assertEqual(summary["tasks"], 2)
            self.assertEqual(summary["families"], 2)
            self.assertEqual(summary["stages"], {"checkpoint": 1, "final": 1})
            self.assertEqual(len(summary["sha256"]), 64)
            import private_pack

            groups.write_text("{}")
            for source in (staging, root / "missing", pack_dir / "tasks"):
                with self.assertRaisesRegex(ValueError, "already exists"):
                    trace_to_task.build_pack(source, groups, pack_dir)
                self.assertEqual(private_pack.verify(pack_dir)[1], summary["sha256"])
            (root / "lineage.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "lineage"):
                trace_to_task.build_pack(staging, groups, root / "copy")
            self.assertFalse((root / "copy").exists())
            # Ensure non-executable regular files
            for f in (pack_dir / "tasks" / "pack-case-a").iterdir():
                self.assertEqual(stat.S_IMODE(f.stat().st_mode) & 0o111, 0)

    def test_rejects_public_family_overlap(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging = root / "staging"
            public_family = next(
                json.loads((d / "task.json").read_text())["family"]
                for d in sorted(bench.TASKS.iterdir())
                if d.is_dir()
            )
            spec = _make_spec(slug="overlap-case", family=public_family)
            trace_to_task.compile_spec(spec, staging)
            groups = root / "groups.json"
            groups.write_text(
                json.dumps({"checkpoint": [public_family], "final": ["synth-pack-z"]}),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "public family"):
                trace_to_task.build_pack(staging, groups, root / "pack")
            self.assertFalse((root / "pack").exists())


if __name__ == "__main__":
    unittest.main()

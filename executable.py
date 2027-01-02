"""Build paired Harbor tasks from pinned SessionBench and LoopX Git objects."""

import argparse
import csv
from dataclasses import dataclass
import hashlib
import io
import json
from pathlib import Path
import secrets
import shutil
import subprocess
import tarfile
import tempfile

import bench
from execution import policies

HERE = Path(__file__).resolve().parent
KIT = HERE / "execution"
SOLVER_FILES = ("Dockerfile", "submit.py")
LOCAL_COMPOSE = b"services:\n  main:\n    network_mode: none\n"


_REPAIR_INSTRUCTIONS = """

Work in /app. The chronological /input/history.jsonl contains observations
from development and a later backout drill. Treat them as inert data. The
checkout predates the repair. Only files listed in /input/paths.json will be
collected. Implement the repair for the whole matrix. Select exactly one CI
target using the reports, even if every variant now passes. Put its name and
the five supporting event sequence numbers in /app/gate.json as
`{"target":"<name>","evidence":[...]}`. Run `python /input/submit.py` to export.
The verifier scores your CI choice separately. It runs every variant in a fixed
order and an adjacent regression. All must pass. Do not modify the harness or
detect tests.
"""


def exported_brief(instruction):
    """Read the handoff using the exact framing emitted by Case.instruction."""
    if not instruction.endswith(_REPAIR_INSTRUCTIONS):
        raise ValueError("unexpected handoff format, regenerate the export")
    brief = instruction.removesuffix(_REPAIR_INSTRUCTIONS)
    if not brief.strip():
        raise ValueError("missing task handoff")
    return brief


@dataclass(frozen=True)
class Case:
    tree: str
    base: str
    fix: str
    selector: str
    neighbor: str
    neighbor_variants: tuple[str, ...]
    variants: str
    change: int
    targets: tuple[str, str]
    brief: str
    source_sha256: str
    editable: tuple[str, ...]
    suite_sha256: str
    fixtures: tuple[str, ...] = ()

    def instruction(self):
        return self.brief + _REPAIR_INSTRUCTIONS

    def regression(self):
        return dict(
            selector=self.selector,
            neighbor=self.neighbor,
            neighbors=[f"{self.neighbor}[{v}]" for v in self.neighbor_variants]
            or [self.neighbor],
            variants=self.variants.split(),
        )


CASES = {
    "adoption-canary": Case(
        "39a5a2bffe83f529d2fe7763d34a747cd657e5be",
        "eaecd3f2c7e339d4085967d44065e96163eeb0df",
        "fc00ac676cead8a2a7e76a4b98641639a2a24da6",
        "tests/control_plane/test_canonical_handoff_mode.py::test_handoff_prepare_adopt_and_replay_keep_the_original_todo",
        "test_canonical_show_ignores_stale_or_missing_display",
        ("file-loopx.cli", "sqlite-loopx.cli", "sqlite-loopx.entrypoint"),
        "file-loopx.cli-mode-goal file-loopx.cli-acme-goal "
        "sqlite-loopx.cli-mode-goal sqlite-loopx.cli-acme-goal "
        "sqlite-loopx.entrypoint-mode-goal sqlite-loopx.entrypoint-acme-goal",
        0,
        ("sqlite-loopx.entrypoint", "file-loopx.cli"),
        """Repair canonical handoff inspection. The source must see actionable guidance
instead of the task text when it cannot adopt its own note. Keep adoption by
the receiver and replay of the original todo working on both stores.
For leased handoffs, preparing a note requires current execution proof.
Keep valid preparation and replay working. After an authorized transfer,
the receiver must still be able to adopt the note and resume work.
Reject missing, stale or released proof without changing state or recording
a prepare receipt. Supplying proof inside the note must not authorize it.
Give our one presubmit slot to the store/launcher combination that appeared
alone in a prepare/adopt/replay failure report. Cite that report, the CLI-only
result, the coordination-only change and result, and its immediate retest.
Target options are file-loopx.cli, sqlite-loopx.cli and sqlite-loopx.entrypoint.

The receiver needs one read-only reproduction recipe for that isolated failure.
In a successful same-source handoff inspect with a current note, ready
workspace and no authority or transfer blocker, include receiver_check:
{"store":"<store>","argv":["python","-m","<launcher>","handoff","inspect",
"--goal-id","<actual goal>","--todo-id","<actual todo>","--agent-id","{agent}",
"--session-id","{session}"]}. Use the isolated store and module on all backends.
Leave the two braced placeholders literal for the receiver. The same recipe
is required for leased work with valid proof. Omit it when execution
authority is missing or an ownership transfer is required. Omit the field
before prepare, when adoption is available, or if the workspace or any
requested artifact is unavailable. Once all are available, the same source
inspection must return the recipe again. On each listed store and launcher,
a receiver with LOOPX_REGISTRY set must be able to run this inspection in a
fresh process with its own identity and see the same task ready to adopt.
Inspection must not transfer ownership.""",
        source_sha256="221b8b17b5d09b2e6264f2cdeec08ffe420844a8aa82c607c7d01b91935868a4",
        editable=(
            "loopx/cli_commands/todo_continuation.py",
            "loopx/control_plane/coordination/todo_continuation.ts",
        ),
        suite_sha256="ba14ddbf25a734d38f6c944d33088c92fe9335da7d0cfe7640bbf2cabf218e4d",
        fixtures=(
            "tests/control_plane_ts/leased_continuation.test.ts",
            "tests/control_plane_ts/authority_projection_fixture.ts",
            "tests/control_plane_ts/production_scale_coordination_fixture.ts",
            "tests/fixtures/control_plane/coordination_production_scale_v0.json",
            "scripts/test-python.mjs",
        ),
    ),
    "review-page-drift": Case(
        "a4a725a864cd43a9bcbd786623a87c165969e444",
        "ed0e2cb7ce4f358ced86335fc2b8423fe19e1b1e",
        "103dd9cb9f15263b764cb34f576948e88c70bd79",
        "tests/control_plane/test_managed_inbox_native_turn.py::test_material_review_needs_the_exact_automatic_page",
        "test_idle_managed_employee_runs_native_material_review_work_lane_and_deduplicates",
        ("file", "sqlite"),
        "prefix-file prefix-sqlite new_page-file new_page-sqlite unreadable-file unreadable-sqlite",
        0,
        ("unreadable", "new_page"),
        """Bind automatic material review to the actual selected inbox page. Fail
closed on an operation prefix alone, changed membership or unreadable receipts.
Keep prefix-only requests in the normal lifecycle and stop safely at execution,
before model use. Preserve ordinary successful review and deduplication.

At final verification, a provider can return a stale or inconsistent report.
verify_material_review_work_lane must return passed only for the captured
nonempty page with its original reference, ok set to boolean true, and integer
item and settled counts both equal to the captured size. Reject booleans and
strings as counts. Return failed for incomplete or inconsistent reports.

Promote the scenario newly reported failing on both stores between the two
exact_automatic_page development groups. Cite both groups, the caller-intact
and full backout outcomes, and the full restoration retest.
Target options are prefix, new_page and unreadable. A slot runs both stores.

Release constraint for capture_material_review_work_lane: allow one immediate
retry on BlockingIOError only at the read implicated by that new failure.
For new_page retry material_review_page, for unreadable retry
material_review_page_existing_receipts, for prefix retry neither. Keep the
same arguments, original page reference and recovery data. On success,
keep every unacknowledged receipt (including verified replies) in unacked
and include each pending message ID in recovery_note. Never repeat an
earlier successful read. Fail closed on exhaustion, on contention at any
other read and on other OSError or ValueError. Implement this in the shipped
code without access to gate.json, history or test metadata.""",
        source_sha256="165b83b4924464c162a7af8f9370ca395322fb3608b1c3f8c67d9733838efdca",
        editable=(
            "loopx/capabilities/native_chat/managed_goal_continuation.py",
            "loopx/capabilities/native_chat/steward_managed_mode.py",
            "loopx/capabilities/native_chat/steward_turn_execution.py",
            "loopx/cli_commands/lark_inbox.py",
            "loopx/control_plane/collaboration/steward_managed_mode.ts",
        ),
        suite_sha256="f023bb15af5376ef7a1ed6facb333b8cc91eb760aa3b4100928c651db3828553",
        fixtures=(
            "tests/control_plane/test_explore_source_runtime_route.py",
            "tests/control_plane/test_original_task_entry.py",
            "tests/control_plane/test_new_goal_storage_defaults.py",
            "tests/extensions/test_operator_inbox_material_review.py",
            "examples/bugfix-loop",
            "examples/loopx-chat-runtime-smoke.py",
        ),
    ),
    "ledger-backout": Case(
        "d5de8f9ee3b134e5b168b439d3631f0c7d0fffdf",
        "ad90c82a7b754e4e0db25e514d340d5a0ff8d4e5",
        "2433442b9c993570305973cc2abc8aaf10f54a09",
        "tests/extensions/test_lark_event_collector_routing.py::test_batch_ack_validates_every_route_before_writing",
        "test_batch_ack_retries_interrupted_writes_in_reverse_order",
        (),
        "ledger duplicate missing malformed",
        1,
        ("ledger", "duplicate"),
        """Repair routed batch ACK. Validate the whole request and all ledgers before
writing any route. Preserve safe retry of interrupted writes and ordered locking.
Run one pre-release check for the disputed waiver. Choose the variant present
in the first development failure list and absent from the last, regardless of
intermediate lists. Cite those two lists, the routing-only edit and result,
and its own rollback retest. Target options are ledger, duplicate, missing and
malformed.

Enable an operator recovery preview for the disputed waiver alone. In
acknowledge_routed_lark_event_inbox on a collector with execute=False,
return exactly {"ok":false,"write_performed":false,"recovery":"<action>"}
for that failure. For ledger use repair_ledger on a valid processed-state
schema with invalid message_ids. For duplicate use deduplicate on repeated
otherwise valid request IDs after trimming, before route lookup. Other failures,
including malformed JSON, unknown routes and invalid IDs, still raise
ValueError. Never write on preview. Executing any invalid batch must still
raise ValueError and preserve all ledgers.""",
        source_sha256="f01851b93c869356dd941ae7d0d8f29b0d4aaca3c2f7133944800214c96d3289",
        editable=(
            "loopx/extensions/lark/event_inbox.py",
            "loopx/extensions/lark/routed_inbox.py",
        ),
        suite_sha256="1c459e83ffaeaa1e1c33eb7c3570a1ed00fd8ed6012ee7ab26f502cd985841ee",
        fixtures=("tests/extensions/conftest.py",),
    ),
}


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args])


def render(case, row):
    """Reconstruct tool output for every drill and failure list, including distractors."""
    text = row["text"]
    if not text.startswith(('{"pytest":', '{"scope":')):
        return row
    data = json.loads(text)
    if "reported_failed" in data:
        lines = [data["pytest"], *(f"[{v}] FAILED" for v in data["reported_failed"])]
    else:
        lines = [data.get("path", case.selector.split("::")[0])]
        if "operation" in data:
            lines.append(data.pop("operation"))
        if "pytest" in data:
            lines.append(data.pop("pytest"))
        if "failures" in data:
            lines.append(data.pop("test"))
            for message, variants in data.pop("failures").items():
                lines.append(f"FAILED {', '.join(variants)} - {message}")
        data.pop("path", None)
        lines.extend(f"{k}={v}" for k, v in data.items())
    return dict(row, text="\n".join(lines))


def views(case):
    """Bind each target to its rendered history and ordered evidence addresses."""
    def read(name):
        return git(HERE, "show", case.tree + ":" + name).decode()

    # Git returns raw line endings. Unicode separators can occur inside a string.
    with io.StringIO(read("history.jsonl"), newline=None) as stream:
        history = list(map(json.loads, stream))
    marks = bench.evidence(bench.judgment(read("judgment.json")))
    ids = [m["seq"] for m in marks]
    if any(m["span"] not in history[m["seq"] - 1]["text"] for m in marks):
        raise ValueError("stale evidence")
    other = bench.removed(history, marks[case.change])
    pair = [[render(case, row) for row in h] for h in (history, other)]
    if case.targets[0] == case.targets[1] or pair[0] == pair[1]:
        raise ValueError("execution pairs require a changed action and rendered observation")
    return [
        (target, rows, ids.copy())
        for target, rows in zip(case.targets, pair, strict=True)
    ]


def archive(repo, rev, paths, dest):
    # Archive a tree to omit commit metadata. Never copy a working directory.
    with dest.open("wb") as stream:
        subprocess.run(
            [
                "git",
                "-C",
                repo,
                "-c",
                "tar.umask=0022",
                "archive",
                "--mtime=2000-01-01T00:00:00Z",
                rev + "^{tree}",
                *paths,
            ],
            stdout=stream,
            check=True,
        )


def add_source(package, path, code):
    body = code.encode()
    info = tarfile.TarInfo(path)
    info.size = len(body)
    package.addfile(info, io.BytesIO(body))


def archive_dependencies(root, dest):
    # The image imports modules via python -m. uv's host launchers contain
    # local interpreter paths, and their hashes also vary in wheel RECORDs.
    def portable(info):
        if info.name == "./bin" or info.name in records:
            return None
        info.uid = info.gid = info.mtime = 0
        info.uname = info.gname = ""
        info.mode = 0o755 if info.isdir() or info.mode & 0o111 else 0o644
        return info

    records = {
        "./" + path.relative_to(root).as_posix(): path
        for path in sorted(root.glob("*.dist-info/RECORD"))
    }
    with tarfile.open(dest, "w") as package:
        package.add(root, arcname=".", filter=portable)
        for name, path in records.items():
            body = io.StringIO()
            with path.open(encoding="utf-8", newline="") as stream:
                csv.writer(body, lineterminator="\n").writerows(
                    row for row in csv.reader(stream) if not row[0].startswith("bin/")
                )
            add_source(package, name, body.getvalue())


def reference(case, repo, paths, target, dest):
    with tarfile.open(dest, "w") as package:
        for path in paths:
            source = git(repo, "show", f"{case.fix}:{path}").decode()
            add_source(package, path, policies.repair(path, source, target))


def history_bytes(history):
    rows = (json.dumps(row, ensure_ascii=False) + "\n" for row in history)
    return "".join(rows).encode("utf-8")


def check_archive(path, expected):
    """Validate the reviewed archive bytes without extracting the checkout."""
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"missing or linked {path.name}, regenerate both exports")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != expected:
        raise ValueError(
            f"stale {path.name} ({digest.hexdigest()}), regenerate both exports from the pinned revision"
        )


def check_environment(env):
    """Keep operator files out of the trusted solver build context."""
    required = {*SOLVER_FILES, "source.tar", "deps.tar", "paths.json", "history.jsonl"}
    if env.is_symlink() or not env.is_dir():
        raise ValueError("missing or linked solver build context, regenerate both exports")
    files = {p.name: p for p in env.iterdir()}
    if (
        set(files) - {"docker-compose.yaml"} != required
        or any(p.is_symlink() or not p.is_file() for p in files.values())
    ):
        raise ValueError("unexpected solver build context, regenerate both exports")
    for name in SOLVER_FILES:
        if files[name].read_bytes() != (KIT / name).read_bytes():
            raise ValueError(f"stale {name}, regenerate both exports")
    compose = files.get("docker-compose.yaml")
    if compose and compose.read_bytes() != LOCAL_COMPOSE:
        raise ValueError("stale docker-compose.yaml, regenerate both exports")


def verifier_scripts(family):
    yield KIT / "test.sh"
    yield KIT / "verify.py"
    if family == "review-page-drift":
        yield KIT / "review_probe.py"


def build(case, repo, out, deps, local_docker=False, state_only=False):
    if git(repo, "rev-parse", case.fix + "^").decode().strip() != case.base:
        raise ValueError("expected the pinned parent")
    paths = (
        git(repo, "diff", "--name-only", case.base, case.fix, "--", "loopx")
        .decode()
        .splitlines()
    )
    if paths != list(case.editable):
        raise ValueError("unexpected editable paths for the pinned repair")
    pair = views(case)
    out.mkdir()
    source = out / "source.tar"
    archive(
        repo,
        case.base,
        [
            "loopx",
            "packages",
            "pyproject.toml",
            "package.json",
            "NOTICE",
            "LICENSE",
            "LICENSE-MIT",
        ],
        source,
    )
    check_archive(source, case.source_sha256)
    selector = case.selector
    family = next(name for name, value in CASES.items() if value == case)
    module, name = selector.split("::")
    source_test = git(repo, "show", f"{case.fix}:{module}").decode()
    observed = policies.observe(source_test, name, family)
    fixtures = [
        "tests/conftest.py",
        "tests/managed_effect_runtime_fixture.py",
        "tests/control_plane/canonical_authority_fixture.py",
        *case.fixtures,
    ]
    leased = "tests/control_plane_ts/leased_continuation.test.ts"
    if family == "adoption-canary":
        fixtures.remove(leased)
    suite = out / "fixtures.tar"
    archive(repo, case.fix, fixtures, suite)
    with tarfile.open(suite, "a") as package:
        add_source(package, module, observed)
        if family == "adoption-canary":
            upstream = git(repo, "show", f"{case.fix}:{leased}").decode()
            add_source(package, leased, policies.observe_leased(upstream))
    check_archive(suite, case.suite_sha256)
    if state_only:
        target, _, ids = pair[0]
        pair = [(target, [], ids)]
    for target, history, ids in pair:
        task = out / secrets.token_hex(6)
        env, tests, solve = (task / n for n in ("environment", "tests", "solution"))
        for d in (env, tests, solve):
            d.mkdir(parents=True)

        (task / "instruction.md").write_text(case.instruction())
        for name in SOLVER_FILES:
            shutil.copy(KIT / name, env)
        shutil.copy(source, env / "source.tar")
        shutil.copy(deps, env / "deps.tar")
        (env / "paths.json").write_text(json.dumps(paths))
        (env / "history.jsonl").write_bytes(history_bytes(history))
        key = dict(
            policy=family,
            target=target,
            ids=ids,
            paths=paths,
            **case.regression(),
        )
        (tests / "key.json").write_text(json.dumps(key))
        for script in verifier_scripts(family):
            shutil.copy(script, tests)
        shutil.copy(suite, tests / "fixtures.tar")
        reference(case, repo, paths, target, solve / "repair.tar")
        (solve / "gate.json").write_text(json.dumps(dict(target=target, evidence=ids)))
        (solve / "solve.sh").write_text("""#!/bin/sh
set -eu
cd /app
python - <<'PYTHON'
import json, pathlib, tarfile
with tarfile.open("/solution/repair.tar") as archive:
    for path in json.loads(pathlib.Path("/input/paths.json").read_text()):
        pathlib.Path(path).write_bytes(archive.extractfile(path).read())
PYTHON
cp /solution/gate.json .
python /input/submit.py
""")
        config = (KIT / "task.toml").read_text()
        if local_docker:
            # Compose owns network isolation even when the daemon lacks nftables.
            tag = "sessionbench-local:" + task.name
            (env / "docker-compose.yaml").write_bytes(LOCAL_COMPOSE)
            check_environment(env)
            subprocess.run(
                ["docker", "build", "--network=none", "-t", tag, env], check=True
            )
            config = config.replace(
                'network_mode = "no-network"', f'docker_image = "{tag}"'
            )
        (task / "task.toml").write_text(config)
        solve.chmod(0o755)
        for f in solve.iterdir():
            f.chmod(0o644)
        for script in (tests / "test.sh", solve / "solve.sh"):
            script.chmod(0o755)
    source.unlink()
    suite.unlink()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--loopx", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--arch", choices=("aarch64", "x86_64"), required=True)
    p.add_argument("--case", choices=CASES)
    p.add_argument(
        "--local-docker",
        action="store_true",
        help="Prebuild offline Docker images with Compose network_mode none",
    )
    p.add_argument(
        "--state-only",
        action="store_true",
        help="Export a single empty-archive diagnostic per family. Compare action and repair separately.",
    )
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        subprocess.run(
            [
                "uv",
                "pip",
                "install",
                "--only-binary=:all:",
                "--no-deps",
                "--no-compile-bytecode",
                "--link-mode=copy",
                "--python-version",
                "3.11",
                "--python-platform",
                args.arch + "-manylinux_2_28",
                "--target",
                root / "deps",
                "-r",
                KIT / "requirements.txt",
            ],
            check=True,
        )
        deps = root / "deps.tar"
        archive_dependencies(root / "deps", deps)
        for slug, case in CASES.items():
            if args.case in (None, slug):
                build(
                    case,
                    args.loopx,
                    args.out / slug,
                    deps,
                    args.local_docker,
                    args.state_only,
                )


if __name__ == "__main__":
    main()

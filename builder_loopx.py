"""Local cooperative public rehearsal using LoopX's benchmark worker."""

import argparse
from contextlib import suppress
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import autonomous
import build_retriever as build


def settings(arm, source, work, state, model, effort):
    # Start with a clean profile, including the plain control. Never use
    # default Goal discovery, inherited provider overrides or global sync.
    return dict(
        PATH=os.environ["PATH"],
        HOME=str(state),
        PYTHONPATH=str(source),
        CODEX_BIN=shutil.which("codex"),
        LOOPX_CLI=shutil.which("loopx"),
        LOOPX_OAR_HOST_DIR=str(state / "oar"),
        LOOPX_CODEX_HOME=str(state / "profile"),
        LOOPX_SHARED_SKILLS=str(state / "skills"),
        LOOPX_WAKE_LOG_DIR=str(state / "logs" / "wakes"),
        LOOPX_GOAL_ID="benchmark-goal",
        LOOPX_AGENT_ID="benchmark-agent",
        LOOPX_PROJECT=str(work),
        LOOPX_TASK_DOC=str(work / "instruction.md"),
        LOOPX_REGISTRY=str(work / "control" / "registry.json"),
        LOOPX_RUNTIME_ROOT=str(work / "control" / "runtime"),
        LOOPX_EXECUTION_MODE=arm,
        LOOPX_TASK_ENTRY="seeded-todo",
        LOOPX_CODEX_SANDBOX="workspace-write",
        LOOPX_WEB_SEARCH="disabled",
        LOOPX_BENCHMARK_WORKLOAD_CLASS="systems_reasoning",
        LOOPX_VALIDATION_COMMAND_JSON=json.dumps(
            ["node", "--check", "final.mjs"] if arm == "turn" else []
        ),
        MODEL_NAME=model,
        REASONING_EFFORT=effort,
        LOOPX_USAGE_PING="0",
    )


def bootstrap(env):
    if env["LOOPX_EXECUTION_MODE"] == "plain":
        return
    goal, agent = env["LOOPX_GOAL_ID"], env["LOOPX_AGENT_ID"]

    def call(action, *args):
        cmd = [
            env["LOOPX_CLI"],
            "--format",
            "json",
            "--registry",
            env["LOOPX_REGISTRY"],
            "--runtime-root",
            env["LOOPX_RUNTIME_ROOT"],
            *action.split(),
            "--goal-id",
            goal,
            *args,
        ]
        result = subprocess.check_output(
            cmd, env=env, cwd=env["LOOPX_PROJECT"], timeout=90
        )
        if json.loads(result).get("ok") is not True:
            raise RuntimeError(action)

    call(
        "bootstrap",
        "--project",
        ".",
        "--objective",
        "Build and submit a local session retriever per instruction.md",
        "--goal-doc",
        env["LOOPX_TASK_DOC"],
        "--adapter-kind",
        "read_only_project_map_v0",
        "--adapter-status",
        "connected-read-only",
        "--write-scope",
        "**",
        "--no-global-sync",
    )
    call(
        "configure-goal",
        "--registered-agent",
        agent,
        "--boundary-authority-scope",
        "**",
        "--boundary-authority-source",
        "benchmark-workspace",
        "--boundary-authority-decision-id",
        "trial-workspace",
        "--execution-replan-after-turns",
        "6",
        "--agent-work-mode",
        agent + "=active",
        "--execute",
    )
    call(
        "todo add",
        "--role",
        "agent",
        "--text",
        "[P0] Complete instruction.md now. Run node submit.mjs final before the single deadline.",
        "--task-class",
        "advancement_task",
        "--action-kind",
        "benchmark_task",
        "--claimed-by",
        agent,
        "--status",
        "open",
        "--execute",
    )


def usage(profile):
    # Native token events are cumulative. Never add every partial snapshot.
    sessions = list((profile / "sessions").rglob("*.jsonl"))
    totals = dict(input_tokens=0, cached_input_tokens=0, output_tokens=0)
    calls = 0
    for path in sessions:
        last = None
        try:
            with path.open() as stream:
                for line in stream:
                    event = json.loads(line)
                    payload = event.get("payload") or {}
                    if event.get("type") == "response_item" and payload.get("type") in (
                        "function_call",
                        "custom_tool_call",
                    ):
                        calls += 1
                    if payload.get("type") == "token_count" and payload.get("info"):
                        last = payload["info"].get("total_token_usage")
            if not last or any(
                type(last.get(k)) is not int or last[k] < 0 for k in totals
            ):
                return None
            for key in totals:
                totals[key] += last[key]
        except (OSError, ValueError):
            return None
    return dict(totals, tool_calls=calls, sessions=len(sessions)) if sessions else None


def execute(args):
    source = args.source.resolve()

    def git(*cmd):
        return subprocess.check_output(["git", "-C", source, *cmd], text=True).strip()

    if git("rev-parse", "HEAD") != args.revision or git("status", "--porcelain"):
        raise ValueError("expected a clean pinned LoopX checkout")
    run = args.run.resolve()
    if run.is_relative_to(source) or run.is_relative_to(build.bench.ROOT):
        raise ValueError("run outside both checkouts")
    state = run / "state"
    # Keep the public solver copy separate from the operator directory.
    work = args.workspace.resolve()
    if run.is_relative_to(work) or any(
        work.is_relative_to(p) for p in (source, build.bench.ROOT)
    ):
        raise ValueError("use a new external solver directory")
    env = settings(args.arm, source, work, state, args.model, args.effort)
    if not env["CODEX_BIN"] or not env["LOOPX_CLI"]:
        raise ValueError("activate LoopX and install Codex")
    if args.auth.resolve().is_relative_to(work) or not args.auth.is_file():
        raise ValueError("external Codex login required")
    if args.arm == "turn":
        pin = json.loads((source / "package.json").read_text())["dependencies"][
            "@botiverse/oar"
        ]
        manifest = source / "node_modules/@botiverse/oar/package.json"
        if not manifest.is_file() or json.loads(manifest.read_text())["version"] != pin:
            raise ValueError("install the pinned OAR with npm ci in LoopX")
    subprocess.run(
        ["docker", "image", "inspect", build.IMAGE],
        check=True,
        stdout=subprocess.DEVNULL,
        timeout=15,
    )
    cli_version = subprocess.check_output(
        [env["CODEX_BIN"], "--version"], text=True, timeout=15
    ).strip()
    autonomous.prepare(run, work, args.seconds)
    home = Path(env["LOOPX_CODEX_HOME"])
    home.mkdir(mode=0o700, parents=True)
    if args.arm != "plain":
        shutil.copytree(source / "skills", state / "skills")
    if args.arm == "heartbeat":
        shim = state / "codex"
        shutil.copyfile(Path(__file__).with_name("heartbeat_codex.sh"), shim)
        shim.chmod(0o700)
        env.update(
            BUILDER_CODEX=env["CODEX_BIN"],
            CODEX_BIN=str(shim),
            LOOPX_EFFECT_RUNTIME_TRANSPORT="stdio",
        )
    bootstrap(env)
    auth = home / "auth.json"
    auth.symlink_to(args.auth.resolve())
    try:
        with (run / "worker.log").open("xb") as log:
            trial = autonomous.Trial(
                run,
                work,
                args.seconds,
                dict(
                    arm=args.arm,
                    revision=args.revision,
                    codex=cli_version,
                    model=args.model,
                    effort=args.effort,
                    entry=env["LOOPX_TASK_ENTRY"],
                ),
            )
            env["LOOPX_CODEX_TURN_TIMEOUT_SEC"] = str(trial.left())
            with subprocess.Popen(
                [sys.executable, "-P", "-m", "benchmark.runtime.worker"],
                cwd=work,
                env=env,
                stdout=log,
                stderr=log,
            ) as proc:
                try:
                    final = trial.collect(lambda: proc.poll() is None)
                    with suppress(subprocess.TimeoutExpired):
                        proc.wait(timeout=trial.left())
                finally:
                    if proc.poll() is None:
                        proc.terminate()
            trial.record("worker_exit", code=proc.returncode, usage=usage(home))
    finally:
        auth.unlink(missing_ok=True)
    if not final:
        raise RuntimeError("no timely final, inspect private worker log")
    grade = build.submit(run, "final", final, autonomous=True)
    return dict(grade, arm=args.arm, worker_exit=proc.returncode, events=trial.events)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("run", "workspace", "source", "auth"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--arm", choices=("plain", "turn", "heartbeat"), required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--effort", default="high")
    parser.add_argument("--seconds", default=1200, type=int)
    print(json.dumps(execute(parser.parse_args())))

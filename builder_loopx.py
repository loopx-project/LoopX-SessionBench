"""Local cooperative public rehearsal using LoopX's benchmark worker."""

import argparse
from contextlib import suppress
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import time
from urllib.parse import urlsplit

import autonomous
import build_retriever as build


def settings(arm, source, work, state, model, effort):
    # Start with a clean profile, including the plain control. Never use
    # default Goal discovery, inherited provider overrides or global sync.
    return dict(
        PATH=os.environ["PATH"],
        HOME=str(state),
        PYTHONPATH=str(source),
        PYTHONSAFEPATH="1",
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
        LOOPX_CODEX_SANDBOX="workspace-write",
        LOOPX_WEB_SEARCH="disabled",
        LOOPX_VALIDATION_COMMAND_JSON=json.dumps(
            ["node", "--check", "retriever.mjs"] if arm == "turn" else []
        ),
        MODEL_NAME=model,
        REASONING_EFFORT=effort,
        LOOPX_USAGE_PING="0",
    )


def configure(env, args):
    from benchmark.runtime import codex, scheduler

    if any(
        not Path(m.__file__).resolve().is_relative_to(Path(env["PYTHONPATH"]).resolve())
        for m in (codex, scheduler)
    ):
        raise RuntimeError("loaded LoopX runner does not match source checkout")

    env[codex.LOOPX_BENCHMARK_WORKLOAD_CLASS_ENV] = (
        codex.resolve_benchmark_workload_class(args.workload_class, env={})
    )
    if args.allow_frontier_model:
        env[codex.LOOPX_BENCHMARK_ALLOW_FRONTIER_MODELS_ENV] = (
            codex.format_frontier_allowlist_env(
                codex.resolve_benchmark_frontier_allowlist(
                    args.allow_frontier_model, env={}
                )
            )
        )
    codex.enforce_benchmark_model_routing_guard(
        env["MODEL_NAME"],
        effort=env["REASONING_EFFORT"],
        env=env,
    )
    execution = codex.Execution(
        mode=args.arm,
        task_entry=args.task_entry,
        context=args.iteration_context,
        context_delivery=args.context_delivery,
        sandbox=env["LOOPX_CODEX_SANDBOX"],
        validation_command=json.loads(env["LOOPX_VALIDATION_COMMAND_JSON"]),
        timeout_seconds=args.turn_timeout,
    )
    reserve = scheduler.phase_work_reserve(execution.mode)
    if args.seconds <= 0 or (
        args.turn_timeout is not None
        and args.seconds + reserve <= args.turn_timeout + 150
    ):
        raise ValueError("insufficient phase budget for runner cleanup")
    if not execution.uses_loopx and args.replan_after_turns is not None:
        raise ValueError("replanning requires LoopX")
    env.update(
        LOOPX_TASK_ENTRY=execution.task_entry,
        LOOPX_ITERATION_CONTEXT=execution.context,
        LOOPX_CONTEXT_DELIVERY=execution.context_delivery,
    )
    return reserve, args.replan_after_turns or codex.DEFAULT_REPLAN_AFTER_TURNS


def bootstrap(env, replan):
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
        "Build and improve a session retriever within the work budget per instruction.md",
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
        str(replan),
        "--agent-work-mode",
        agent + "=active",
        "--execute",
    )
    if env["LOOPX_TASK_ENTRY"] != "seeded-todo":
        return
    call(
        "todo add",
        "--role",
        "agent",
        "--text",
        "[P0] Follow instruction.md. Save a candidate early and use the work budget to improve and validate it.",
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


def usage(profile, expected=None):
    # Native token events are cumulative. Never add every partial snapshot.
    sessions = list((profile / "sessions").rglob("*.jsonl"))
    totals = dict(input_tokens=0, cached_input_tokens=0, output_tokens=0)
    calls = 0
    route_matches = True
    for path in sessions:
        last = None
        contexts = 0
        try:
            with path.open() as stream:
                for line in stream:
                    event = json.loads(line)
                    payload = event.get("payload") or {}
                    if event.get("type") == "turn_context":
                        contexts += 1
                        if (
                            expected
                            and (payload.get("model"), payload.get("effort"))
                            != expected
                        ):
                            route_matches = False
                    if event.get("type") == "response_item" and payload.get("type") in (
                        "function_call",
                        "custom_tool_call",
                    ):
                        calls += 1
                    if payload.get("type") == "token_count" and payload.get("info"):
                        last = payload["info"].get("total_token_usage")
            if contexts == 0:
                route_matches = False
            if not last or any(
                type(last.get(k)) is not int or last[k] < 0 for k in totals
            ):
                return None
            for key in totals:
                totals[key] += last[key]
        except (OSError, ValueError):
            return None
    if expected:
        totals["route_matches"] = route_matches
    return dict(totals, tool_calls=calls, sessions=len(sessions)) if sessions else None


def launch(trial, env, state, reserve, turn_timeout, log):
    from benchmark.runtime.scheduler import worker_command

    work = trial.work
    # One phase, including planning. Show the solver the work cutoff.
    cutoff = time.time() + trial.left()
    env["LOOPX_PHASE_DEADLINE_EPOCH"] = str(cutoff)
    if not trial.left():
        raise TimeoutError("budget exhausted during setup")
    if turn_timeout is not None:
        env["LOOPX_CODEX_TURN_TIMEOUT_SEC"] = str(turn_timeout)
    if env["LOOPX_TASK_ENTRY"] == "loopx-planned":
        # The planner saves proposals beside this path. Give it a writable
        # task directory and check the worker's independent receipt below.
        result = work / "control" / "plan.json"
        result.parent.mkdir(exist_ok=True)
        subprocess.run(
            [sys.executable, "-m", "benchmark.runtime.worker"],
            cwd=work,
            env=env | dict(LOOPX_TASK_STAGE="plan", LOOPX_PLANNING_RESULT=str(result)),
            stdout=log,
            stderr=log,
            check=True,
            timeout=trial.left() + 30,
        )
        plan = json.loads(result.read_text())
        receipts = list(Path(env["LOOPX_WAKE_LOG_DIR"]).glob("wake-*/receipt.json"))
        if (
            len(receipts) != 1
            or json.loads(receipts[0].read_text()).get("planning") != plan
            or plan.get("state_readback_verified") is not True
            or plan.get("status") != "ready"
            or not plan.get("todo_ids")
        ):
            raise RuntimeError("planning did not yield verified, ready Todos")
        trial.record("plan_verified", todos=len(plan["todo_ids"]))
    # Only execution subtracts a runner reserve. Keep that allowance
    # outside the operator's immutable work window for every arm.
    env["LOOPX_PHASE_DEADLINE_EPOCH"] = str(cutoff + reserve)
    timeout = trial.left()
    if timeout <= 0:
        raise TimeoutError("budget exhausted before execution")
    if turn_timeout is not None:
        timeout = min(timeout, turn_timeout)
        env["LOOPX_CODEX_TURN_TIMEOUT_SEC"] = str(timeout)
    command = worker_command(
        env,
        python=sys.executable,
        source=env["PYTHONPATH"],
        state_file=str(state / "scheduler.json"),
        host_timeout=timeout,
    )
    if "--wake-cmd" in command:
        # Let the submitting wake finish writeback, without starting another
        # model call after the operator has frozen the final module.
        wake = command.index("--wake-cmd") + 1
        stop = int(command[command.index("--wake-stop-exit-code") + 1])
        sealed = shlex.quote(str(trial.run / "final.mjs"))
        command[wake] = f"if test -f {sealed}; then exit {stop}; fi; " + command[wake]
    trial.record("execution")
    with subprocess.Popen(command, cwd=work, env=env, stdout=log, stderr=log) as proc:
        try:
            final = trial.collect(lambda: proc.poll() is None)
            # Allow the submitting wake to finish its product writeback.
            with suppress(subprocess.TimeoutExpired):
                proc.wait(timeout=45)
        finally:
            if proc.poll() is None:
                trial.record("controller_stop")
                proc.terminate()
    return final, proc.returncode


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
    if args.auth:
        if args.auth.resolve().is_relative_to(work) or not args.auth.is_file():
            raise ValueError("external Codex login required")
    else:
        url = os.environ.get("OPENAI_BASE_URL", "")
        key = os.environ.get("OPENAI_API_KEY")
        endpoint = urlsplit(url)
        if (
            not key
            or not endpoint.hostname
            or endpoint.username is not None
            or endpoint.query
            or endpoint.fragment
            or not (
                endpoint.scheme == "https"
                or (endpoint.scheme == "http" and endpoint.hostname == "127.0.0.1")
            )
        ):
            raise ValueError(
                "HTTPS or local IPv4 loopback endpoint and API key required"
            )
        env.update(OPENAI_BASE_URL=url, OPENAI_API_KEY=key)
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
    sys.path.insert(0, str(source))
    reserve, replan = configure(env, args)
    autonomous.prepare(run, work, args.seconds, fixed_window=True)
    home = Path(env["LOOPX_CODEX_HOME"])
    home.mkdir(mode=0o700, parents=True)
    if args.arm != "plain":
        from loopx.slash_command_install import materialize_loopx_entry_skill
        from loopx.capabilities.project_skill_delivery import (
            classify_host_skill_sources,
        )

        skills = state / "skills"
        skills.mkdir()
        for name in classify_host_skill_sources(source / "skills")[
            "deliverable_skill_ids"
        ]:
            shutil.copytree(source / "skills" / name, skills / name)
        materialize_loopx_entry_skill(
            skills_dir=skills, execute=True, cli_bin=env["LOOPX_CLI"]
        )
        if not (skills / "loopx/SKILL.md").is_file():
            raise RuntimeError("missing LoopX entry skill")
        shim = state / "codex"
        shutil.copyfile(Path(__file__).with_name("heartbeat_codex.sh"), shim)
        shim.chmod(0o700)
        env.update(
            BUILDER_CODEX=env["CODEX_BIN"],
            CODEX_BIN=str(shim),
            LOOPX_EFFECT_RUNTIME_TRANSPORT="stdio",
        )
    auth = home / "auth.json"
    if args.auth:
        auth.symlink_to(args.auth.resolve())
    try:
        with (run / "worker.log").open("xb") as log:
            trial = autonomous.Trial(
                run,
                work,
                args.seconds,
                dict(
                    arm=args.arm,
                    fixed_window=True,
                    api=not args.auth,
                    revision=args.revision,
                    codex=cli_version,
                    model=args.model,
                    allow_frontier_model=args.allow_frontier_model,
                    workload=env["LOOPX_BENCHMARK_WORKLOAD_CLASS"],
                    effort=args.effort,
                    entry=env["LOOPX_TASK_ENTRY"],
                    context=env["LOOPX_ITERATION_CONTEXT"],
                    delivery=env["LOOPX_CONTEXT_DELIVERY"],
                    reserve=reserve,
                    replan=replan if args.arm != "plain" else None,
                    turn_timeout=args.turn_timeout,
                ),
            )
            code = None
            try:
                bootstrap(env, replan)
                final, code = launch(trial, env, state, reserve, args.turn_timeout, log)
            finally:
                counters = usage(home, (args.model, args.effort))
                trial.record("worker_exit", code=code, usage=counters)
    finally:
        auth.unlink(missing_ok=True)
    if not final:
        raise RuntimeError("no timely final, inspect private worker log")
    if not counters or not counters["route_matches"]:
        raise RuntimeError(
            "missing usage or unverified model/effort across native sessions"
        )
    grade = build.submit(run, "final", final, autonomous=True)
    return dict(grade, arm=args.arm, worker_exit=code, events=trial.events)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("run", "workspace", "source"):
        parser.add_argument("--" + name, type=Path, required=True)
    login = parser.add_mutually_exclusive_group(required=True)
    login.add_argument("--auth", type=Path)
    login.add_argument(
        "--api",
        action="store_true",
        help="Use OPENAI_BASE_URL and OPENAI_API_KEY for a Responses provider",
    )
    parser.add_argument("--revision", required=True)
    parser.add_argument("--arm", choices=("plain", "turn", "heartbeat"), required=True)
    parser.add_argument("--task-entry", choices=("loopx-planned", "seeded-todo"))
    parser.add_argument("--iteration-context", choices=("fresh", "resume"))
    parser.add_argument("--context-delivery", choices=("on", "off"))
    parser.add_argument("--replan-after-turns", type=int, choices=range(1, 7))
    parser.add_argument("--turn-timeout", type=int)
    parser.add_argument("--model", required=True)
    parser.add_argument(
        "--workload-class", help="LoopX workload policy, e.g. systems_reasoning"
    )
    parser.add_argument("--allow-frontier-model", action="append", default=[])
    parser.add_argument("--effort", default="high")
    parser.add_argument("--seconds", default=1200, type=int)
    print(json.dumps(execute(parser.parse_args())))

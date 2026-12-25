# Build a session history tool

**母题**　如何让刚接手的 Agent 自主探索长期工程历史，弄清当时为什么这样做、哪些约束仍然有效，接着把工作做好，少走弯路？一位 Agent 开发工具，另一位 Agent 在全新会话中自由使用它。

**本轮怎么测**　每个题族有两份历史，只有一条关键观测不同。两边都修好代码并选对验证项才算一对成功。Top‑5 只用于开发和诊断。[设计、验收树和运行步骤](AGENTIC_RETRIEVAL_RFC.zh-CN.md)。

## Assign whole families

Run `python3 build_retriever.py groups`. The [assignment](../challenges/build-retriever/groups.json) selects families for this challenge only. A task's Core, Long or Native panel describes its data. Dimensions describe decision skills. Its family controls overlap. The stage controls who sees it and when. All versions, including short and long variants, move together. Keep the connected groups in [open evaluation](OPEN_EVALUATION.md) together even if they have different family names.

| Stage | What the engineer receives | Operator action |
|---|---|---|
| Develop | Instructions, starter, local check, labeled histories | Allow unrestricted local iteration inside the workspace |
| Checkpoint | Aggregate scores only, once | Seal the module, evaluate fresh families and return only stdout |
| Final | No feedback before both artifacts are frozen | Compare both builds and reference baselines on the same remaining families |

New families start unassigned. A new sibling inherits its family's stage. Before a new cohort, inspect the family roster, panels, dimensions, shared fixes and source overlap. Record the commit and run fingerprint. Changing tasks during a run invalidates it. The default grouping is a **public rehearsal**. Previously exposed data cannot qualify as private confirmation. For confirmation use an isolated operator copy with new, authorized family groups and keep that assignment private.

## Run one challenge

Use a trusted checkout, Python 3.11+, Docker and the pinned Node image. Pull once before going offline. Keep the run directory private.

```bash
docker pull node:24.21.0-bookworm@sha256:3d27e5c11e5786e309ec3e03f93ae536eb36e6e5eb3714d5eb3300a36157add0
run=.local/build-01
python3 build_retriever.py init "$run"
```

Copy **only** the workspace contents into a disposable, offline Node 24 environment. Give the agent [the brief](../challenges/build-retriever/instruction.md) and shell access there. No checkout, Docker socket, other splits, prior chats or judge output. Fix the same model, effort and two stage budgets before comparing engineers. Suggested pilot budget per phase is 40 shell calls, 600 seconds and 16,000 returned characters per call. Record time, tool calls and cache-aware token usage outside the solver. Keep its workspace and notes for the second phase.

Copy the submitted regular file back as `first.mjs`. Review the source for embedded answers, external I/O and fixture detection. Use the operator commands below at the respective handoffs. After the checkpoint give the engineer the aggregate JSON, ask which design to test and collect `last.mjs`. Preserve all negative results.

```bash
python3 build_retriever.py checkpoint "$run" first.mjs
# Resume the same engineering task, then collect the final artifact.
python3 build_retriever.py final "$run" last.mjs
```

Each module receives a single unlabeled history per fresh container. Only the operator has the judgment. The five-event answer budget measures the delivered retriever at a fixed cutoff. The engineer can explore the development set freely. Review submissions before execution. This is a cooperative research harness. Never run untrusted submissions on a sensitive host.

Within that diagnostic compare complete families first, then the mean of per-family evidence recall. Within a family average the individual case recalls. A family needs every variant complete. Empty, invalid, timed out or crashing outputs cannot earn credit. Recent, literal and BM25 (query plus handoff) run on the same cases. The operator retains per-case diagnostics under each stage, including source family, panel and dimensions. A checkpoint score and a final score use different panels. Use the final replay of both builds for longitudinal change.

Each operator detail row includes the [report group](PANELS.md#reporting-short-native-histories). Keep short Native replays visible when inspecting failures. They still count toward complete-family coverage. That aggregate measures the entire assigned roster and cannot stand in for long-history retrieval. Neither the module input nor the aggregate checkpoint feedback receives these labels.

Freeze each final artifact before looking at any final diagnostic. Evaluate **every** delivered product on the [same executable pairs](AGENTIC_RETRIEVAL_RFC.md#run-the-public-pilot). Never select a winner from the fixed-query panel.

## External evaluation packs

Use a reviewed, data-only release outside the public checkout. Keep the
operator run outside both repositories. Pin both commits. The release root
contains only `groups.json` and `tasks/<slug>/` with the four standard task
files. The manifest maps exactly `checkpoint` and `final` to disjoint,
nonempty arrays of family IDs. The operator must independently review
rights, redaction and shared origins. Exact text checks cannot detect
reconstructed siblings or translations.

```bash
python3 build_retriever.py groups --pack "$PACK"
python3 build_retriever.py init "$RUN" --pack "$PACK"
python3 build_retriever.py checkpoint "$RUN" first.mjs --pack "$PACK"
python3 build_retriever.py final "$RUN" last.mjs --pack "$PACK"
```

The development workspace always uses public examples. Supplying a pack
replaces both evaluation stages. The fingerprint binds the pack contents,
so an omitted, changed or invalid pack after initialization cannot silently
fall back to public scores. Inspect groups and per-case reports only on
the operator machine. Do not grant solvers repository access or pass an
external pack into public CI. Use disposable synthetic fixtures for tests.

## Autonomous

在一个总时限内，Agent 自行决定何时查分，也可以直接交卷。查分最多一次，计时不会暂停。最后必须明确提交。超时不自动选取开发版本或阶段版本。

For a cooperative trial on a disposable POSIX machine, prepare Docker as above.
Use two new sibling directories and expose **only** the workspace to the engineer.
The external launcher must stop the solver at submission or timeout. Keep operator
stdout private. For a sealed trial share the workspace through an isolated guest
with a synchronized clock. Never share the operator directory or credentials.

```bash
python3 autonomous.py "$RUN" "$WORKSPACE" --seconds 1200
```

The clock starts at workspace readiness. Launch the solver with
`instruction.md`. It can use the following commands inside that workspace.

| Command | Effect |
|---|---|
| `node submit.mjs status` | Show approximate seconds left |
| `node submit.mjs checkpoint` | Queue one snapshot and wait for candidate aggregates only |
| `node submit.mjs final` | Queue an irrevocable snapshot and finish |

The single checkpoint panel allows one look. Repeated looks would turn it into
development data. All planning, tools, waiting and edits consume the same wall
budget. The operator accepts snapshots it reads **before** its monotonic
deadline. Leave a margin for polling and grading. A final can arrive while
grading is in progress. No feedback follows a final. Final scoring is offline.
If both builds exist, compare them on final families. Without a checkpoint,
report only final performance and baselines. Never impute a gain of zero.

Keep `started.json`, `events.jsonl` and stage reports private. Preserve failed
attempts. Record delivery rate as well as scores, time to first feedback,
remaining time at submission, tool and token usage. Report a timeout as a
missed delivery. Separate setup or inference faults from agent failures.
An interruption ends that attempt. Retain its directory and start a new run.
The optional `--pack` takes the same external release described above. The
solver still sees only public development data. Keep fixed and autonomous
cohorts separate.

## Compare LoopX builder harnesses

这里评测 Agent 如何开发检索器。固定模型、任务、查分机会和总预算，分别比较 Turn 与 heartbeat，以及同一框架下自主规划和预置任务的差别。交卷后由[独立接手流程](AGENTIC_RETRIEVAL_RFC.md#run-the-public-pilot)验收每份成品。

| Run | CLI selection | Initial work | Dispatch |
|---|---|---|---|
| Plain | `--arm plain` | Engineering brief | Direct Codex |
| Turn | `--arm turn` | LoopX planning | Scheduled Turn |
| Heartbeat | `--arm heartbeat` | LoopX planning | Scheduled heartbeat |
| Turn without initial planning | `--arm turn --task-entry seeded-todo` | One generic Todo | Scheduled Turn |
| Heartbeat without initial planning | `--arm heartbeat --task-entry seeded-todo` | One generic Todo | Scheduled heartbeat |

The local adapter imports `Execution`, `DEFAULT_REPLAN_AFTER_TURNS`,
`phase_work_reserve` and `worker_command` from the
[pinned LoopX checkout](https://github.com/loopx-project/loopx/tree/main/benchmark/runtime).
Use a clean checkout with its Python environment, Node 24 and `npm ci` for
the pinned OAR dependency. Install Codex CLI, Git and the Docker image above.
Choose an available model and a dedicated benchmark login. For a Responses
endpoint, replace `--auth "$AUTH_FILE"` with `--api` below. Supply
`OPENAI_BASE_URL` and `OPENAI_API_KEY` in the operator process only.
Use HTTPS or a trusted IPv4 loopback adapter with an ephemeral local token.
The API path uses no login link. Keep the same provider and model across arms.
Use new directories outside both repositories.

```bash
export PATH="$LOOPX/.venv/bin:$PATH"
run_builder() {
  name=$1
  shift
  python builder_loopx.py --source "$LOOPX" --revision "$PIN" \
    --model "$MODEL" --effort high --auth "$AUTH_FILE" --seconds 1200 \
    --run "$TRIALS/$name" --workspace "$SOLVERS/$name" "$@"
}
run_builder plain --arm plain
run_builder turn --arm turn
run_builder heartbeat --arm heartbeat
run_builder turn-seeded --arm turn --task-entry seeded-todo
run_builder heartbeat-seeded --arm heartbeat --task-entry seeded-todo
```

**Configuration.** Omitted task entry, iteration context and context delivery
follow the pinned runtime. At the tested revision, Turn and heartbeat use
`loopx-planned`, resume and a six-effective-Turn replan threshold. Heartbeat
also uses context delivery. Override with `--task-entry`, `--iteration-context`,
`--context-delivery`, `--replan-after-turns` or `--turn-timeout`. See `--help`.
Preseeding skips only initial planning. The product can still replan. Plain
has no Goal. Read the resolved settings in `started.json` for every trial.

**Model pin.** Supply the exact native model and effort once. Worker startup
uses the runtime's ordinary workload default unless you explicitly request
`--workload-class systems_reasoning` or another workload. Strict studies may
pass a reviewed `--allow-frontier-model` override on older pins. No automatic
substitution. Each native session must report the requested model and effort
in its turn contexts. Missing or conflicting evidence keeps the frozen artifact
out of scoring. This checks the reported route, not the provider's backend.

**Fixed work window.** The five builder arms measure what an engineer can
deliver under the same wall-time limit. Set `--seconds` once for every arm
(default 1,200). Bootstrap, planning, scheduler admission, all wakes and
waiting for feedback consume that budget. The runtime's cleanup reserve sits
outside it. A per-wake limit never resets the clock.

| Builder command | Operator behavior |
|---|---|
| `node submit.mjs status` | Report approximate time left |
| `node submit.mjs save` | Replace the candidate without scoring it. Keep working. |
| `node submit.mjs checkpoint` | Request a single aggregate on a separate panel. Keep working. |

This protocol differs from the standalone autonomous trial above. There is
no `final` command in the builder workspace. At the deadline the operator
uses the last save it collected in time. An early worker exit ends collection
for that run. Report unused time. A checkpoint or an unsaved edit cannot
replace a missing candidate. The last saved version can regress. Never pick
the highest scoring version after looking at final judgments.

The scheduler checks the frozen file before another wake. The worker can
take up to 45 seconds for writeback without changing the submission. Record
interrupted writeback separately. Only grade after collection and model checks.
For a time curve, predeclare observation times and replay the most recent
save at each point offline. Count missing saves as missing deliveries.

**Local execution.** This path runs the shared workers and scheduler on a
disposable POSIX host. It uses workspace-write, disabled web search, stdio and
fresh skill, registry and runtime state. Heartbeat gets narrow write access for
decision capture and context hooks. Turn checks syntax of the current module
at intermediate steps. Only the external evaluator scores a sealed submission.
A CLI wrapper must support resume. Pass fresh-only flags such as
`--no-subagents` only to the initial invocation. Check proxy settings in an
isolated login and use the same wrapper across all five arms.

**Public rehearsal only.** Workspace-write permits host reads. The temporary
login link and other host files may be accessible. Keep unrelated projects,
sensitive data and hidden panels off the machine. Use the isolated external
protocol for confirmation. Never publish profiles, logs or trial directories.

**Audit.** For a planned run require a verified ready plan matching the worker
receipt before execution. Inspect `state/logs/wakes/*/receipt.json`, distinguish
planning from execution and count actual wakes. The scheduler can stop after
one wake. Do not infer replans from the configured threshold. Preserve failures,
replacements and missing deliveries. A zero exit alone does not imply delivery.
Report checkpoint and final artifacts on the same final families, wall time
to each save, freeze and worker exit, uncached input, cached input, output and tool
calls. The exit event uses the last cumulative counters per native session.
Missing usage is unknown. Repeat across seeds and fresh panels before drawing
conclusions about harnesses.

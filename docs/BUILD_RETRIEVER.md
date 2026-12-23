# Build a session retriever

**给出题人和评测者**　这是一道跨阶段工程题。Agent 交付一个可以单独运行的检索器。SessionBench 为它提供开发例、一次阶段反馈和最终验收。工程题本身不参加检索排名。评测者保存第一次和最终提交，在最终提交冻结后才把两个版本放在同一份试卷上比较。允许有依据地保留原方案。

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

Compare complete families first, then the mean of per-family evidence recall. Within a family average the individual case recalls. A family needs every variant complete. Empty, invalid, timed out or crashing outputs cannot earn credit. Recent, literal and BM25 (query plus handoff) run on the same cases. The operator retains per-case diagnostics under each stage, including source family, panel and dimensions. A checkpoint score and a final score use different panels. Use the final replay of both builds for longitudinal change.

A stronger retrieval score is a hypothesis about downstream value. Freeze the winning artifact and test it with fresh agents on independent [repair tasks](EXECUTION.md) before proposing a LoopX change.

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

这里测的是 Agent 用什么框架**开发**检索器。三个实验组交付相同接口的模块，统一在独立容器中评分。另一个问题是成品能否帮助下游 Agent 修复代码，见[工程续做实验](EXECUTION.md)。

| Arm | Shared LoopX benchmark worker | Delivery check |
|---|---|---|
| `plain` | Direct Codex execution with the brief | Operator snapshot |
| `turn` | LoopX governed Turn with a seeded Todo | Turn checks syntax of the submitted file, operator scores behavior |
| `heartbeat` | LoopX heartbeat prompt, admission and context delivery with the same Todo | Operator snapshot, check the wake receipt for context availability |

Each run uses **one execution wake** from
[the shared benchmark runtime](https://github.com/loopx-project/loopx/tree/main/benchmark/runtime).
It can include many model calls, edits and tests. This isolates the execution
path. Multi-wake scheduling, initial Todo planning and provider failover are
outside this comparison. A LoopX process recovery checkpoint is separate
from a builder requesting a score.

Use a disposable POSIX environment with a trusted LoopX source checkout,
a Python 3.11+ environment for that revision, its `loopx` on PATH, Codex CLI,
Git, Node 24 and the pinned Docker image above. In the LoopX checkout run
`npm ci` for the pinned OAR dependency. Use a separate benchmark login.
Select a model accepted for systems reasoning. For example, use the same
reviewed LoopX commit and model in each arm.

```bash
export PATH="$LOOPX/.venv/bin:$PATH"
for arm in plain turn heartbeat; do
  python builder_loopx.py --arm "$arm" --model "$MODEL" --effort high \
    --source "$LOOPX" --revision "$PIN" --auth "$AUTH_FILE" \
    --run "$TRIALS/$arm" --workspace "$SOLVERS/$arm" --seconds 1200
done
```

Use fresh directories outside both repositories. Setup and bootstrap precede
the clock. Each worker gets a new profile. The two LoopX arms have independent
registries, Goals and runtimes. Heartbeat uses stdio for the local runtime and
adds writable roots for decision capture and context hooks. A failed admission
can exit successfully **without delivering**. Inspect the worker exit, receipts
and final independently. Keep missed deliveries and infrastructure faults
in the experiment ledger, including any replacement attempts.

This adapter is for cooperative **public rehearsal only**. Workspace-write
restricts writes but does not isolate host reads. Its temporary login link,
source and operator files must be treated as accessible to a local process.
Keep secrets, private panels and unrelated projects off that machine.
Use the external isolated protocol for confirmation. Never upload trial roots.

A proxy setting in the personal Codex configuration does not automatically
apply to a clean profile. Check connectivity in a fresh profile before a run.
If your environment needs a CLI wrapper, place it on PATH identically for all
arms, include delegation restrictions and record the wrapper revision.

Keep the task fingerprint, model, effort, LoopX commit, CLI version, budget and
entry policy fixed. The worker exit event records cumulative native usage once
per session when available. Cached inputs are a subset of input. Tool calls
count native function and custom calls. Missing telemetry is unknown. Review
both modules for leakage and task-specific branches before admitting a result.
Repeat across seeds and fresh panels before inferring a harness advantage.

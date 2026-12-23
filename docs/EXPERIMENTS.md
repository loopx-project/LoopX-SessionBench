# Compare agent workflows

**中文**　固定查询衡量召回，受控查询比较有限预算下的决策，原生工具实验检验 Agent 自主完成工程任务的能力。每次改检索器先在开发集诊断，再冻结实现，最后用独立 Agent 在同一组工程题上和原生版本配对比较。保留无历史与自由读历史两个对照。

## Register the comparison before assigning agents

| Series | Entry point | Evidence access | Primary result |
|---|---|---|---|
| Fixed | `bench.py compare` | Same query for recency, literal, BM25, optional sess and Obelisk | Chain coverage at five, per panel |
| Controlled | `explore.py` | Agent chooses queries, five hits each, freeze number of rounds | [Paired decisions](METRICS.md) |
| State | `native.py TASK state` | Starting code only | Regression and priority choice |
| Free | `native.py TASK free` | Script the complete chronological file | Paired verified delivery |
| Native sess | `native.py TASK sess --source LOOPX` | Workbench retrieval API via local sess command | Paired verified delivery |
| Native Obelisk | `native.py TASK obelisk --source PACKAGE` | Installed CLI including JS queries | Paired verified delivery |
| Candidate | Separate frozen revision of one arm | State any added index, context, tools and query budget | Paired gains, losses, ties and cost against its parent |

Keep a private run sheet with one preassigned row per family, view, arm and repetition. Freeze source and dependency revisions, image, instructions, model, effort, budgets and randomization seed. Group shared origins per [open evaluation](OPEN_EVALUATION.md). Never pool different series. Keep development families separate from fresh confirmation families. Use another arm for combined raw and native access. Count build time separately.

## Operate a single trial

Generate the [offline Docker tasks](EXECUTION.md) first. Use trusted local exports, Docker images and pinned dependencies only. Use Python 3.11+, a clean LoopX checkout with Node 24 compatible daemon sources, and the installed package directory for Obelisk CLI 0.5.0. No agent needs host access.

```bash
npm install --prefix .local/tools --ignore-scripts @obelisk-apps/cli@0.5.0
export SESSIONBENCH_LOOPX=../loopx-source
export SESSIONBENCH_OBELISK_PACKAGE=.local/tools/node_modules/@obelisk-apps/cli
export SESSIONBENCH_NATIVE_TASK=$(find .local/exec-01/adoption-canary -mindepth 1 -maxdepth 1 -type d | head -1)
python3 -m unittest -v test_native
python3 native.py "$SESSIONBENCH_NATIVE_TASK" sess --source "$SESSIONBENCH_LOOPX"
```

The operator connects a fresh agent to stdin/stdout only. Give it the first JSON packet and send one JSON string per line, for example `"pwd"`. Each reply carries stdout and stderr combined, exit code and truncation. End input after the agent runs the export helper. Read the score privately on stderr. Keep the controller, Docker socket, task directory, judge and other agents outside the solver. Enforce the agent deadline externally including idle time. An infrastructure error requires investigation. An invalid or missing submission earns zero.

The runner prepares one index before the brief, masks the history for all arms except free, then removes temporary source records. Generated IDs preserve event order for citations. In sess, e23 means event 23. Obelisk uses a UUID lookup. The operator must audit scripts for direct index reads, provider edits and grading interference. These are cooperative experiments, unsuitable for hostile submissions. Use cleared data only.

Every arm gets 600 seconds, 40 terminal calls, 40 seconds and 16,000 returned characters per call. A script can make many native requests. Keep provider limits and redactions. Record terminal calls separately from provider operations. The fixture projects text as user turns, so language, search and access patterns can transfer but real host tool metadata and live sync timing are missing.

Report code regression, priority choice, both together, and both plus exact evidence. Compare state with other arms on the first three. Count a family only when both views succeed. Include failed runs in total cost per success. Record cached and uncached input, output, model time, grading time and any unavailable costs. Report public results as development diagnostics.

## Compare an optional search policy

This track changes the way an agent uses the existing Workbench provider. Keep it separate from the engineering challenge of building an entire retriever. Copy `workshop/starter.mjs` for a local experiment. A reviewed module receives a query and a scoped search function. It may issue one to four native searches and select up to five distinct returned turns. The supplied diversity example keeps the first two hits, then favors lexical and temporal distance. Check for loss of adjacent evidence before using it.

```bash
docker pull node:24.21.0-bookworm
python3 workshop.py --loopx "$SESSIONBENCH_LOOPX" --policy workshop/diverse.mjs gallery-walk canopy-seams
python3 native.py "$SESSIONBENCH_NATIVE_TASK" sess --source "$SESSIONBENCH_LOOPX" --policy workshop/diverse.mjs
```

The first command after setup measures evidence in the returned pool, evidence selected and complete chains. The starter takes the first five from a ten-hit request. A native five-hit request may have a different candidate window. Hold the provider checkout fixed. Latency includes process startup and the second policy may benefit from warm caches. The second experiment adds `sess-plan 'query' --all` to a fresh repair agent. Standard native operations remain available. Record whether use is optional or prompted, whether it was actually used, and whether downstream success changed. Limit this to trusted modules reviewed for source access, hidden answer maps and bypasses. A JS callback is not a security boundary.

## Check a comparison for missing runs

Use `python3 delivery.py plan.json trials.jsonl` once per repetition. Freeze a cohort ID that binds source, model, budget, instructions, images, provider revisions and order. Assign each named treatment an arm from `native.py` and either null or the full policy SHA-256. The trial example below illustrates one of two required rows.

```json
{"cohort":"example-run","families":["sample"],"arms":{"parent":{"arm":"sess","policy":null}}}
```

```json
{"cohort":"example-run","family":"sample","view":"original","group":"parent","arm":"sess","policy":null,"regression":true,"canary":true,"evidence":false,"input":200,"cached":100,"output":20,"calls":5}
```

Bind the verified scores to the preassigned `original` or `alternate` view. Record a missing or invalid submission with three false checks and actual usage. Keep infrastructure interruptions separate. Count total input including cache. Output includes reasoning once. The report rejects duplicate, missing or mismatched rows and lists paired successes by family. Compare the sets to see both gains and losses. Keep controller logs, timing and provider operation counts separately. Never substitute shell counts for provider calls.

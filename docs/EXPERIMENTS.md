# Compare agent workflows

**中文**　固定查询衡量召回，受控查询比较有限预算下的决策，原生工具实验检验 Agent 自主完成工程任务的能力。每次改检索器先在开发集诊断，再冻结实现，最后用独立 Agent 在同一组工程题上和原生版本配对比较。保留无历史与自由读历史两个对照。

## Register the comparison before assigning agents

| Series | Entry point | Evidence access | Primary result |
|---|---|---|---|
| Fixed | `bench.py compare` | Same query for recency, literal, BM25, optional sess and Obelisk | Chain coverage at five, per panel |
| Controlled | `explore.py` | Agent chooses queries, five hits each, freeze number of rounds | [Paired decisions](METRICS.md) |
| State | `native.py TASK state` | Starting code only | Regression and priority choice |
| Free | `native.py TASK free` | Script the complete chronological file | Paired verified delivery |
| Evidence supplied | `native.py TASK oracle` | Five reference events in chronological order, without the CI target or patch | Paired verified delivery |
| Agent BM25 | `native.py TASK bm25` | Adaptive queries through `recall`, with pagination and event slices | Paired verified delivery |
| Native sess | `native.py TASK sess --source LOOPX` | Workbench retrieval API via local sess command | Paired verified delivery |
| Native Obelisk | `native.py TASK obelisk --source PACKAGE` | Installed CLI including JS queries | Paired verified delivery |
| Product | `native.py TASK candidate --source MODULE` | Only the submitted recall CLI | [Paired delivery and evidence](AGENTIC_RETRIEVAL_RFC.md) |
| Indexed product | `native.py TASK indexed --source MODULE` | A fresh index for each view and unrestricted CLI queries | Paired L2 delivery with preparation charged |
| Augmented | `native.py TASK augmented --source MODULE` | Same CLI plus raw history | Exploratory observations only |

Keep a private run sheet with one preassigned row per family, view, arm and repetition. Freeze source and dependency revisions, image, instructions, model, effort, budgets and randomization seed. Group shared origins per [open evaluation](OPEN_EVALUATION.md). Never pool different series. Keep development families separate from fresh confirmation families. Use another arm for combined raw and native access. Count build time separately.

### Interpret Obelisk comparisons

Pass all preselected queries for one history to one `explore.py` invocation.
Both adapters import that history once per invocation. Obelisk runs a separate
CLI search for each query against the same disposable index. A new invocation
starts cold. Keep adaptive rounds separate when later queries depend on earlier
hits. Report build time separately from search time when instrumented. Never
interpret total process time as warm search latency.

Fixed and controlled Obelisk searches return five hits at most with no adjacent
context. Native solvers can inspect `obelisk --help`, use context windows or
write a JS query with `sessions`, `search` and `messages`. Map message UUIDs
back to event numbers before citing them. Record which operations were actually
used. The default brief does not load a vendor skill. Freeze any extra guidance
for both providers as a separate condition and include it in the token budget.

By default both imports flatten events to user text. They preserve session grouping and
order but cannot establish native tool-call or role fidelity. Do not infer
missing roles from prose. A role-preserving study needs structured source
records and independent checks of roles, call IDs and result links.

### Optional Obelisk diagnostics (standalone native.py only)

Add either flag or both to the native Obelisk command. Save a separate
`--receipt` for each condition. The paired runner retains its original baseline.

- `--obelisk-roles` labels each text with its original event kind and maps
  request to user, note and handoff to assistant, and tool_result to tool.
  These are synthetic message roles. Source histories lack original call IDs
  and authors, so no function calls or result links are fabricated. The kind
  prefix changes searchable text too. Report this as an event projection.
- `--obelisk-skill PATH` takes a trusted local Git checkout of
  [the official skill](https://github.com/tommy0103/obelisk-skill/tree/8cafe7d510b80e2e6ca8a7ff4c8456b6badd937e/skills/obelisk).
  The runner reads the pinned commit, appends SKILL.md to the access brief
  and stages Markdown references under /srv/guide. No installer runs.
  Charge the brief and any reference reads to the solver. Record the revision
  and projection separately from default runs. Never pool these arms.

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

If the final shell reply contains `final_only`, send one JSON value on its own line within the original deadline. For evidence use an array such as `[2,7,11,15,24]`. For engineering use a gate such as `{"target":"suite","evidence":[2,7,11,15,24]}` against the frozen edits. Send `null` or EOF to keep the latest export. This reply never executes as a script. Report the protocol with costs and scores. Do not pool old `shell-v1` and new `final-only-v2` receipts.

The runner prepares sess and Obelisk before the brief. Only free and augmented solvers can read the raw file. Generated IDs preserve event order for citations. In sess, e23 means event 23. Obelisk uses a UUID lookup. The operator must audit scripts for direct index reads, provider edits and grading interference. These are cooperative experiments, unsuitable for hostile submissions. Use cleared data only.

Each engineering arm gets 600 seconds and 40 terminal calls. The evidence arm gets 300 seconds and 20 calls. Both allow 40 seconds and 16,000 returned characters per call. A script can make many native requests. Keep provider limits and redactions. Record terminal calls separately from provider operations. The fixture projects text as user turns, so language, search and access patterns can transfer but real host tool metadata and live sync timing are missing.

Each new native receipt records `shell_output` for the text handed to the
solver callback. It counts replies, truncated replies, characters and UTF-8
bytes after decoding and the per-shell limit. A late command can count as
a call without delivering a reply. Only the last call can do so, and only
when the trial times out. An empty reply still counts as a reply. A timeout
while awaiting the final answer can leave all replies intact.
A script can also filter several recall
results before returning one line. Worker `tool_bytes` counts those upstream
results separately. Neither counter measures what a model understood or
the cost of the surrounding protocol.

Compare `shell_output_rows` with the observed trial count before using
`observed_shell_output`. Only instrumented trials contribute, including
failures and zero-call trials. Without any such trial the aggregate is null.
Use the matching runtime revision for replay. Budgets and scores are unchanged.

### Distinguish repeated calls from follow-up decisions

One script can call `recall` hundreds of times. A model can also queue several
shells before it sees any output. For the submitted tool and BM25,
`flash_solver.py` samples a cumulative worker counter after the last shell
from each model response. It counts attempts, including failures, except
the exact `--help` invocation. No arguments or output are recorded by the
counter. Setup probes and index creation are excluded.

Before the solver starts, the runner checks for both help receipts and
any index build receipt. Delayed receipts count toward setup time. If
the records stay incomplete or the setup prefix changes, treat the run
as an infrastructure failure. A recorded help or index failure still
counts against the interface. A solver's own `recall --help` counts
toward tool calls, bytes and worker time even before the first search.

After the submission is frozen, the operator signals the isolated worker.
The worker finishes any synchronous invocation already running and stops
processing requests when it handles that signal. It emits a final count.
Missing, repeated or reordered calls invalidate the receipt. This includes
help calls, which do not advance the search counter. An unfinished batch
can still make the activity diagnosis incomplete. A late tool result
cannot change the submission.

Report `observed_recall_close_seconds` and `recall_close_timed_rows` with
the other costs. Final collection runs outside the solver clock and
grading. It is separate from `charged_seconds` (setup plus solver).
It can overlap worker time. Absent timings remain unknown.

The paired report counts observed views by `recall_activity`:

- `unused` and `help_only` separate no calls from help alone.
- `one_batch` and `multiple_batches` count windows where the counter advanced.
  Two calls in one script or two queued scripts share one window.
- `incomplete` indicates a missing sample or unaccounted attempts.
  `unobserved` means the operator did not supply model boundaries.

Sampling takes time inside the solver budget. `sampling_seconds` is already
included in solver time. Use the same frozen operator for all repetitions.
Native sess, Obelisk and raw history have no worker counter. Leave their
usage unknown. A path in a command does not establish access. Background
processes and delayed logs can shift counts between windows. Repeated
attempts alone cannot show that an earlier result changed the next query
or improved the repair. Keep every assigned view in the outcome denominator.

### Did another shell batch add reference text?

The Flash CLI writes a private, counts-only `shell_overlap` file beside
`result` after grading. Read one JSON object per trial. Never expose it to
a solver or builder. It has no effect on scores or the replay key.

* `distinct_texts` counts distinct nonempty reference bodies after collapsing
  whitespace. `cumulative` counts how many appeared in full by each batch.
  A body must occur within one returned shell output after clipping, as
  literal text or a standard JSON string rendering.
* `unique_texts` limits that denominator to bodies occurring in exactly one
  history event, including substring matches. `cumulative_unique` applies
  the same restriction to each count. A short report repeated inside a
  longer one can raise the first series without raising the second.
* Each batch groups all new shell outputs in a request that got a model
  response. Retries do not add batches. `unanswered_shells` counts outputs
  with no subsequent response. An empty series means no such exchange.
  A missing file or `{"unavailable":true}` means unknown.
* `submission_batches` gives the prefix of both series through the
  response that produced the retained submission. Zero means no answered
  shell batch preceded the choice. Null means no submission was retained.
  Older files without this field have unknown timing. A shell export counts
  only when its bytes change. The separate final data reply can use the
  last batch. This describes the submission, including invalid submissions,
  and does not date individual edits.
* `submission_overlap` compares the retained citations against complete
  reference texts matched by that boundary. Only nonempty texts unique to
  one historical event participate. The four counts `matched_cited`,
  `matched_uncited`, `unmatched_cited` and `unmatched_uncited` partition
  these reference events. `excluded_references` counts the others, even when
  cited. `other_ids` counts submitted IDs outside the reference set.
  The file contains no text or IDs.
  If the submission is missing, invalid or lacks a usable shortlist, these
  counts are unknown and the object is absent. A usable shortlist has one
  to five distinct positive integers. A partial list in a repair gate can
  inform this diagnostic even though it fails the exact citation check.

For example, if `cumulative` is `[2, 4]` and `submission_batches` is 1,
only two texts matched by submission time. A later response saw more.
All commands queued by one response share its prior context, even when
the last command in that queue writes the submission.

Compare the first and last counts for the same run. A rise
from 2 to 4 means two more texts appeared. Output can echo code or a prompt,
and a filtered snippet can preserve the crucial fact without the full text.
The initial brief and oracle payload are excluded. These counts cannot
prove retrieval provenance, correct citations, understanding or causality.
Freeze a new study after changing the operator.

**中文**　Flash 在评分后单独保存每批终端输出与参考正文重合的累计数量。
`submission_batches` 表示截至决定最终提交时，两条累计序列各有多少批已经收到模型回复。
同一回复排队的多条命令共享此前的上下文。0 表示此前没有已回复批次，
null 表示没有保留提交，旧记录缺字段时按未知处理。该值不判断提交是否有效，
也不能给每次编辑定时。先看提交前新增了几条，再看其中多少条只在一条历史记录中出现。
若有 `submission_overlap`，可按提交时刻分开统计正文匹配且引用、匹配但漏引、
未匹配却引用、两者皆无的参考事件。重复、被其他记录包含或空白的正文单列，
另计参考集合以外的编号。只诊断一至五个互异正整数，部分引用仍可能不通过原判分。
缺少这组计数时不能补零。只看到摘要也可能正确引用，未匹配不代表编造。
同一段失败报告可以包含在更长的报告里。正文重合不能证明找对了记录，
没匹配到完整正文也可能已看到关键字段。该文件仅供评测方诊断，缺失时按未知处理。


Report code regression, priority choice, both together, and both plus exact evidence. Compare state with other arms on the first three. Count a family only when both views succeed. Include failed runs in total cost per success. Record cached and uncached input, output, model time, grading time and any unavailable costs. Report public results as development diagnostics.

## Choose the product before the run

**中文**　先确定实验组，再开始开发和评测。默认轻量组每次查询都从头执行。索引组在每份历史上建一次索引，计入准备时间，切换历史或重复实验时重新构建。探索组允许同时读原文，单独报告。三组都允许 Agent 自定查询、翻页和写脚本，不设 Top 5 检索限制。

Freeze one product per study. Leave `--product` out for the default
`candidate` or pass the chosen name at freeze time. Use the same name as
the seventh arm for every round. Comparing different products requires
separate frozen studies, including fresh controls.

| Product | Track | What persists across calls in a single view |
| --- | --- | --- |
| `candidate` | stateless | Only the input history. Start a new module process on each invocation. |
| `indexed` | persistent | One immutable index built before help or queries. Start a fresh module process on each call. |
| `augmented` | exploratory | The solver can also script the raw history. Report observed outcomes without candidate-minus-control estimates. |

The default builder brief stays stateless. Choosing a product when freezing
a completed build cannot change the earlier assignment. For an indexed
development study, preregister the following addendum and give it only to
the assigned builders before work starts. Retain the exact instructions
with the run sheet. When comparing builder harnesses, use the same brief
for every harness. Keep these builds separate from default-brief builds.

> Also support a per-view index. For `{history, build_index: true, argv: []}`
> return a JSON object or array within five seconds and 8 MiB. Setup time
> counts. Each command receives the snapshot as `index` alongside `history`
> and `argv`. Keep ordinary commands usable without the index.

The indexed arm first calls the submitted module with
`{history, build_index: true, argv: []}`. Return a JSON object or array
of at most 8 MiB in five seconds. The worker keeps the output in memory,
adds it as `index` to each ordinary `{history, argv}` request and discards
it at teardown. No reuse between views, rounds or families. An invalid
build fails the interface. The solver can still work on code and its trial
stays in the denominator. There is no fallback to stateless retrieval.
For example, an index could map sessions to event IDs.

```js
if (request.build_index) {
  const index = Object.create(null);
  for (const row of request.history) (index[row.session] ??= []).push(row.seq);
  console.log(JSON.stringify(index));
} else {
  // Handle --help and user commands, optionally using request.index.
}
```

The index gets the same CPU and memory limits as queries. The build allowance
is extra work before the common solver deadline. Each query still has five
seconds and 32 KiB of output. Inspect `setup_seconds` (container start through
provider readiness and help checks), `solver_seconds` and their sum
`charged_seconds`. Native provider setup includes projection, installation
and index preparation. For the indexed product, `index_build` reports
attempts, failures, elapsed milliseconds and output bytes. Both breakdowns
are **already inside setup**. Query time is inside solver time. Include
failed trials when dividing charged seconds by successful pairs. A missing
pair or zero successes leaves this ratio unavailable. Report builder,
grading, teardown and operator costs separately. Token tariffs cover model
usage only. No setup cost is reconstructed for earlier studies.

After solver teardown the operator times one grading call as
`grading_seconds`. For engineering submissions this includes starting the
verifier container, running checks and reading the verdict. Evidence-only
grading runs locally. Neither consumes the solver deadline. The guest's
`pytest_ms` and `policy_ms` are inside this interval. Do not add them again.

In each arm or layer's cost report, compare `grading_timed_rows` with
the number of expected trials before using `observed_grading_seconds`.
The sum includes failures and invalid submissions with completed receipts.
It is null without observations. Missing timings from old runs or interrupted
trials cannot be inferred. Summed durations can overlap under concurrency.

中文说明　交卷后单列判题耗时。先核对有记录的行数和计划次数，再解释合计。
失败也计时，缺失保留未知。容器内部测试用时已包含在内，并行耗时之和不能当作实验历时。

## Match L2 controls

Before the first trial, create a private JSON object mapping **every** family
to an opaque connected-source ID. Group related decisions as described in
[open evaluation](OPEN_EVALUATION.md). When uncertain, group conservatively.
Do not count repeated solver calls as independent builds. Use a fresh study
directory per frozen build. Use the same predeclared solver configuration,
counterbalance order and retain the run sheet with the operator.

Use trusted local exports and images. Freezing resolves each tag to a full
Docker image ID and starts one read-only, offline container per view. It checks
the exact files under `/input` (history, editable paths and submission helper)
against the export and every editable file under `/app` against the reviewed
source archive. A matching history alone can hide stale starting code.
Rebuild mismatched images and freeze a new study. Installed dependencies
and the remaining checkout still need independent review.

Keep the images until all trials finish. The solver and engineering grader
use the same frozen ID even if the tag changes. If an image disappears,
restore that exact image or freeze a new study. Record freeze time separately.
Reporting checks the receipt against the saved ID without Docker. Read older
studies with their original checkout.

中文说明　只使用可信的本地导出和镜像。冻结时按镜像 ID 为每个视图启动一次断网只读容器。
逐一核对 `/input` 中的历史、可编辑清单和提交脚本，拒绝多余文件，并对照审定源码归档核对
`/app` 下每个可编辑文件的初始内容。历史相同也可能起点不同。发现差异时重建镜像并重新冻结。
依赖和其余源码仍需独立复核。

求解与工程判题沿用同一 ID。保留镜像至实验结束，缺失时恢复原镜像或重新建组。
单列冻结耗时。离线汇总无需 Docker，旧实验使用原版本回读。

### Share one delivery trial across both layers

For a new stateless study, add `--two-layer` when freezing. This adds one
independent `evidence` trial per view and round. It uses the same frozen
module as `candidate`, with the checkout hidden and 20 shell calls in 300
seconds. Run each L2 condition once per view and round, with 40 calls in
600 seconds. The candidate repair feeds both the L2 comparisons and the
two-layer report. For three rounds on six views this gives 18 evidence
and 126 engineering trials. Each live trial can incur multiple paid requests.

These commands only freeze and read a study. Set the same variables as
for the L2 study below. Use a fresh directory for each independent build.

```bash
python3 paired.py "$study" --freeze "$groups" --exports "$exports" --run "$run" \
  --rounds 3 --two-layer --sess "$SESSIONBENCH_LOOPX" --obelisk "$SESSIONBENCH_OBELISK_PACKAGE"
python3 paired.py "$study" --exports "$exports"
```

For live trials use the per-arm command below, including `--study` and
`--round` for both layers. Include `evidence` in the schedule. Report with
the original exports so the operator can check the frozen view, fixtures
and evidence keys. The `two_layer` summary stays null until all evidence
and candidate receipts are present. Each complete arm still reports its own
results. Missing controls leave the corresponding contrasts unavailable.
Sum observed charges once under `arms`. Retain interrupted attempts and
investigate missing costs. Never relabel historical receipts to populate a study.

### Run L2 comparisons alone

The following setup and report commands are offline. Set `exports` to the
trusted Docker exports, `run` to the sealed builder directory, `study` to a
new private path and `groups` to the JSON file. Optionally add `--rates MISS
HIT OUTPUT` in one currency per million tokens at freeze time.

```bash
python3 paired.py "$study" --freeze "$groups" --exports "$exports" --run "$run" \
  --rounds 3 --sess "$SESSIONBENCH_LOOPX" --obelisk "$SESSIONBENCH_OBELISK_PACKAGE"
python3 paired.py "$study"
```

**A live solver trial is paid.** Each round has two views per family for
each of `state free oracle bm25 sess obelisk` and the chosen product. Three rounds on the
current pilot require 126 independent handoffs. Run the following once per
assigned tuple, with `view` equal to the relative `family/view` directory.
The operator keeps all paths, costs and reference keys outside the solver.

```bash
source_args=()
case "$arm" in
  evidence|candidate|indexed|augmented) source_args=(--source "$run/final/submission.mjs") ;;
  sess) source_args=(--source "$SESSIONBENCH_LOOPX") ;;
  obelisk) source_args=(--source "$SESSIONBENCH_OBELISK_PACKAGE") ;;
esac
python3 flash_solver.py "$exports/$view" "$arm" "$study/$arm/$round/$view" \
  --study "$study" --round "$round" "${source_args[@]}"
```

For independent regrading, add `--keep-submission` to the Flash command.
Keep the destination outside the checkout. This opt-in stores private
`sealed.bin` bytes at the verifier boundary, including empty input, invalid
answers and the collector's bounded prefix for oversized exports. It never
resnapshots the workspace. An interrupted verifier can leave bytes without a
result. Only pin `seal.json` alongside the assigned trial in a separate
operator record after checking the result against the frozen study.

Before replay, use `flash_solver.read_sealed(destination, pinned_receipt)`
with a directory Path and the parsed, independently saved receipt. This checks
both the submission and the exact result file including study assignment.
Reading the pin from the same mutable directory cannot establish provenance.
Use the original frozen image and task for verification. Keep regrades separate
from new attempts. Never publish the archive or expose it to the solver.

To measure what the last data-only reply changed, opt into
`--keep-before-final` for every arm under comparison. It includes
`--keep-submission`. Independently pin `before.json` after checking the
assigned result. Use `flash_solver.read_before_final(destination, pinned_pair)`
to check the earlier export, the sealed bytes and the result together.

- `None` means the runner never reached the final reply opportunity.
- Empty bytes mean it reached that point without an export.
- Other bytes are the last collected export before that reply, including
  malformed submissions. They can differ from the edits frozen for packaging.

Regrade both exports with the same pinned verifier and task. Count gains
and losses separately, including a correct export replaced by a wrong answer.
Identical bytes do not establish whether a reply arrived. Keep the final
grade and full request cost in the original trial. This comparison shares
one execution and cannot predict behavior under a different budget. Keep
`before.bin` and its receipt private. A changed runner requires a new freeze.

Use `python3 paired.py "$study"` again on the frozen checkout. Keep the
original study file immutable. The digest binds the runtime, task files,
image IDs, providers, lineages and rates to the trial. Independently check builds,
access isolation, provenance, ordering and provider identity. A digest
cannot certify the behavior of an operator or a remote model alias.

The paired runtime includes the objective, gates and metric definitions in
`acceptance.json`, the submission reader in `autonomous.py` and the host's
timeout mapping in `execution/verify.py`. It also binds the solver files and
verifier scripts used to validate exports across the panel. For example, after
a change to the review probe, the old study and its matching exports still
agree with each other. A newer checkout would refuse them during two-layer
reporting. It now rejects that study before a paired solver request as well.

For arms using the isolated recall worker, setup checks the history against
the view digest taken at run entry. Before releasing the worker, the operator
reads back SHA-256 digests for the staged history, server, selected program,
BM25 helper when applicable, and solver client. A mismatch stops setup before
the first solver message. Record an infrastructure failure and keep the
attempt's costs. Do not count it as a solver miss. These checks rely on
trusted images and immutable study inputs. They do not attest the host,
subsequent tool behavior or which records the solver understood.

Paired reports use the exact metric
definition bytes checked at report entry for each round and the combined
result. Keep the checkout read-only for
the entire study. A change to any of these files requires a new freeze,
even if both configurations produce identical raw measurements. Use the
original checkout to reproduce older studies. Keep their receipts unchanged.

- Each family and round counts once. Both views must pass regression and
  choose the right CI action. A completed failed attempt counts against
  the arm. Missing receipts make that arm's score and contrasts unavailable.
  Observed tokens, solver seconds and estimated solver costs include failures.
  Use the charged time breakdown above for setup and solver work.
- For Flash trials, join the private `attempt` and `usage` logs by destination
  and attempt number. Each HTTP attempt gets an entry before sending, including
  retries and the last tool-free request. An unmatched entry may indicate a
  local interruption, a lost reply or a charged request. Keep the log even if
  no result was written. The paired report counts assigned destinations with
  an attempt or usage log but no result in `attempted_without_result`. It withholds the
  arm estimate in this case, retaining token totals from completed rows.
  The paired report rejects `result`, `attempt` or `usage` files outside
  assigned destinations in the study directory. For example, moving an
  interrupted attempt into a backup subdirectory before rerunning the trial
  can hide its cost. Preserve the original study and account for the retry
  separately. Reconcile against independent gateway and billing records
  before claiming actual spend.
- A known gap in a completed row increments `unresolved_attempts` and leaves
  the aggregate `estimated_cost` unknown. Reported token counts and scores
  remain available. `untracked_rows` counts rows without attempt counters.
  Their historical estimates cover only reported usage. Older solvers could
  write a usage log without any attempt file. If a response in that log
  carries an attempt number or request digest, it cannot belong to an
  untracked result. The report flags a mismatch and withholds the estimate
  even when the attempt file is missing. Freeze a new study
  for the instrumented solver and keep earlier receipts with their runtime.
- Both file-based reports count completed trials with inconsistent transport
  records in `journal_mismatches`. For trials with counters, keep the original
  logs beside each result. Reports compare ordered attempt numbers, response
  counts, model and token totals by cache status. A discrepancy suppresses the
  estimate for that arm or layer only. A retry with no reply can reconcile
  with the logs and still leave an unresolved attempt. Matching logs alone
  cannot establish the amount billed.
- For new Flash runs, reconcile the **ordered request bodies** before reusing
  a result. The operator writes `request_sha256` to each attempt and its
  corresponding usage record. Hash the exact UTF-8 HTTP request body before
  transmission, excluding headers. The order of messages and shell outputs,
  clipping, remaining time and tool definitions all matter. The result's
  `request_trace_sha256` hashes the concatenated lowercase ASCII hex digests
  in attempt order, including retries and attempts without a reply. Keep
  these digests private. The journal stores neither bodies nor headers.
- A missing or inconsistent digest within a traced trial counts as a journal
  mismatch. `rows_without_request_trace` counts results lacking the trace
  field, including older runs. Do not backfill them. These diagnostics leave
  grades and replay identity unchanged. A matching local trace records what
  the client prepared. It cannot prove transmission, comprehension or
  independent provenance. Compare with authorized independent request logs
  when available. If retrieval changes the supplied context, collect a new
  submission even when both contexts contain the same five citations.
- `candidate_minus_control` reports candidate pass rate minus each control
  rate. A negative oracle contrast means supplying evidence helped. Oracle
  is a diagnostic intervention. It offers no guarantee of success.
- Inspect wins, ties, losses and per-lineage effects. The leave-one-lineage-out
  range drops all rounds and families in one connected group together.
  This measures sensitivity, without claiming a confidence interval. It is
  unavailable for a single lineage. Public results remain calibration only.
- BM25 uses the same scoring rule as fixed queries. The agent may query
  repeatedly, page beyond five results and request slices, for example
  `recall rollback --offset 5 --limit 8 --start 0 --chars 300`.

### Controlled single-file handoffs with one reusable thread

The opt-in Python API below runs a separate experiment from Native and paired
leaderboards. Use an authorized model and a Codex app-server supporting isolated
dynamic tools. The operator supplies the editable file and a read-only callback
bound to one view. Keep the source snapshot, prompt, model, effort, callback,
call budget and stopping rule fixed across comparisons. Never pass keys,
verifier output, another view or unrestricted shell access to the solver.

```python
from session_solver import solve_edit

samples = []
submission = solve_edit(
    model, instruction, path, source,
    retrieve=read_authorized_view, calls=3,
    record=lambda thread, usage: samples.append((thread, usage)),
)
```

Use a fresh invocation per attempt. Omit retrieve for no history or supply
only the approved fixed evidence in the instruction for a direct-evidence
control. The callback receives an operation dictionary for locate, timeline,
search or read-slice. Bind the scope, cutoff, page limits and permitted
references in the provider. Treat arguments as untrusted. Never interpolate
them into a shell command. Return a JSON-serializable receipt. Retain requests
and actual replies privately with the trial identifier.

The first turn sees the task. Later turns receive only the latest receipt and
a budget reminder on the same ephemeral thread. The model decides whether it
has enough evidence. A final edit ends retrieval immediately. No grading
predicate or expected citation list controls stopping. Invalid actions fail
the attempt. Pass the returned files and gate to the existing independent
offline verifier. Never execute returned code on the host.

Usage samples are cumulative. Take the final input plus output once. Cached
tokens are part of input. Preserve failures and the last available samples.
If a turn fails without a final usage event, mark cost incomplete even if an
earlier sample exists. Report startup, provider and verification time separately.

After verification, call `joint_diagnostics.diagnose_joint` with the original
checks, integer reward, expected IDs, predeclared required distinguishing IDs
and cited IDs bound to the same submission. Keep the original reward. Report
code plus target, required ID coverage and exact auxiliary match separately.
Unreviewed substitutions receive no credit. An ID alone cannot establish
that the relevant text was visible. Check receipts separately. These fields
do not establish the independent paired L1/L2 joint metric.

## Can a new engineer recover the end of a record?

Run this optional diagnostic on a reviewed stateless submission before scheduling solvers. Two nonempty help responses can coexist with a tool that only shows prefixes. Read the module's help and choose its own arguments to inspect event 2, the release notebook. Provide one JSON array per invocation, without the executable. For a product with a `show` command, for example, run

```bash
docker pull python:3.11-bookworm@sha256:726d304906fa5eb468e5531e366548d1903286352f5adb54ef508ac01fbd80c6
docker pull node:24.21.0-bookworm@sha256:3d27e5c11e5786e309ec3e03f93ae536eb36e6e5eb3714d5eb3300a36157add0
python3 probe_product.py "$MODULE" --calls '[["show","2"]]'
```

For a paged reader try its documented sequence, such as `[["page","0"],["page","600"]]`. The operator knows the position. This tests reading once located. It cannot measure discovery. Each fresh offline worker receives two records. Event 1 contains a withdrawn receipt. Event 2 ends with a random receipt. The three views change only the notebook length (120 to 1,200 characters), then only the current receipt.

* Check `failed_calls` first. A complete report includes failed worker calls. The probe waits for both help receipts before querying, then waits for the worker’s final call count. Missing receipts or an unconfirmed count invalidate the run. Waiting for log delivery does not repeat a query. Save the command list privately with the module and call digests, wall time, worker time and output sizes. Costs include both help probes.
* `target_visible` means one reply after the probes contains the entire current token. Check `decoy_visible` separately. If only the short view works, try another documented path and keep both reports. A split token or transformed output needs manual review. Returning both receipts cannot establish that an agent chose correctly.
* `first_target_call` is the one-based position in the supplied command list of the first reply containing the complete current token. Count failed attempts and exclude the two setup calls. `worker_bytes_through_target` sums worker output sizes through that reply, including both setup calls and any bytes the worker produced on failed attempts. Both fields are null on a miss. Keep the full cost too. The probe runs every command and the solver may see fewer bytes than the worker produced.
* `calls_matching_help` counts command replies identical to the repeated nonempty help text. It is null if help is empty or inconsistent. For example, a fixed-query retriever might return the same list of IDs for help, search and read. Check the documented arguments before attributing this to the tool. Repeating usage instructions for invalid arguments can be appropriate.
* Review help that contains fixture markers or echoes public queries. `help_query_matches` counts distinct public query strings found as case-insensitive substrings. A common term can match accidentally. Zero matches cannot certify independence. No hidden queries or answer keys are supplied.

Keep this development report separate from `interface_ok`, L1 and L2. The operator's command choice adds no requirements to the product CLI.

## Diagnose search and selection separately

**中文**　开发时先看证据是否进入候选池，再看排序有没有把它挤掉。这里的五条上限只用于固定查询诊断。原生 Agent 仍可自由检索，工程交付和成本沿用配对评测。

Copy `workshop/starter.mjs` and change `retrieve(query, search)`. Compare it with the first five hits of the same provider's ten-hit search. The example keeps the first two hits and favors different snippets and times for the remaining slots. It may drop adjacent evidence.

```bash
docker pull node:24.21.0-bookworm
python3 workshop.py --loopx "$SESSIONBENCH_LOOPX" --policy workshop/diverse.mjs gallery-walk canopy-seams
```

Use a fixed clean LoopX checkout and **reviewed local modules only**. The callback runs in the same process as the search wrapper and cannot enforce isolation against arbitrary code. Each policy gets a fresh offline container and one to four searches of up to ten hits each. It selects up to five distinct observed turns. The runner's optional `--all` after the query displays the remaining pool for debugging only.

Keep both rows for each task, identified by `arm` (starter then candidate). Use `pair_valid` to select pairs with two usable outputs. If shared setup fails on the starter, expect `error` and `not_run` at that `stage`. A failed candidate leaves the starter visible. Return selected hits from the callback and reserve standard output for the runner. Incomplete output is recorded at the `response` stage. Neither failure nor a skipped attempt carries a score. Count all planned pairs and report exclusions by stage. The command finishes later tasks and exits 1 if any pair failed. A checkout change or failed cleanup aborts the batch.

For valid pairs compare `available` (required turns observed in the pool) with `links` (retained) and `required` (whole chain). A hit identifies a turn even if its snippet omits the evidence. When the pool contains two required turns out of four and both are retained, selection lost none. Inspect `receipts` before attributing the other two to search. Workbench can report partial coverage even for a completed call when work lineage is unverified. Neither partial coverage nor a capped page establishes absence from history.

A failed provider call invalidates the arm even if the policy catches the error. Check [index projection](MULTIHOP.md) when provider setup fails. Keep policy hashes, provider revision, receipts and search counts. `seconds` measures successful policy execution including process startup. `elapsed_seconds` covers each attempted arm including setup and cleanup.

This development diagnostic neither modifies native Agent access nor grades delivery. Use the existing [paired evaluation](AGENTIC_RETRIEVAL_RFC.md) for verified handoffs and full costs.

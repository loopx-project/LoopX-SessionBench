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

For autonomous runs, including fixed windows, `first_build` replays the
checkpoint module on the final panel. The first save can be different.
Final grading checks the module and its receipt against the operator's
checkpoint event, even when no feedback reached the builder. A deliberate
skip leaves no checkpoint event or grade. If the records disagree, restore
the original trial files before retrying with the same final module. Keep
the operator journal private and intact. Manual two-stage runs rely on the
operator's custody of both files and have no capture journal. Keep
`started.json` and `events.jsonl` together for autonomous trials. If either
file remains alone, grading and reuse stop until the original pair is
restored. New autonomous final receipts include an operator-only `operator_capture`
record even if the builder skipped its checkpoint. Reuse checks the journal
against that record and rechecks the checkpoint module and its grade receipt.
If either journal file is missing, restore it before reuse. Older runs without
this record cannot be distinguished from manual runs if both files are lost.
Keep an independent copy of the trial mode and receipts.

For new autonomous runs, the final event and the operator receipt both carry
`start_sha256`, the SHA-256 of the exact `started.json` bytes written when the
clock started. Keep those bytes intact, including whitespace. Swapping the
arm, model, budget or task brief can otherwise leave a plausible timeline
for the same module. Final grading requires the binding. Reuse of already
graded runs from before this field remains available with the old checks.
Do not backfill them or infer that they passed the new check.

Before comparing arms, independently check the recorded brief, benchmark
version, client and window against the study plan. Inspect host records for
actual delivery. The digest detects mismatched records under operator custody.
It cannot prove that the solver received the brief or authenticate a rewritten
archive.

Each operator detail row includes the [report group](PANELS.md#reporting-short-native-histories). Keep short Native replays visible when inspecting failures. They still count toward complete-family coverage. That aggregate measures the entire assigned roster and cannot stand in for long-history retrieval. Neither the module input nor the aggregate checkpoint feedback receives these labels.

Freeze each final artifact before looking at any final diagnostic. Evaluate **every** delivered product on the [same executable pairs](AGENTIC_RETRIEVAL_RFC.md#run-the-public-pilot). Never select a winner from the fixed-query panel.

## External evaluation packs

Use a reviewed, data-only release outside the public checkout. Keep the
operator run outside both repositories. Pin both commits. The release root
contains `groups.json`, `tasks/<slug>/` with the four standard task files
and optionally `lineage.json`. The groups file maps exactly `checkpoint` and `final` to disjoint,
nonempty arrays of family IDs. The operator must independently review
rights, redaction and shared origins. Keep a counterfactual and its original in the
same family. Renaming a public replay or changing one failure report
does not make it eligible for a blind trial.

The pack check compares ordered event texts after collapsing whitespace,
ignoring task names and session aliases. It rejects copies, even within
a family. Across families it also rejects a single insertion, deletion or
replacement if at least two distinct unchanged texts remain. This applies
between external families and against the public checkout.

Splitting a long event for an index or merging adjacent lines can change
all the event numbers while retaining the entire episode. Across families
the operator also rejects equal full text in order, comparing both exact
concatenation and a version with a space between events and whitespace
collapsed. This check ignores session labels. It can flag template copies
and miss a mix of different separator conventions. Keep related variants
in the same external family. Exclude any public derivative from confirmation.

中文说明　把长日志拆成短事件或合并相邻行后，编号会变，内容仍可能完全相同。
跨题族检查会按顺序直接拼接全文再比较，也会在事件间加空格并合并连续空白后比较。
相同模板可能触发检查，混用不同分隔方式也可能漏检。请核查来源，将同源的外部
变体放在同一题族中，公开材料的衍生版本只用于开发。

Suppose a public task marks an inspection and another marks a permit.
A new task needs exactly those two records. A solver can look up both
texts in the new history even after renumbering and rewriting distractors.
The pack check rejects a task when **all** its required event texts have
already appeared at marked positions anywhere in the public checkout.
Count the original and the published replacement (`control_text`) at
each position, including linked evidence. A solver can pool these texts
even if no single public view contains them together. A subset of one
task's labels can also cover the entire new chain.

Across external families the check still compares complete sets for
equality. It does not pool hidden labels. Both checks require at least two
distinct required texts and compare whole events with whitespace collapsed,
ignoring order and repetition. A shared header alone does not trigger them.
Recheck both stages and initialize a fresh run after updating the operator.

中文说明　公开题甲标出了检查记录，乙标出了许可。若新题全部依据就是这两条，
只记住公开标注就可能找齐。检查会汇集每个标注位置的原文及公开替换文本
（`control_text`），包括后续证据。即使两条替换文本从未同时出现在同一视图，
也能用来查找。外部题族间仍对比整套依据，两种检查均要求至少两条不同的完整事件。请复查两个阶段并初始化新运行。
单条命中、改写和部分重合仍需人工复核。

Common templates can still trigger these checks.
Inspect the overlap and keep related work together or exclude it. Review
source lineage independently for translations, rewrites, older public
versions and histories that share only part of an episode.

### Record source overlap locally

Before a blind study, [trace connected decisions](OPEN_EVALUATION.md#when-a-case-draws-on-two-histories)
and give each source an opaque alias such as `s-1` (positive decimal,
no leading zeros). Use the same alias across translations, retries and
older releases. Keep the identifying key separate from the pack.

For example, in a checkout with one public task and two external tasks,
the following operator-only `lineage.json` keeps a two-source checkpoint
separate from the final. List **every** current task by slug, with all its
sources. Put sources exposed by earlier releases, tuning or discarded drafts
in `retired`. Use an empty array there only if none apply.

```json
{
  "public": {"gallery-walk": ["s-1"]},
  "retired": ["s-2"],
  "external": {"east": ["s-3", "s-4"], "west": ["s-5"]}
}
```

If a tuning draft combined `s-2` and `s-5`, retire both. The check then
rejects `west` even if every event has been rewritten. An external source
can occur in several variants of one family, never in another family
or among public or retired sources. Any change to the file, including
its removal, requires a new run.

Inspect `source_check` in the operator's groups output. Legacy packs without
the map show `unrecorded` and serve only for diagnostics. A supplied map
must pass validation. `declared_disjoint` means the declarations are
consistent. An independent reviewer still needs to verify that the source
assignments are accurate and complete. Neither status certifies blindness.

Before sharing a workspace, review the group assignments and source status.
Save the review outside the pack on the operator machine. Use a new file
for each review. Without `--with-digest`, the groups command still prints
the original list.

```bash
(set -C && python3 build_retriever.py groups --pack "$PACK" --with-digest > "$REVIEW")
```

Before freezing, an operator can also run this offline shortcut check on
the same read-only pack. Keep the output local, compare its `pack_sha256`
with the review and record the public checkout revision alongside it.

```bash
python3 audit_decisions.py --pack "$PACK"
```

For each stage, try predicting all required event positions from the
instruction alone. The two reference pools are the workspace examples
(`develop`) and all public tasks (`public`, including development). Neither
learns from the pack. The closest word sets by Jaccard similarity must
overlap and agree on one answer or the probe abstains. Use **all** tasks as the
denominator. `attempted` counts predictions and `exact` requires set equality.
`complete` uses the single-query scorer, which allows extra valid positions.
`families_with_complete` counts each family with any complete task once.
Inspect matches for repeated templates or coincidence before admission.
A miss does not establish independence. This diagnostic does not change
scores or test whether the agent understood the evidence.

中文说明　冻结前可在只读题包上运行上述检查，核对评审摘要并记录公开仓库版本。
仅凭交接指令，分别从开发示例和全部公开题中猜测完整证据位置。两组有重叠，
不可相加。按阶段以全部题数为分母，区分尝试、集合完全相同和单次检索通过。
后者允许额外的有效位置，同族多题通过只计一族。
命中时排查模板复用或巧合，未命中仍需独立核实来源。结果仅留评测方，不参与判分。

### Could an older public release reveal the evidence after renumbering?

Adding two setup events changes every citation number. Someone with a
published answer key can still look for the marked texts in the new history.
To test this separately, choose the public references before opening the
evaluation pack. Use a complete local checkout and the full 40-character
commit ID for each previously published case. Repeat the option as needed.

```bash
GIT_NO_LAZY_FETCH=1 python3 audit_decisions.py --pack "$PACK" \
  --published-case "$OLD_COMMIT:$OLD_SLUG"
```

The operator reads only the four committed data files per reference using
the current case reader. Missing or incompatible references stop this check.
Keep the list with the review. `published_cases.refs_sha256` covers the sorted
unique arguments joined with a newline and no trailing newline.

#### Include versions that disappeared before a merge

A citation may have been public on a side branch even if the merge removed
it. For a broader check, freeze the full commit IDs of the public main branch
and any public PR heads you want to include. Fetch those objects in advance
in a full local clone. Use this option instead of `--published-case`.

```bash
GIT_NO_LAZY_FETCH=1 python3 audit_decisions.py --pack "$PACK" \
  --published-tip "$MAIN_SHA" --published-tip "$PR_HEAD_SHA"
```

The audit follows all parents of the supplied commits. It counts each
`tasks/<slug>` directory once per distinct (slug, Git tree ID), using the
first commit in lexical order among the matching history entries. The same
history with a different instruction can therefore appear twice. These are
versions, not independent sources. Unspecified branches, unreachable revisions
and copies outside this layout remain out of scope.

Keep the pins privately with the report. The same count and digest format
above applies to `published_history.tips`, `published_cases` (readable versions)
and `published_history.incompatible`. Exit 3 means the report is partial.
Some versions failed current data validation and are excluded from every
probe. Inspect them separately before drawing conclusions. Missing objects,
shallow clones, unsafe case files or no readable versions stop the audit
without a report. An exit of 0 does not confer eligibility for a blind test.

合并时删掉的旧证据也可能已经公开。先固定并取回主线及待查公开 PR 的完整提交，
用上面的命令沿全部父提交复查。按题名和目录版本去重，同源改写仍只算一个来源。
退出码 3 表示仅统计了可读版本，不兼容的版本必须另查，不能算作未命中。
未指定的分支和已不可达的版本仍可能遗漏，来源独立性需要另行核实。

#### Interpret the probes

For each stage, `published_text` looks for every occurrence of a previously
marked original event, matching the entire text after collapsing whitespace.
`published_control` does the same for the single-event replacements in
the specified revisions. `published_text_or_control` pools both sets of
positions **before** scoring. An old original and an old replacement can
together recover a two-link chain. Conversely, six pooled matches overflow
even if the replacement alone identifies one correct position. Keep all
three results separate. They ignore session names and event numbers.
These diagnostics do not change admission or the score of a solver.

The quote probe, `published_span`, searches
for the exact, case-sensitive quoted spans anywhere inside each event.
It preserves whitespace. A new log prefix can hide the full event while
leaving the quote intact.

`published_span_collapsed` collapses whitespace in the quote
and in each event separately before the same case-sensitive search. For
example, a line break between two words in a timestamped copy can defeat
both full-text matching and literal quote matching. This check never joins
adjacent events. It can also
match unrelated logs or code where indentation matters. Inspect matches
before drawing conclusions about source reuse. Each probe has its own
five-position budget, so extra matches can cause only this probe to overflow.

Each text probe counts a matching position once, even if several public quotes
match there. Any match counts as an attempt. More than five positions in
one probe count as `overflow` and receive no credit. The operator never
uses the new key to narrow the guesses. Report these counts separately from
handoff predictions and from each other. A match can reflect boilerplate. Check translations,
rewrites and releases outside the reference list independently.

The separate `published_background` probe tests whether unchanged logs reveal
the positions of rewritten evidence. Each unmarked public event whose text
occurs once in each history votes for a public case and a position shift.
It uses the same whitespace normalization as `published_text`. A unique winner
with at least two votes shifts **all** its marked positions. For example, if
two logs move from 3 and 9 to 7 and 13, a mark at 5 predicts position 9.
This probe abstains on ties, weaker support or any position outside the history.

A separate `published_background_tie` probe handles a tied lead. Two published
versions may have identical logs but different instructions. Both would predict
position 9 in the example above. Count one attempt only if **every** highest
scoring alignment has at least two votes and predicts exactly the same complete
set of in-range positions. A third leader predicting 9 and 12 rules out the
attempt. Neither probe consults the target labels to resolve a tie.
Both probes use the same five-position budget and report only totals.
Common setup logs can agree by accident. Edits between marks can break a
single shift. Check the source lineage separately even when this probe misses.

中文说明　重排编号后，仍可能用旧版公开标注找齐证据。看新题前先固定公开提交和题名，
逐项传入 `--published-case`。只读数据，不运行旧代码。缺失或不兼容的旧题会报错。
`published_text` 合并空白后比较标注原文，`published_control` 单查指定旧版本的替换正文。
`published_text_or_control` 先按位置取两者并集，再用同一份五条预算判分。
单查都缺证，并集可能齐全。单查能命中，并集也可能超过预算。三项分列，不改变准入和解题成绩。
`published_span` 在记录中逐字查找公开引文，
区分大小写，保留空白。带时间戳的副本如果还换了行，前两项都可能漏检。
`published_span_collapsed` 分别合并引文和单条记录内的空白，仍区分大小写，不跨记录拼接。
代码缩进可能影响含义，需人工复核。每项检查单独按位置去重，超过五处单列且不得分。
另列 `published_background`。即使改写所有关键证据，未标注的背景日志仍可能暴露位置。
按整条正文合并空白后，只用两份历史中各出现一次的公开非标注记录，按公开题和位置偏移投票。
唯一最高票且至少两票时，整体平移该题的全部标注。并列、票数不足或任一位置越界都不作答。
仅在最高票并列时另查 `published_background_tie`。例如两版题面不同，日志相同，
都预测第 9 条，仍可暴露位置。所有并列第一的对齐都至少两票，且平移后完整的位置集合相同、
全部在界内，才记一次尝试。若第三个并列者预测第 9 和 12 条，整组弃答。两项均不以新题答案裁决。
同样限五处，只报汇总。中途插入记录可能使统一偏移失效。各项检查与题面猜号分别报告，不能相加。
模板重合需要排查，改写、翻译和清单外的版本仍需核实来源。

After review, set `APPROVED_SHA` to the saved `pack_sha256`. Keep the pack
read-only. A changed stage assignment, task file or lineage declaration
will fail the digest check before the run directory is created. Recomputing
the expected digest from the current directory would defeat this check.
A match proves byte identity only. A pack with unrecorded origins remains
diagnostic. Submission still checks the benchmark fingerprint. Finish old
runs on their original checkout and freeze new paired studies after upgrading.

中文说明　评审时将题族、阶段和来源状态一起核对，把输出单独保存在评测方。
启动时传入评审时留存的摘要，避免中途调换阶段或移除来源声明。摘要一致只说明
题包内容未变，仍需独立确认授权和盲测资格。

```bash
python3 build_retriever.py init "$RUN" --pack "$PACK" --pack-sha256 "$APPROVED_SHA"
python3 build_retriever.py checkpoint "$RUN" first.mjs --pack "$PACK"
python3 build_retriever.py final "$RUN" last.mjs --pack "$PACK"
```

The development workspace always uses public examples. Supplying a pack
replaces both evaluation stages. The fingerprint binds the pack contents,
so an omitted, changed or invalid pack after initialization cannot silently
fall back to public scores. Each submission verifies the pack once and keeps
the stage assignments and file hashes on the operator side. When grading
reaches a task, it checks the same bytes it will parse against those hashes.
A changed task stops grading before the module sees the changed input.
Keep the pack read-only throughout. This check does not monitor files after
their last read. Use a new run when changing the operator version.

中文说明　每次提交都重新核验题包。评测端保留分组和文件摘要，逐题读取时先核对
即将解析的原始字节。若后续题目在判分期间被替换，评测会在向检索器传入变动内容前停止。
题包仍须全程只读。已读完的文件没有持续监控。更换评测代码后请新建运行目录。

Inspect groups and per-case reports only on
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

For autonomous and fixed-window builds the operator checks the clock again
after staging feedback, immediately before renaming it to `feedback.json`.
If the window has closed, discard that staging file. A timely candidate
remains eligible. The rename itself can finish after the check.

A `feedback` event records publication after the rename. Compare
`checkpoint_sha256` with the graded checkpoint module and `feedback_sha256`
with the exact UTF-8 bytes of the aggregate, including JSON spacing and key
order. Use the run's original benchmark version. Earlier events lack these
digests. Leave them unknown. For new runs, final grading and reuse
verify both digests against the checkpoint and its aggregate. A publication
must follow the checkpoint and precede the seal. A second publication or an
event declaring no final contradicts a successful trial. A checkpoint can
still be graded without publishing feedback. On reuse, legacy publications
lacking both digests remain unverified. Keep their scores separate.

**中文**　检查点可以已评分但未发布反馈。新试验在最终评分和复用时核对检查点代码、反馈原始字节与发布顺序。最终回执单独保留这次核对所需的摘要，未发布也会记录。旧版缺少两个摘要时，反馈内容仍未知。要证明 Agent 确实读过反馈，还需核对同次试验的工具返回。

A builder may receive the same aggregate on
stdout and read it again from the file. Count one checkpoint. To claim the
builder saw the result, verify the matching tool return in that trial.

`family_recall` averages case recall within each family and then weights
families equally. For example, finding 1 of 1 and 1 of 3 required records
in two single-case families gives a mean of 2/3 and a pooled recall of 1/2.
The aggregate alone cannot recover the number of records found.

Keep `started.json`, `events.jsonl` and stage reports private. Preserve failed
attempts. Record delivery rate as well as scores, time to first feedback,
remaining time at submission, tool and token usage. Report a timeout as a
missed delivery. Separate setup or inference faults from agent failures.
An interruption ends that attempt. Retain its directory and start a new run.
The optional `--pack` takes the same external release described above.
Pass `--pack-sha256 "$APPROVED_SHA"` to `autonomous.py` for the same preflight. The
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

For a fixed window, the operator timestamps the snapshot as soon as it
finishes reading the bytes. A read finishing exactly at the deadline is late.
Writing the snapshot and sealing the last timely save may finish later.
The operator checks the same capture timeline before final grading and when
reusing the product. Checkpoints, saves and explicit finals must be read
before the deadline, in nondecreasing time order. A fixed window may seal
only its last timely save. No further capture can follow a final. Keep
feedback publication and worker exit separate from module capture.

**中文**　固定预算以操作端读完快照的时刻为准。恰好到达截止时间的保存不计入。写盘和封卷可以稍后完成，最终评分和复用都按采集顺序核对。检查点和主动提交的最终版本也必须在截止前读完，封卷后不能追加采集记录。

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

### Repeating a builder arm

Two runs with the same settings can produce identical modules. Before starting
a repeated study, allocate one random label per **builder attempt** in a private
roster. For example, generate each label with
`python3 -c 'import secrets; print(secrets.token_hex(16))'`. Record its arm,
repeat and budget. Give a retry a new label and retain the failed attempt.
Use opaque labels without personal information or credentials.

1. Pass `--assignment "$LABEL"` to `builder_loopx.py`. The operator records
   the label digest in the start record and final capture. The builder workspace
   receives neither the label nor its digest.
2. When running `paired.py --freeze`, pass `--expect-assignment "$LABEL"` from
   the original roster. A missing or different label stops the freeze before
   image creation. The study includes the digest, so the binding on each
   downstream receipt covers this assignment. Reporting an existing study uses
   that frozen plan as usual.
3. Direct `acceptance.py` checks the same option against the builder archive.
   Direct scoring alone cannot associate old solver receipts with a specific
   build of identical bytes. Use paired studies for that comparison.

Omit both options for unassigned runs. Keep existing studies on their original
checkout because the runtime fingerprint changes. Check roster completeness,
label uniqueness, host execution and actual charges independently. Assignment
checks cannot detect using the same label twice or rewriting the roster.

中文说明　同组多次构建时，开跑前给每次尝试分配独立随机编号。构建时用
`--assignment`，冻结研究时从原始分配表取出 `--expect-assignment`。
重试另编新号并保留先前开销。编号匹配不证明实际执行或付费。

#### Check the comparison before launching solvers · 求解前核对分组

For a fixed-window comparison, keep the original assignment table outside
the checkout and solver workspace. Use one row per intended build, keyed by
its private label. This example abbreviates the random labels.

```json
{
  "first":  {"arm":"turn","entry":"loopx-planned","repeat":1,"seconds":1200},
  "second": {"arm":"turn","entry":"loopx-planned","repeat":2,"seconds":1200}
}
```

After freezing each study, make a separate location file. Resolve relative
paths from this file's directory. Each study directory contains `study.json`.

```json
{
  "first":  {"run":"runs/a","study":"studies/a"},
  "second": {"run":"runs/b","study":"studies/b"}
}
```

```sh
python3 audit_roster.py "$PRIVATE/roster.json" "$PRIVATE/paths.json"
```

The optional audit compares the supplied slots with their recorded starts,
final captures and assigned studies. It checks a common build window,
version, brief, client, revision, workload, model and effort. Repeats of the
same arm and entry must keep the remaining builder settings. Frozen solver
plans may differ only in study ID, assignment and product module digest.
Two distinct attempts may deliver identical bytes. Keep the count of
distinct modules separate from the number of assigned builds.

A mismatch stops this check. Keep missing attempts and retry costs in the
operator record. Check the intended grid against the original roster
independently. A consistent subset in both files, a shared bad setting or
a rewritten roster can escape comparison. Continue to use the original
admission and report checks for each study. This audit runs no solver,
checks no live image and grants no authority to start a study.

中文说明　先独立留存分配表，再按每个编号登记构建和研究目录。运行上面的
命令可查漏项、错放、重复占位和组间条件漂移。两次构建可以生成同一份代码。
实验组数与重复次数取自原表，须另核对预定方案。两份表同时漏项、所有组共用
的错误、真实执行和账单仍需独立复核。不要把分配表或本机路径交给求解器。

#### Would the audit notice if every arm lost the same measurement?

Suppose a study requires both retrieval and delivery. If every plan omits
`two_layer`, the plans can still agree with one another. Likewise, dropping
the same repeat from both files leaves a consistent subset.

Before starting builders, prepare a private JSON object with three keys.
[The two-repeat fixture](../test_audit_roster.py) has a complete worked
example in `Roster.design`. Use the settings for your actual builders.

| Key | What to freeze |
| --- | --- |
| `grid` | Map each assignment label to `{"slot": …, "settings": …}`. Use the intended roster row and every resolved builder setting from `builder_loopx.py`, omitting only `assignment_sha256`. |
| `inputs` | The prepared run's `version` string, `brief` (SHA-256 of the workspace instruction bytes) and `client` (SHA-256 of `autonomous.CLIENT`). |
| `common` | The intended `paired.freeze` study fields, including runtime, views, images, lineages, rates and repeats. Omit `id`, `assignment_sha256` and the product entry in `providers`. Keep `product` and the remaining provider map, even if empty. |

Match the JSON types produced by the entry point. For example,
`paired.py --freeze … --rates 1 2 3` stores `[1.0, 2.0, 3.0]`. Enter those
floats in `common.rates`. If the option is omitted, use `null`. The Python
fixture passes integers directly. Their digest differs even though the
prices are numerically equal.

Use the prepared inputs and independently approved conditions. Save the
digest with the original design outside the run directory before collecting
results. JSON object order and file formatting do not affect it.

```sh
python3 -c 'import sys, acceptance, audit_roster
from pathlib import Path
print(audit_roster.design_sha256(acceptance.load(Path(sys.argv[1]))))' "$PRIVATE/design.json"
```

After building and freezing, pass that earlier digest to the same check.

```sh
python3 audit_roster.py "$PRIVATE/roster.json" "$PRIVATE/paths.json" \
  --expect-design-sha256 "$DESIGN_SHA256"
```

A mismatch stops the audit. A match adds `design_sha256` to the summary.
This compares recorded settings with the supplied reference. It cannot
prove when the reference was created, that builders ran independently,
or that a particular module was submitted first. Retain the original
study bindings and the costs of all attempts separately.

Before the first solver request, check each newly frozen two-layer study
against the actual export directory. The roster checks the plans. A
single trial checks only its own task. A stale verifier in a sibling task
can still prevent the whole panel from being scored.

```sh
python3 paired.py "$STUDY" --exports "$EXPORTS"
```

This reads the full panel without starting a solver. An empty study should
report zero observations and `two_layer: null`. On a mismatch, recover the
pinned checkout and exports or freeze a new study separately. Preserve the
original study and all attempted work.

中文说明　所有组一起少测一层，两份清单同时少一轮，组间仍可能完全一致。
开跑前独立保存预定分配、构建输入和研究条件的摘要，冻结后用上面的参数复核。
命令行单价按浮点数填写，未指定时填 `null`。发出第一份求解请求前，
逐个研究对实际导出目录运行完整双层报告，防止别题的旧判分器拖到最后才暴露。
研究编号和交付文件在开跑前尚未产生，仍须另核交付归属、重试和实际费用。

### Configuration

Omitted task entry, iteration context and context delivery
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

**Builder usage.** The operator counts the last cumulative snapshot in each
native session once. When the session also reports individual responses,
their input, cached input and output must add up to that snapshot. Check
each reported thread total along the way. A repeated response ID within
one build, inconsistent counts or a response model that conflicts with
the pin stops grading. Inspect the original logs before rerunning.

The worker exit event includes `usage.reconciled_responses` only when every
session reported matching detail. Snapshot-only sessions still contribute
to token totals. Keep the response count unknown for those builds. Even a
match cannot account for requests with no recorded response. Reconcile
failed attempts and actual charges separately with the provider.

A `compacted` event can reference a response by `compaction_response_id`,
a copy in `latest_token_usage_record`, or both. Check these against the
latest response in that session since the previous compaction. A copied
record must match the response identity, model and the three measured
counters at each reported level. A missing or conflicting reference stops
grading even if the remaining totals agree. Markers with neither field
still contribute no tokens. Never add a copied response to the total.
A repeated snapshot can precede a later update. The final snapshot still
has to reconcile. If both the response and its reference disappear,
these checks alone cannot detect the missing work.

中文说明　压缩事件引用的响应须在同一会话中有可核对的原记录。即使剩余
明细与累计值相符，引用丢失或矛盾也会阻止评分。内嵌副本不重复计费。
没有引用的旧标记仍按原方式处理。原记录和引用一起丢失时，仅靠本地日志
无法证明计量完整。

When a response reports `turn_token_usage`, the operator checks its cumulative
counts against the responses for that native turn in the same session. An
unbound or inconsistent total stops grading. If every response supplies that
detail and every session reconciles, `usage.turn_usage` splits the existing
totals into `completed` (task_complete), `aborted` (turn_aborted) and
`unresolved` (neither or conflicting markers). Each bucket counts turns with
recorded responses, responses and their tokens. Repeated markers count once.
A retry in another turn cannot erase the interrupted turn's cost. Do not add
these subtotals to the overall usage. An absent breakdown means unknown.

These are native turn outcomes. Scheduler wakes, task success, provider
charges and unreturned requests require separate evidence.

中文说明　有逐轮累计值时，先在同一会话内逐条对账。全部记录齐备时才分列
正常结束、中断、结束状态不明三类原生轮次。只计有响应记录的轮次，重试成功
仍保留原轮用量。分项已含在总量中，缺失不能按零算。调度次数、工程验收和
实际账单仍需另行核实。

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

For assigned fixed-window builds, archive the **completed** operator journal
(`events.jsonl`) and store its SHA-256 separately against the assignment before
analysis. Use a read-only copy of the run. After the roster check, replay the
same predeclared whole seconds on each sealed archive from Python.

```python
from audit_roster import capture_curve

curve = capture_curve(
    run, [300, 600, 900, 1200],  # run is a pathlib.Path
    expect_assignment=label,
    expect_events_sha256=journal_digest,
)
```

Each value is the last module digest observed at or before that second,
or `None` before the first capture. An early exit leaves the last capture in
place. The helper verifies every captured file, even a change reverted between
two observations. A missing file or a changed journal makes the curve
unverified. Keep the attempt in the denominator and report its final result
separately. A successful client save only queues bytes. Two saves may yield
one capture. A digest computed from the archive under review cannot establish
that its journal is complete. Keep labels, digests and archive paths private.

中文说明　在开跑前定好观察时点。每次构建结束后按分配号另存完整事件日志的
SHA-256。用只读归档核对所有候选，按操作者实际读到的版本回放。首次捕获前
记未交付。缺文件或日志对不上时，曲线标为无法核验，保留该次尝试并另报终局成绩。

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

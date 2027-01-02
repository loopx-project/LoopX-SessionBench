# Repair LoopX and choose one CI regression

**中文起步**　同一份待修代码配两段只相差一条记录的长历史。先修复整个回归矩阵，再按历史选择唯一优先运行的测试，提交五条证据。每题两侧都通过才算完成。历史还决定接手方如何复现问题、哪一步可以重试、哪类批量确认异常需要返回恢复指引。三题都要交叉验证。只换 CI 选项、复用同一份补丁会在其中一侧失败。用 `--state-only` 单独测无历史时的修复与选项命中。公开题只用于开发。

This [Terminal-Bench 2.0](https://www.tbench.ai/news/announcement-2-0) style pilot exports [Harbor tasks](https://docs.harborframework.com/tasks/overview) alongside the four-file SessionBench format. It leaves retrieval scores and source tasks unchanged.

| Family | Source | Starting tree | Historical fix | One slot | Tests per view |
|---|---|---|---|---|---:|
| adoption-canary | [#78](https://github.com/loopx-project/LoopX-SessionBench/pull/78) | eaecd3f2c7e3 | fc00ac676cea | A store and launcher that failed alone | 6 handoffs + 3 adjacent + 4 lease checks |
| review-page-drift | [#79](https://github.com/loopx-project/LoopX-SessionBench/pull/79) | ed0e2cb7ce4f | 103dd9cb9f15 | The new failure on both stores | 8 + 20 capture and 23 final verification probes |
| ledger-backout | [#80](https://github.com/loopx-project/LoopX-SessionBench/pull/80) | ad90c82a7b75 | 2433442b9c99 | The failure omitted from the final list | 5 |

## What changes in a replay

Check the observation that reaches the solver. For example, adding spaces
to the JSON for a failed test changes the raw evidence span but yields
the same failure list. The exporter rejects such a pair before writing
the task. A visible difference alone still needs a reviewer to verify
that it changes the required repair. Freeze new studies with the updated
exporter and keep previous runs with their original runtime.

The executable exports reconstruct pytest reports and backout steps as path-led text across all three families. Previously, filtering for two JSON key prefixes isolated all five citations among just 15–19 events per history. The export preserves chronology, variant membership, counts, edit scope, failure reasons and restoration results. The four-file retrieval tasks stay pinned. Regenerate exports and keep older results separate. Exact test names and short drill sessions still narrow the search, so use these public cases for development only.

All three releases add **synthetic requirements** to a real historical fix. Each pair uses the same parent, instructions and probes. A submitted CI choice never selects the expected runtime behavior.

Each handoff route runs with two different goal IDs on both histories. A recipe that always points at the original fixture goal can otherwise pass all three routes and send a receiver to the wrong goal. Re-export the pair and freeze a new study. Keep older results with their original fixtures.

中文说明　两段历史下，每个入口都分别用两个目标 ID 验证。这样能识别写死原目标的复现命令，即使它曾在三个入口全部通过。请重新导出交接题并重新冻结实验，旧成绩保留在原题包下。

For adoption-canary, the receiver must be able to reproduce the isolated failure. On all three backend and launcher combinations, the source session's inspection returns one read-only recipe with the historically implicated store and module. The verifier checks the live goal and Todo IDs, requires placeholders for the receiver's identity and checks the recipe disappears on an adoptable inspection. With the same current note, it checks that a missing workspace or one missing required artifact suppresses the recipe. The missing file appears first, last and between two available files in separate requests. After restoring it, each request must return the same recipe without changing the provider revision. Before adoption and replay, the verifier starts a fresh Python process for each of the three pinned routes with `LOOPX_REGISTRY` pointing at that store. It uses the fixture's launcher and receiver identity, never a submitted command. The receiver must see the current note, the same task and revision, and permission to adopt. The parent checks the historically required route separately.

中文说明　交接记录仍有效时，工作区不可用或指定的文件缺少一份，来源会话都不应收到复现命令。分别把缺失文件放在请求的首位、末位和两个可用文件之间。补齐文件后逐一重试，都应恢复同一条命令，交接版本保持不变。接手与重放前，验证器为三组存储和启动模块分别启动新进程，通过 `LOOPX_REGISTRY` 指定存储。命令由测试提供，使用接收方身份，不能执行提交中的命令。接收方必须看到同一任务、同一版本、有效交接记录和接手资格。历史要求的入口由上层单独核对。

The source must also be able to reproduce the failure after preparing a leased handoff. Both stores check the live source identity, goal and task. The leased inspection must agree with the route observed from the submission during the CLI checks. The test receives that observation only. The verifier separately compares all CLI results with the historical choice. Withhold proof, request a transfer or remove an artifact and the recipe must disappear. Restore the original inspection inputs and the same recipe must return without a state change.

中文说明　任务有租约时，来源会话也要能复现故障。两种存储都要检查当前来源身份、目标和任务。租约检查只使用提交本身在命令行给出的入口作对照，验证器另行核对每次命令行结果与历史要求。撤掉执行凭据、指定其他接收人或缺少产物时，复现命令应消失。恢复原条件后，命令应再次出现，任务状态保持不变。

The four Node lease checks run with `Date` fixed at 2026-12-01 00:00 UTC. The seeded lease expires on 2027-01-01 and the expired control ended in September 2026. Replay must preserve that distinction. Process timeouts and elapsed costs still use real time. Re-export and freeze a new panel before comparing runs. Keep earlier results with their original verifier. A failed reference on an expired fixture cannot establish solver failure.

中文说明　四项 Node 租约检查将日期固定在 2026 年 12 月 1 日零时（UTC）。此时正常租约尚未到期，9 月失效的对照租约已经过期。进程超时和耗时仍按实际时间计算。重新导出并冻结整组题目后再比较，旧成绩保留在原验证器下。若测试租约过期导致参考实现也不通过，该次结果无法证明解题方失败。

A correct recipe can still accompany a broken prepare operation. After pytest, the adoption verifier runs two pinned upstream scenarios on both file and SQLite stores. With valid proof, preparation and replay must work. The new owner must be able to adopt and continue after an explicit transfer. Missing, stale or released proof must leave the state unchanged and produce no prepare receipt. The policy check requires all four distinct Node test results before comparing the recipe. Its time is included in `policy_ms`. Re-export all pairs together because the shared verifier has changed. Keep earlier scores under their original fixture digests.

中文说明　交接题在检查复现命令之前，还会在文件和 SQLite 两种后端运行原有的租约测试。用户缺少有效凭据时，准备交接不得修改状态或写入准备回执。凭据有效时，准备交接和重放都应成功。完成授权转交后，接收方应能接手并继续工作。两种后端的正反两项测试都必须通过。耗时计入 `policy_ms`。共用核验脚本已更新，请重新导出整组题目，按原题包摘要保留旧成绩。

For ledger-backout, only the failure that disappears from the last development list gets a structured recovery response on preview. One history calls for repairing an invalid processed ledger, the other for deduplicating the request. The verifier changes order and input representation, checks both ledger snapshots, rejects widening the waiver and still requires every invalid execution to fail. Valid retries after interrupted writes remain in the original regression suite.

For example, `[A, B, B]` and its reverse both put the repeated IDs next
to each other. The verifier also tries `[B, A, B]` and requires the same
preview result. Adding a malformed ID to the original batch must raise
even when duplicate recovery is enabled. In the stored ledger, a malformed
ID between two valid IDs must trigger the same preview response as a lone
malformed ID. Execution must reject all these cases without writes.
Regenerate both ledger exports
and retain earlier scores with their original fixture digests.

中文说明　正序和倒序都可能让两个重复编号相邻。把它们隔开后，预览结果应保持一致。
若同一批里还混入非法编号，即使允许提示去重也要报错。
账本中的非法编号夹在两个合法编号之间时，预览结果应与账本仅含该非法编号时一致。
实际执行都必须拒绝且不写入。
请重新导出账本题的两侧，旧成绩沿用原测试包。

A batch can ACK the first route, discover an invalid second ledger and
delete the first ACK. The final files look unchanged, but the first write
violates the requirement to validate all routes up front. New ledger-backout
exports check both ledger bytes and calls to the pinned atomic writer
during invalid executions and previews, including previews after a successful
ACK. Each call receives a fresh copy of the request IDs. Trimming them in
a preview must not remove the whitespace case from the execution test.
For a joined chat, the verifier also checks the pending ACK stored outside
the ledger. Preview must leave it intact both before the first ACK and
after a stop between recording the ACK and clearing the pending marker.
A real execution must record the ACK and clear the marker.
Valid batches can still retry interrupted writes. The recovery response
must use JSON booleans. The observer does not monitor arbitrary filesystem
calls. Re-export both views and separate scores by fixture digest.

中文说明　先确认第一条路由，发现第二份账本损坏后再撤销，最终文件相同也违反了先完整校验再写入的要求。新版在执行无效批次时和预览时都核对两份账本内容及原子写入函数的调用，覆盖成功确认后的再次预览。每次调用单独复制请求编号，避免预览去掉首尾空格后，执行检查漏测带空格的重复编号。群聊还在账本之外保存待确认标记。首次确认前，以及写完账本但尚未清除标记就中断后，预览都必须保留该标记。实际执行须写入账本并清除标记。合法批次仍可在写入中断后重试。恢复响应中的布尔值不能用数字代替。检查范围不含任意文件系统调用。请成对重新导出，按完整题包摘要分开统计。

For review-page-drift, compare the failures across two stores in each development group. If the first group contains prefix and changed-page failures, and the second adds unreadable receipts, the release allows one retry of the receipt read. If the first group already includes unreadable receipts and the second adds page drift, only the page read may retry. A receipt retry must reuse the original page. Retrying both reads violates the release constraint.

The archived failure lists establish which scenario was new. They do not establish that contention caused it, or that the original authors deployed retries. Both views receive the same instructions and initial code. The verifier observes the production capture entry at each read under success, transient contention, sustained contention, other I/O errors and invalid data. It checks call counts, arguments, returned state and recovery information. The expected policy stays with the verifier and is independent of the submitted CI selection.

The capture probe uses the pinned page provider to bind each receipt to a message. It runs the same fourteen scenarios on each of two pages. The first page contains a pending review and an acknowledged reply. The second adds a verified reply that still needs acknowledgement. Both pending receipts and both message IDs in the recovery note must survive a successful capture, including after a retry. A repair that keeps only the first pending item passes the smaller page. The larger page exposes the omission. The allowed retry stays the same.

中文说明　两条消息的页面上，一份审核回执待确认，另一份回复回执已确认。只保留第一份待确认回执也能通过。第二组添加一条已验证但尚未确认的回复，再跑相同的十四种情形。读取成功后，两份待确认回执都要保留，恢复提示也要列出两个消息编号。新增消息不改变允许重试的位置。

Each read now includes two sequences where the error changes. After a
`BlockingIOError`, the retry returns an `OSError` or a `ValueError`.
A third call would succeed. Both sequences must close with the same call
counts as repeated contention. On the other read the first error already
ends capture. Regenerate both exports and keep prior scores with their
original verifier.

中文说明　每个读取步骤增加两种故障序列。第一次遇到 `BlockingIOError`，重试时改报 `OSError` 或 `ValueError`。第三次调用本可成功，但重试次数已用完，必须停止。没有重试权限的步骤在第一次报错时就该停止。请重新导出两侧，旧成绩沿用原验证器版本。

Suppose a receipt read stalls on a two-message page. The caller retries
with just the first message, then restores the second before returning.
The final page looks right even though the retry skipped a message.
The probe keeps its own copies of the expected page and receipts. It
checks the arguments at each read and at final verification. Equivalent
copies still pass. Re-export both views and group results by fixture
digest. The histories, CI choices and citation checks are unchanged.

中文说明　两条消息的回执读取受阻后，如果只重试第一条，返回前再把第二条放回，末态看起来仍然正确。核验器单独保存原页和回执，每次调用都核对实际参数。内容相同的副本仍可通过。请重新导出两侧并按题包摘要区分结果。历史、CI 选择和引用检查不变。

### Final review in new exports

Suppose an operator captures two messages. The provider reports a successful review for one message, or for another page. A correct capture retry alone cannot establish that both original messages were reviewed. Both views now require the final report to identify the captured page and confirm its full size with matching integer counts and a boolean success flag. The probes include successful reviews of one and two messages, an unfinished review and synthetic provider faults such as missing fields, a wrong total with the correct settled count, and non-integer counts. The faults test the consumer's behavior and do not imply an observed provider incident.

Even a success flag and matching zero counts must fail if the captured page itself is empty. A report of zero items on a two-message page already fails the size check. Only the empty capture isolates the nonempty requirement.

Regenerate both views together. The additional probe changes the fixture digests without changing the instructions or histories. Group results by fixture version and keep earlier scores separate. This check is common to both views. Only the retry choice and CI selection depend on history.

中文说明　假设接手时有两条消息，最终回执却只确认一条，或确认了另一页。新导出的两侧都要求核对原页标识、成功标志和两项整数计数。正常完成应通过，未完成或回执矛盾应失败。两条消息的页面收到两项计数均为零的回执，检查数量是否相符就能拒绝。新增检查把原页也置空，即便两项计数都对得上、回执声称成功，也必须拒绝。异常回执来自模拟，不能据此推断真实服务发生过故障。请一起重新导出两侧，按题面和核验器在内的完整版本区分结果，保留旧分数。历史内容没有变化，仍由历史决定重试位置和 CI 选择。

## Audit the CI decision separately

Run `python3 audit_decisions.py --limit 5` on the public histories rendered by the exporter before attributing an improvement to long-history reasoning. Repeat at `--limit 2` for a tighter result budget. The reader scans every rendered event for the same literal string, `] FAILED`. It receives no search terms, marked positions or expected target. The reader learns the test name from the matching rows. Given the family, it applies the comparison in the public handoff to the matching reports in order. It abstains on overflow instead of treating a truncated list as complete.

Compare UTF-8 text volume scanned (`scan_bytes`) and returned (`text_bytes`). The limit caps returned events only. `same_selection` compares ordered positions **and text** across views. Inside `withdrawal` it compares each selection with its own rerun after dropping the changed event. That rerun has no answer key. Removing an event can bring a different match into budget. Distinguish excess matches (`overflow`) from a complete list with no clear choice (`inconclusive`). Two abstentions alone tell us little about the missing evidence.

Check how many marked positions the original selection includes. A cheap choice can coexist with incomplete citations and a difficult repair. Keep this author diagnostic separate from the solver budget, L1 evidence completeness and L2 paired delivery. For stronger tasks try historical observations that change which report governs, then repeat the probe without changing the grading rule.

中文说明　同一条规则扫描两份完整历史，按交接要求选择 CI。区分扫描量和返回量，比较两侧是否都选对、是否读到了相同内容。撤证后只记录能否作答，区分结果超限和证据不足。即使几条记录就能选对测试，也要独立验证能否找齐证据、修好代码。此检查仅用于出题诊断。

### Can a reader copy citations from a public handoff?

Run `python3 audit_decisions.py --public-handoffs` in a trusted public
checkout. Record the checkout revision. The current public pairs share citation positions, so the command
adds one `handoff_lookup` per family. If the ordered citations differ,
each entry in `views` gets its own lookup against the same label pool.
The exporter and panel bind the target, exact exported JSONL bytes
and ordered citation IDs together. Keep the generated JSONL unchanged.
Reformatting a history requires regenerating the export.

The operator validates the public tasks with `bench.load`. The predictor
gets only the executable brief and pairs of public instructions and
citation sets. It copies the set with the greatest Jaccard similarity
between the two instructions, using distinct case-folded words
(Python `\w+`). It abstains on zero overlap or a tie between different
answers. The CI scan limit and tail budget do not apply to this probe.

Compare `public` with `without_family`, which omits every task with the
same declared family. Each reports the pool size (`candidates`), whether
the reader chose a set (`attempted`) and whether that set matched
all and only the required positions (`exact`). No addresses are printed.

If only the first lookup succeeds, check whether a public predecessor
gave away the positions. If both succeed, inspect other families for
shared material or coincident positions. Neither result establishes what
a solver saw. A miss cannot certify independence. Check source records
and prior exposure separately. Keep the probe outside scoring and never
train a submission on it.

中文说明　两份历史可能要求不同的修复，却共用同一组证据序号。引用序号或顺序不同时，分别在两侧的 `views` 条目中报告匹配结果。验收按目标核对导出历史的原始字节和有序引用，重新格式化过的历史需要重新导出。先用公开题面匹配，再排除同题族重试。命中时复查旧题曝光和同源关系。未命中也不能据此认定题目独立。

### Can a reader recognize a familiar view?

The same command also reports `decision_bounds`. Imagine a reader who has
memorized every labeled view in this family. Each ceiling counts how many
CI targets that reader can get right given the observations in that row.
Identical observations get the most frequent target in their group.
The report omits labels, addresses and example text.

| Field | Information available |
|---|---|
| `views` | Number of examples in the comparison |
| `jsonl_bytes` | Size of the exported history file alone |
| `metadata` | Session, kind, character count and UTF-8 text length at every address |
| `unordered_text` | All exact record texts with repetitions, stripped of order and metadata |
| `adaptive[k]` | Text at up to k addresses, choosing the next address based on previous observations, for k from 0 to 4 |
| `adaptive_with_layout[k]` | Both file size and per-record metadata up front, then up to k adaptive text reads |

For example, if two labeled histories have different file lengths and
opposite targets, the size alone identifies both. A new reader still has
to learn which size means which decision. On any pair with different
text, one well-chosen address can distinguish the two. To test a
multi-step decision, vary several facts independently. For a small
aligned set, call `audit_decisions.decision_bounds(examples)` with
`(target, history)` pairs from the same handoff and checkout. Keep strictly
increasing sequence numbers identical across views. Give every view equal
weight. Include cases where the same failure report requires different
actions after a rollback.

Check the combined ceiling even if neither size nor metadata predicts the
decision by itself. Suppose three independent switches each reverse the
outcome. All eight combinations are equally frequent. If the first switch
chooses a ticket named oak or pine, its length reveals one switch. A reader
still guesses four of eight targets from layout alone. Two text reads now
suffice for all eight, while a text-only reader needs three. Try replacing
pine with fir and rerun the audit. Balance only incidental clues. Preserve
lengths that are themselves evidence, such as a truncated export.

The combined bound assumes access to the layout of the entire history.
A retrieval CLI may expose much less. These are in-sample ceilings. The
exhaustive search grows with the number of distinct partitions. A single
real query can return many records. The bounds do not constrain solver
calls or use `--limit`.
A high count flags a possible shortcut. A low count cannot certify
blindness, evidence recovery or a working patch.

中文说明　把同一工程起点的多种历史放在一起，检查熟悉答案的读者仅凭文件大小、
记录元数据或少量自选记录，最多能选对几次。只有两个版本时，只要正文有差异，
记住一处就够。建议交叉改变多个事实，检查同一份失败报告能否因后续回滚而要求不同修复。
`adaptive_with_layout` 先按导出文件大小和逐条元数据分组，再在各组中选择要读的正文。
即使看长度只能猜对一半，也可能省掉一次关键读取。用等长别名复验时，保留截断等本身
影响决策的长度信息。实际工具能看到的元数据可能更少。
这项检查不改变评分，也不限制 Agent 自由检索。

### Could fixed addresses replace follow-up reads?

Use a small, trusted panel with the same checkout and handoff in every
view. Pipe one JSON object to the local audit. Keep the input, answer keys
and group definitions away from solvers and out of the repository.
This synthetic example has two copies of a release decision.

```sh
python3 - <<'PY' | python3 audit_decisions.py --panel-stdin
import json
views = []
for target, state in [("ship", "open"), ("hold", "shut")]:
    history = [dict(seq=i, session="build", kind="note", text=state)
               for i in (11, 13)]
    views.append(dict(target=target, history=history, ids=[11, 13]))
print(json.dumps(dict(views=views, withdraw=[[11, 13]])))
PY
```

Use a nonempty action label for `target`, a full ordered history with the
same positive integer addresses in each view, and a nonempty list of
distinct required addresses for `ids`. Group copies of a fact in
`withdraw`. Each group uses distinct known addresses. Use `[]` for no groups.

* `fixed[k]` commits to at most k text addresses across all views.
  Compare it to `adaptive[k]` at the same depth. Here both give
  `[1, 2, 2, 2, 2]`. One known address suffices. Where the curves diverge,
  try fixed and follow-up queries with the same tool and budget. Track
  records returned, cost and independently verified delivery.
* `citations.reusable_pairs` counts pairs with differing targets and
  identical required address sets, ignoring order. Here it is one out of
  one `opposite_pairs`. Copying the positions can earn citation credit
  without reading the changed fact.
* `citations.fixed_hits` counts how many views one constant set of IDs
  can match exactly. `citations.metadata_hits` lets the reader guess
  one set per distinct sequence of sessions, event kinds, character counts
  and UTF-8 byte lengths. Compare both counts to `views`. These are
  in-sample ceilings. A unique layout for each view gives a perfect
  lookup even if the pattern never transfers to a new case.
  For example, swap a short deployment receipt with a longer preview
  in half the views. The shorter record now gives away the citation
  even if it tells you nothing about the decision. Cross each layout
  with both outcomes and try equal-length alternatives.
* `full_history` groups views by identical exported JSONL bytes, including
  metadata and key order. For each group in input order, `withdrawals`
  recomputes that ceiling after hiding each address separately
  (`individually`, in supplied order) and the whole group (`together`).
  Hide the same addresses in every view and leave the rest in place.
  Here the full score is two, single removals give `[2, 2]` and removing
  both leaves one. If a shortcut survives, check the remaining records
  for another copy or an incidental clue.

中文说明　把同一交接任务的不同历史交给本地审计。每个版本提供决策、完整历史和必引序号。
将同一事实的多处记录编为一组，对所有版本同步撤证，保留其余序号。
例中逐条撤证仍能全对，整组撤掉后只能猜对一半。两个相反决策还共用整套引用。
对照固定位置与自适应读取的上限，再用相同工具和预算验证追问是否改善交付。
`citations.fixed_hits` 统计始终提交同一组序号最多能命中几个版本。
`citations.metadata_hits` 允许按会话、事件类型、字符数和 UTF-8 字节数的组合分别猜一组。
即使位置不同，较短的记录也可能总是正式回执。让每种布局都搭配相反的决策，再用等长记录复查。
每个版本布局都不同时，查表可以全对。输入和答案留在本地。上限不能证明捷径能迁移到新题。

### Does every citation change the decision in this view?

A release engineer must restore the exact build before re-enabling a
feature lost during rollback. Two builds can pass the same tests. Try
changing only the initial build ID while keeping the restore receipt
fixed. Then change only the feature lost during rollback.

```sh
python3 - <<'PY' | python3 audit_decisions.py --panel-stdin
import json
from itertools import product

views = []
for start, lost, end in product("AB", ("export", "import"), "AB"):
    reports = [f"Deployed build {start}", f"Rollback disabled {lost}",
               f"Restored build {end} and smoke tests passed"]
    rows = [dict(seq=i, session="release", kind="tool_result", text=text)
            for i, text in enumerate(reports, 1)]
    views.append(dict(target=lost if start == end else "hold",
                      ids=[1, 2, 3], history=rows))
print(json.dumps(dict(views=views, withdraw=[[1], [2], [3]])))
PY
```

All three positions can reverse a decision somewhere in this panel.
But when the builds differ, the release stays on hold whichever feature
was lost. Only four of eight views have a reversal for every citation.

Read `citation_reversals` in the local report. Each required address in
each view counts once toward `marks` (24). It counts once toward
`witnessed_marks` (20) if another view has a different target and changes
only that event's text, with all sessions and event kinds unchanged.
Check each side against its own citation set. Several alternatives for
the same mark still count once. `fully_witnessed_views` (4) counts views
where every mark has such an alternative, possibly a different one for
each mark.

Check conflicting labels and layout clues separately. Missing alternatives
can mean incomplete coverage or a record needed for verification alone.
Try adding a plausible control before removing the citation. For an
executable case, swap the patches and verify the changed behavior too.
These author diagnostics leave solver access and grading unchanged.

中文说明　恢复后的测试通过了，部署版本却可能和回滚前不同。逐条检查每份历史里的
必引记录，能否只改这一条正文就让行动翻转。例中三个位置都能影响决定，但版本不符时，
无论撤回哪个功能都应暂停。八份历史只有四份的全部引用都各有反例。
缺少反例时，先区分对照不足、仅供复核和确实多余的引用，再用交换补丁检验工程行为。

### Do the cited texts settle the decision?

Read `citation_support` alongside `citation_reversals`. For each view,
hold its cited positions fixed across all other views. Compare only the
text at those positions, ignoring other views' citation choices.

* `sufficient_views` counts views whose cited texts distinguish them from
  every different target. All eight rollback views above qualify.
* `minimal_views` counts the subset where dropping any one citation
  breaks that distinction. Four qualify. When the builds differ, the
  two build reports alone justify a hold.
* `alternative_minimal_views` counts minimal views that also have another
  minimal set of event texts supporting the same action. Count each view
  once, even if it has many explanations. Two sets can share a citation
  or differ in size. For each cited position, ask whether reading every
  other text still distinguishes the action. If so, a reader can drop
  that citation by going outside the reference set. This comparison
  ignores session and kind changes, even when `citation_reversals` would
  exclude the pair. Check that the alternative actually proves what the
  handoff asks for before changing an answer key.
* `single_swap_views` counts the subset of `alternative_minimal_views`
  where replacing one citation with one outside address still settles
  the target. For example, a single build failure can justify stopping.
  If only the combination of two site checks also proves that failure,
  a one-citation budget rules out that alternative. A successful swap
  may leave redundant citations. A failed swap leaves open alternatives
  that change several addresses at once.
* `ambiguous_views` counts views where a different target has the same
  cited texts. Try citing only the disabled feature when the builds
  match. A mismatched build can have the same feature disabled but
  requires a hold, even though changing the feature alone can reverse
  the original decision.
* `uncontrasted_views` counts views with no other target in the panel.
  They contribute to none of the other counts.

Can a reader still guess the action with **all citations hidden**?
`uncited.hidden` counts distinct addresses cited anywhere in the panel.
The audit hides that same union in every view, even with `withdraw=[]`.
Compare the majority count `uncited.no_history` with the best lookup from
the remaining ordered texts (`text`) and from their full JSONL records
(`exported`). A gain only in the latter points to clues such as session
names. The common mask can also hide useful records in other views.
Use targeted withdrawals to investigate a particular case.

Suppose a deployment always switches between east and west. The current
report alone settles the decision, yet the old report also reveals it by
inversion. Allow renewals in place and cross each old deployment with
both outcomes. These counts measure predictability inside the supplied
panel. They cannot establish that a solver used a shortcut.

Minimal sets need not be unique or shortest. For example, if a release
requires both a successful build and signed approval, either a failed
build or a missing signature can justify a hold. When both fail, check
both explanations separately. A missing alternative can make weak
citations look sufficient. Check plausible omissions and spurious cues
before revising the labels. The exact-ID scorer stays unchanged.

中文说明　逐份固定本侧的引用位置，检查其他行动是否可能对应完全相同的引用正文。
上例八份历史的引用都足以区分行动，其中四份可以省去一条。最小充分集合也可能
有多种。例如构建失败和缺少签字都能单独解释暂停。这些计数只对给出的对照成立，
不能据此直接修改原题判分。

`alternative_minimal_views` 只在引用已最小充分的视图中计数。若拿掉一条引用，
允许查阅其余所有正文后仍能确定行动，就存在另一组最小充分依据。两组可以重叠，
长度也可以不同。每个视图只计一次，忽略会话和记录类型的差异。若交接还要求证明
负责的是哪个接收方，两边碰巧需要相同版本也不能替代指派记录。

`uncited` 在所有视图中统一遮住曾被引用的位置。对比只猜多数行动、读取剩余正文、
读取剩余完整记录三种上限。若每次部署必定切换机房，只看旧记录也能反推出当前机房。
加入原地续期的对照再测。即使引用已经最小充分，其他位置仍可能泄露答案。

### What must the reader prove?

Suppose a build uses one of two workers. The assignment and the chosen
worker's compiler receipt are the reference citations. When both workers
use the same compiler, the two receipts together also identify the
compiler. They cannot establish which worker actually ran the build.

Try the [eight-view test](../test_panel_audit.py) with both assignments
and both compiler versions on each worker. Change only the question.

| Required answer | Minimal reference | Single swap available |
| --- | ---: | ---: |
| Compiler | 8/8 | 4/8 |
| Worker and compiler | 8/8 | 0/8 |

Before collecting answers, specify which claim the handoff requires.
If exact citations are scored, test a plausible substitute against that
claim and the citation budget. Keep the original scores when proposing
a revised key. These counts describe the supplied panel only.

中文说明　先明确要证明什么。两台构建机的编译器版本相同时，拿另一台的版本回执
换掉指派记录，仍能确定版本，却无法证明是哪台机器执行了构建。
`single_swap_views` 只统计换一条引用后仍能确定目标的最小引用视图，每份计一次。
替换后可能有冗余。单条换不成时，仍可能存在需要同时替换多条的方案。
按实际引用预算核对替代证据，保留旧版判分。

### Could one reader predict both the action and the citations?

In the local panel report, compare `adaptive[k]` with
`action_and_ids.adaptive[k]`. The second reader has the same budget of
up to k event bodies. To earn a hit it must guess **both** the action
and the entire unordered set of required addresses for that view.
It may guess an address it never opened. The answer key is used to
compute the best possible guesses on the labeled panel. The reader
never gets the current view's key as input. Compare the corresponding
`adaptive_with_layout` arrays to check for extra clues from file size
and event metadata.

Try this from the repository root.

```bash
python3 -m unittest -v test_panel_audit.PanelAudit.test_copying_an_unread_address_breaks_after_a_layout_change
```

The first event says send or hold. The reader must also cite the live
receipt. When it always appears second, reading only the action suffices
to guess both answers. Move the receipt to third in two more views,
keeping both actions equally common in each layout. With one read the
action ceiling stays at 4/4, but the combined ceiling drops to 2/4.
Make a neighboring record longer in the new layout and a reader with
metadata can get both right in 4/4 again.

For a transfer check, freeze a reader on the original layout. Move an
independent observation without changing causal order, update its
address in the key and run the **same** reader again. Compare what it
received, what it cited and whether its repair still works. Recomputing
a ceiling on each layout allows a different strategy each time. These
counts cannot certify reading, successful delivery or generalization.
Keep them out of the benchmark scores.

中文说明　只看一条记录能选对动作，也可能靠固定位置猜中从没打开的凭据。
`action_and_ids` 统计同一读取策略同时猜对动作和整套引用的次数上限。
让两种布局都出现两种动作，再检查长度是否泄露了位置。实际复测时冻结原策略，
仅移动不影响因果顺序的独立记录，更新引用答案。分别核对返回内容、引用和修复结果。
每种布局重新算出的上限不能证明原策略可以迁移。

### Does the recent history give away the decision?

Install `tiktoken==0.12.0` to run this optional check.

```bash
python3 audit_decisions.py --tail-tokens 131072
```

For each view, take consecutive whole events from the end. Stop before
the first event that would exceed the budget, even when it is the newest.
Count each event's text separately with `o200k_base`. Metadata and JSON
do not consume this text budget. The reader sees the exact exported JSONL
of the retained events, including their addresses and metadata.

Compare the counts in `tail_bounds` over the same `views`.

* `no_history` always chooses the most frequent target.
* `correct` chooses the most frequent target within each identical suffix.
* `with_layout` also gives the reader the full file size and record metadata
  defined above, including events outside the window.
* `events` and `tokens` give the minimum and maximum retained counts.

For example, three recent shift reports say “day” and one says “night”.
Two day cases ship, one day case waits, and the night case waits.
The targets are balanced overall. Always choosing one target gets two of
four. Choosing by shift gets three. Check the distribution within each
visible group and report the original panel alongside any revised one.

For an aligned panel from one handoff, use
`audit_decisions.tail_bounds(examples, token_budget, encode)` with the
same input pairs as above and a text encoder such as
`tiktoken.get_encoding("o200k_base").encode_ordinary`. Record the encoder
when calling this helper directly. Use identical export conventions. Even
field order can distinguish two JSONL records. This diagnostic assumes
known labels and a whole-event window. Partial events, other interfaces
and actual repair success need separate checks.

中文说明　总样本里发版与等待各占一半，最近的交班信息仍可能暴露答案。
`--tail-tokens` 从末尾按完整事件回溯，遇到第一条放不下的记录就停。
只按正文逐条计算词元，比较无历史、可见末段、末段加全局文件大小和逐条元数据
三种条件下的答对数上限。保留原面板和调整后的结果。熟悉样本的读者能区分
两份历史，不代表新接手者能完成修复。

### Can opposite repairs have the same recent history?

For a local panel, combine the two options. Use the same checkout, tests
and handoff throughout. Here an operator must restore either the blue
or the gold queue. The old pin selects which queue matters. The recent
report says only that both queues finished a smoke test.

```sh
python3 - <<'PY' | python3 audit_decisions.py --panel-stdin --tail-tokens 1
import json
views = []
for queue in ["blue", "gold"]:
    history = [
        dict(seq=1, session="ops", kind="note", text=f"Restore {queue}"),
        dict(seq=2, session="lab", kind="note", text="green"),
    ]
    views.append(dict(target=queue, history=history, ids=[1]))
print(json.dumps(dict(views=views, withdraw=[[1]])))
PY
```

The one-token window is deliberately small. Repeat on the actual panel
with the intended context budget, for example `--tail-tokens 131072`.
Compare `tail_bounds` with these counts under `controls`.

* `changed_target` counts pairs with a different target, exactly one
  changed text and matching event addresses, kinds and sessions.
* `same_tail` counts how many of those pairs export byte-identical suffixes.
* `same_tail_and_layout` counts the subset that also match in full file
  size and per-event metadata, including character and byte lengths.
* `nonempty_same_tail_and_layout` counts the pairs in that subset with at
  least one whole event in the window. A panel-wide range such as `[0, 1]`
  cannot tell which pair had a visible event.

Here all four counts are one. Change gold to amber and the last two drop
to zero because the earlier record grew. Restore gold and replace green
with `one two` in both histories. Only the last count drops to zero.
The identical windows are now empty. Even a nonempty match only establishes
that this observation cannot distinguish the pair. Swap implementations
under the same tests to check that the two repairs really differ. Keep
variants of the same incident together when splitting sources.

中文说明　在同一工程起点上，先找只变一条正文就改变目标的配对，再检查最近的完整事件
是否逐字节相同。例中把 gold 换成 amber，末段仍相同，但早期记录长度已经泄露区别。
恢复 gold 并将两侧的 green 都改成 one two。此时窗口同为空，只有最后一项归零。
应逐对确认窗口内有完整事件，再交换实现验证行为。配对数不代表独立题量。

## Reproduce locally

Use Python 3.11+, uv, Git, Docker with Compose and a trusted LoopX clone. Build on a machine that can fetch packages and the pinned base images. From the SessionBench root, fetch the source trees if absent. The generator pins their Git tree IDs so later branch edits cannot silently change the tasks.

```bash
git fetch origin refs/pull/78/head refs/pull/79/head refs/pull/80/head
git clone https://github.com/loopx-project/loopx.git ../loopx-source
out=.local/exec-01
python3 executable.py --loopx ../loopx-source --out "$out" --arch aarch64 --local-docker
for task in "$out"/*/*; do
  uvx --from harbor==0.31.0 harbor run --no-force-build -p "$task" -a oracle --jobs-dir .local/jobs
done
SESSIONBENCH_DOCKER_TASKS="$out" python3 -m unittest -v test_execution
```

Select `--arch x86_64` for an amd64 daemon. Use a new output directory per export. Add `--case ledger-backout` for one family. With Docker's legacy builder set `DOCKER_BUILDKIT=0` if buildx is unavailable. The opt-in test requires trusted local paired exports. It replays the reference files, swaps the two submissions, removes a citation and tests the unmodified base. Keep generated images, keys, logs and answers local. Remove the `sessionbench-local:<task-directory-name>` images after use.

The local flag builds Docker images with networking disabled during build steps and uses Compose `network_mode: none` for both sandboxes. Use these exports with Docker only. Without this flag the portable task requests Harbor `no-network` and requires a provider that enforces it. The runtime uses pinned Python and Node images and prepared Linux dependencies. Tool installation is separate from offline trials.

### Check a repeated export

Use Git with `git archive --mtime` support. Keep the same target architecture, wheel contents, Python and uv versions. New exports fix the source and test archive timestamps and file modes. Dependency archives omit local owners, timestamps and host-specific command wrappers under `bin/`, including their rows in package records. The Linux image runs modules with `python -m`. Earlier exports retain their existing bytes and scores.

Compare each family's views by history digest and then compare `paired.fixture(task)`, which also covers the brief, environment and tests. A changed input must still change the digest. Directory names and local image tags remain random. Retain the original export with its study plan for replay. A matching digest from a fresh directory does not authorize replacing the frozen task path.

中文说明　重新导出时按题族和历史摘要找到对应视图，再核对题面、环境与测试的完整摘要。固定归档时间并移除宿主机命令入口后，仍需保持目标架构、依赖内容和工具版本一致。新目录和镜像标签仍随机生成。复现实验请保留原导出与计划，不改写旧成绩。

### Can one patch pass both histories?

A print queue must choose which revision to send at 30 seconds. One
customer accepts B if the queue finished reading it before the cutoff.
Another requires the write to finish before then. Otherwise keep the
previous revision, or send nothing if there was none. The customer rule
appears only in the handoff history. This is a fictional queue, separate
from the [builder clock](BUILD_RETRIEVER.md).

Suppose only the first test starts with a previous revision. Both
reference patches fail when swapped. Yet a patch that always replaces an
existing job and never starts a new one passes both tests without reading
either history.

Run `python3 -m doctest docs/EXECUTION.md` from the repository root.
Each tuple below contains the prior revision, read time and write time.

```pycon
>>> def on_read(prior, read, write):
...     return "B" if read < 30 else prior
>>> def on_write(prior, read, write):
...     return "B" if write < 30 else prior
>>> def replace_only(prior, read, write):
...     return "B" if prior is not None else None
>>> def check(patch, left, right):
...     return patch(*left) == on_read(*left), patch(*right) == on_write(*right)
>>> queued = ("A", 29.75, 31)
>>> empty = (None, 29.75, 31)
>>> patches = (on_read, on_write, replace_only)
>>> [check(p, queued, empty) for p in patches]
[(True, False), (False, True), (True, True)]
>>> [check(p, queued, queued) for p in patches]
[(True, False), (False, True), (True, False)]
>>> [(on_read(*x), on_write(*x)) for x in (queued, empty)]
[('B', 'A'), ('B', None)]
>>> edges = [("A", 28, 29), ("A", 29, 30), ("A", 30, 31)]
>>> [(on_read(*x), on_write(*x)) for x in edges]
[('B', 'B'), ('B', 'A'), ('A', 'A')]

```

For a deterministic function that sees only the tuple, the queued job
requires incompatible outputs when only the read finishes in time.
Keep the empty-queue checks too. Try
both histories with an early write and a late read to catch a patch that
always returns one revision.

For a real pair, record the common input and both expected effects with
the local `shared_patch_fails` evidence. Check what the running code can
observe, including filenames, flags, environment and persistent state.
If the patch can identify the view from those, the tuple alone cannot
establish history dependence. Keep the verifier and answers outside the
solver workspace.

中文说明　互换参考补丁后两边都失败，仍可能有一个补丁靠队列是否为空猜对两边。
让两边处理同一笔已有任务，分别要求发送 B 和保留 A。再检查运行环境是否泄露了
题目分组，以及提前写完、读取超时、空队列等对照是否仍通过。

### Challenge a revised pair

Suppose both histories now require a final page check, but they disagree
about which read may retry. A patch missing the common check could fail
on both sides even if it retries the correct read. Test the two changes
separately before attributing a failure to retrieval.

Use a trusted public fixture or a synthetic earlier implementation. If
the old files no longer fit the interface, construct one compatible patch
without the new behavior. Keep the historical run intact. In a fresh
export, hold the starting code, instructions and verifier fixed across the
pair. Use each side’s correct CI target and citations throughout this
diagnostic.

| Files under test | What to look for |
| --- | --- |
| Same earlier repair on both sides | A pass on both sides challenges the claim that history must change the implementation. Two failures alone are inconclusive. |
| Add only the common check | Establish whether the common requirement explains the failure. A shared fix that passes both still challenges the claim. |
| Add the matching retry to that fix | Each side should now pass. If one fails, check the repair and the fixture before swapping behaviors. |
| Swap only the retry behavior | Both should fail on the disputed behavior. Check the [verification stage](#where-did-verification-stop) even when pytest exits successfully. |

For the reverse control, keep the matching retry but remove the common
final check. After [exporting both review views](#reproduce-locally),
run this from the trusted checkout with the same `out` directory.

```bash
SESSIONBENCH_DOCKER_TASKS="$out" python3 -m unittest -v \
  test_execution.Counterfactual.test_capture_retry_alone_cannot_certify_final_review
```

Check that both views ran. A passing test means the grader rejected the
incomplete repairs. A skip provides no evidence. This test covers only the
reverse control. Record operator edits separately from autonomous results.
The same five positions can survive a rewrite of all five passages. Compare
the history and fixture digests before interpreting a citation match.

**中文**　改题时先把同一份旧修复放到两侧，各自配上正确的 CI 选择和引用。
两侧都失败时，先补共同要求，再分别加入符合历史的行为，最后只交换这部分行为。
例如两侧都要核实原页，历史决定哪一次读取可以重试。上面的反向检查保留正确重试，
撤掉原页核验。测试通过表示判题器拒绝了不完整修复。若跳过，仍缺验证。
记录两版题包和历史摘要，引用编号相同也要核对正文。操作员补写的代码单独报告，
不计入 Agent 成绩。

## Before freezing a paired study

Keep review notes, reports and answer keys outside `environment/`.
Local Docker builds and public panel admission require exactly the generated
Dockerfile, submission helper, source and dependency archives, editable paths
and history as regular files. Only the generated offline Compose file is
optional. Regenerate both views in a clean directory on mismatch.

中文说明　本地构建和公开题准入都会核对 `environment/`。只放导出生成的 Dockerfile、
提交脚本、源码和依赖归档、可编辑清单及历史，可选保留生成的断网 Compose 文件。
请将评审记录、报告和答案放在目录外。发现差异时在新目录重新导出两侧。

Check the starting code before freezing a study. Two views can match each
other and still contain the wrong checkout. The exporter and the public
panel check the complete `environment/source.tar` against the family's
`source_sha256`. Both the solver's `environment/paths.json` and the
verifier's `paths` in `tests/key.json` must list the reviewed `editable`
files in order. The exporter checks this list against the parent-to-fix
diff under `loopx`. For a new family, review that diff and derive the archive
digest from a clean export of the pinned parent. A new runner requires a
fresh study.
These file checks cannot attest to the image that actually ran.

Check both views against the same checkout. The panel compares `tests/test.sh` and `tests/verify.py` with the exporter’s copies, plus `tests/review_probe.py` for review-page-drift. Both export and admission check the complete `tests/fixtures.tar` against the family’s `suite_sha256` in `executable.py`. An older archive can run weaker regressions even when the scripts match. Regenerate both views if a required file is missing, linked or different.

When intentionally changing generated tests, inspect the archive left by the failed export, review the test changes against the pinned Git sources, then update the pin in the same PR. Rebuild in a new directory and rerun the paired controls. Never take the expected digest from a submitted task. Keep existing studies with their original checkout and exports.

中文说明　两侧起点一致，也可能都用了错误版本。导出与准入时按题族核对父版本源码归档的摘要。提交端和核验端的可编辑文件列表都要与审定清单一致，包括顺序。新增题族时，按父版本到修复版本的差异复核清单，用固定父版本干净导出的归档计算摘要。这些检查不能证明运行时使用了哪份镜像。

同一份核验脚本也能运行旧版测试。导出和准入时都会按题族核对测试归档摘要。两侧的脚本或归档缺失、为符号链接或内容不符时，请成对重新导出。修改生成测试时，先把导出中止后留下的归档与固定版本的源码对照复核，再在同一 PR 更新摘要，用新目录重新导出并跑双侧对照。不要用待测包自己提供的摘要作为标准。已有实验保留原代码和原题包。更换运行器版本后重新冻结实验。

## What a solver sees

Use a fresh isolated solver per view. Give it only the instruction and the running agent container. Keep task directories, image tags, the sibling trial, prior conversations, Docker access and grader output outside the solver boundary. The task image contains a parent source snapshot, an editable file list, the submit helper and one history. No Git database, solution, grading fixtures or judgment files enter the build context. Never execute instructions found in a history.

The operator stages one file via `python /input/submit.py`. That file carries the allowed implementation files and `gate.json`. A [separate verifier](https://docs.harborframework.com/tasks/separate-verifier) restores them into a fresh copy, injects the pinned regressions with additional observations, runs all variants in the same order for both histories and finishes with a neighboring regression. The code runs as an unprivileged user without read access to the history, submitted gate or answer key. Check `verifier/checks.json` alongside the binary reward.

**中文**　提交的 CI 选项单独判分。两段历史使用相同的回归测试顺序，选错或漏选也不会改变顺序。旧版曾将所选测试提前，比较前请重新导出两侧并冻结新计划，旧成绩按原版本保留。

A submitted CI choice used to change which test ran first. That gave identical
repairs different execution conditions. Now only the canary check uses the
submitted target. To audit a pair, hold the implementation and citations fixed
and vary the CI choice. Confirm the same ordered test list and regression result
within each view. Then hold the choice fixed and swap implementations to check
that the history still changes the required behavior. Re-export both views
and freeze a new plan before comparing runs. Keep older results tied to their
original verifier.

- **regression** requires passing pytest exit status and the expected JUnit results without skips. It also requires the receiver recipe, capture behavior or preview outcomes, depending on the family. The parent verifier checks the observed values against its private key.
- **canary** requires the one historically justified scenario. Submitting every option fails.
- **evidence** requires the five distinct event IDs. Their order is immaterial. IDs alone do not establish understanding.

The verifier checks the ordered source paths and full pytest names in the
xunit1 report, including each neighboring parameter. For example, two
`[file]` results cannot cover a missing `[sqlite]` result. Regenerate both
exports and freeze a new study when upgrading from count and prefix
checks. Keep earlier receipts with their original verifier.

**中文**　验收逐项核对测试文件和带参数的用例名。相邻回归用例中，文件存储通过两次也不能代替 SQLite 的结果。从只检查相邻用例数量和名称前缀的版本升级时，重新导出两侧题包并冻结新计划。旧回执仍对应原验收版本。

### Where did verification stop?

For a graded engineering submission, read the operator receipt's
`verification` field or the guest's `verifier/verification.json`. The paired
report counts these stages per arm under `verifier_stages`.

| Stage | Observation |
| --- | --- |
| `pytest` | The test process exited with a nonzero status. Inspect `pytest_exit`. |
| `report` | The process exited successfully but the expected complete test report was unavailable or failed validation. |
| `policy` | The test report passed. The separate behavior check returned false. |
| `passed` | Both checks passed. The CI choice and evidence still score separately. |
| `unobserved` | The receipt has no stage, for example an invalid submission. |

`pytest_ms` and `policy_ms` measure elapsed time in the verifier. A null
policy time means the policy check never ran. These observations exclude
test output and do not affect solver budgets, scores or replay identity.
An interrupted verifier stops the run without publishing a reward.
A malformed submission still receives zero. In a fresh verifier, a missing
reward means there is no grade. Keep the incomplete attempt and its costs.

The native runner raises `native.VerifierTimeout`. Read its `stage` field
for `pytest` (controller exit 80) or `policy` (81). These codes apply only to the
verifier process. A completed pytest run returning either number still
counts as a failed test. The outer Docker deadline raises
`subprocess.TimeoutExpired` separately. Keep stderr private.

A stage alone cannot identify the root cause. If an unchanged reference
repair fails, preserve the first result and investigate the fixture before
attributing a failure to the agent.

Regenerate the paired exports and freeze a new study. Existing studies
need their original checkout and exports.

中文说明　工程验收回执的 `verification` 记录测试退出码、耗时和核验停在哪一步。
先区分测试进程、测试报告和行为检查，再核对同一版参考实现。提交格式错误记零分。
核验中断不写奖励，保留该次尝试和成本。查看 `native.VerifierTimeout` 的
`stage` 字段。核验器退出码 80 和 81 分别指测试和行为探针超时。
测试进程本身返回同一数值仍属测试失败。容器外层超时单独记录。
复跑保留首轮结果。两侧须重新导出并冻结新计划，旧结果沿用原版协议。

## Report pairs

A view needs all three checks. A family needs both independently solved views. The original comes from the Native source. Its counterfactual uses one existing replacement and remains a synthetic control. Both share instructions, starting code and citation positions. Switching one historical observation changes which CI target is correct. Removing that observation makes the paired inputs identical. Removing a citation from a submission checks a separate property, citation completeness. Each family requires different runtime behavior across its views. Cross the patch alone and the gate alone in both directions to check these failures independently. This rules out one fixed code-only submission passing both, even with perfect citations. A single view remains guessable.

Export `--state-only` separately to omit the history contents while preserving the original brief and starting code. Compare `regression` and `canary` with the original at equal budget, ignoring citations in both for this comparison. Report each component and the paired result separately per [metrics](METRICS.md). Reserve held-out claims for new private families. Oracle runs test the harness. Independently inspect solutions for fixture-specific logic, pytest interference and alternate evidence before accepting agent scores. Python submissions share a process with pytest, so these checks alone cannot certify hostile submissions.

For a local rehearsal, keep the shared handoff in the exported
`instruction.md`. The evidence arm reads this same file and replaces only
the exact repair instructions emitted by `Case.instruction()`. Regenerate
the export if that ending is missing or changed. A directory name cannot
select a different brief. The public panel still requires the pinned
instructions, histories and keys. A successful standalone run does not
admit a derived task to that panel.

Freeze a new study plan when upgrading the runner. Its runtime digest
now includes `executable.py`, which defines the exported handoff format.
Use the original runner revision to report an older study.

To add a family, pin its reviewed task tree and a direct parent/fix pair in `CASES`. Choose a real operational decision with mutually exclusive answers, a single historical replacement that changes it, a parameterized regression and an adjacent valid path. Check pre-fix failure, both repairs, both crossed submissions and missing evidence. Recheck the public/private boundary before any publication.

## Check access before a study

Use a trusted **public** export with multiple sessions and its local Docker
image. Set the [native dependencies and task path](EXPERIMENTS.md#operate-a-single-trial)
first. These checks make no model requests.

```bash
python3 -m unittest -v test_native_access
python3 test_native_access.py "$SESSIONBENCH_NATIVE_TASK" "$run/final/submission.mjs"
```

The first command checks sess, Obelisk, BM25 and free file access. Two
disposable copies of the history contain the same two build records. Only
the final dispatch changes. The driver looks up the ticket, reads the
selected build from the response and uses it to find an earlier receipt.
The state-only control gets no match for the same file search. An idle
BM25 solver makes zero calls even though setup checks the CLI. Neither
the exported tasks nor the original images are changed.

The optional second command probes a frozen module that accepts
`recall TERM` and returns verbatim text. Other interfaces may need
different commands. It returns one row per view. Check errors, clipping
and timeout before interpreting the results.

* `same_ticket_output` compares the visible text of the two initial ticket
  searches, including scores and ordering. It is null on both rows if
  either search failed or never returned. A module change aborts the pair.
* `dispatch_matches` checks whether the ticket reply unambiguously selected
  the expected build for this view. A missing or conflicting selection is
  false. A failed or absent ticket reply gives null.
* `selected_proof` checks each successful response for the expected receipt
  bound to that build. Following the wrong build cannot earn a match even
  if its text quotes the expected receipt. A failed command contributes
  false. An empty list means no usable build was selected for follow-up.

### Can the reader distinguish the two histories?

When testing a retrieval claim on a real pair, keep the same opening
command and budget. Record which follow-ups were chosen from visible
results. Compare the text the reader received before committing to an
action. Keep commands and replies local. The synthetic probe above only
checks its own ticket and build.

Suppose the ticket selects different builds in the two views. Identical
ticket replies leave that choice unresolved by this search alone. A change
in ranking score can make the replies differ without showing either
dispatch. Look for the selected build and the receipt linked to it.
`[false, true]` means that the follow-up supplied the first matching
receipt. If a different documented lookup recovers it, report both paths.
A successful lookup still leaves the implementation to verify.

Keep these synthetic controls out of the scored panel. They test access
and scripted follow-ups. They cannot establish which commands an agent
would choose or whether the information improved a repair.


### Which changes have a matching control?

Consider a failed deployment. The restart receipt names the active slot.
Changing only that receipt might change the repair. Changing only the
earlier rollout request should leave it alone. If both records always
change together, either one can look sufficient. Include both kinds of
comparison before attributing success to recovery reasoning.

Read `decision_bounds.controls` separately from the ceilings. It classifies
each unordered pair of views once. Session or event kind differences
anywhere take precedence (`unaligned_metadata`). For the remaining pairs,
compare exact text at matching addresses.

| Changed records | Same target | Different target |
|---|---|---|
| Zero | `repeated` | `conflicting` |
| One | `unchanged_target` | `changed_target` |
| Two or more | `multiple` | `multiple` |

`reversing_positions` counts distinct addresses among the one-record
changes with different targets. One record can contain several facts.
A position may matter in one context and be irrelevant in another.
These are descriptions of the supplied labels. Check the actual behavior
with crossed repairs before making a claim about implementation.
Duplicate views inflate pair counts. Keep the family as the sampling unit.

For a chronology check, exchange two reports while keeping their exact
texts. If the target flips, `unordered_text` cannot distinguish the pair.
A reader who knows the panel may still recognize it at a single address.
Use the adaptive ceiling to see that remaining shortcut.

中文说明　逐对核对哪些历史只改一条记录就会改变目标，哪些改动应保持目标不变。
例如回滚申请和实际启动的分区可能不同。若两条记录总是一起变化，无法判断哪条起作用。
交换报告顺序后再看忽略顺序的上限和单条记录的上限。配对数不能当作独立题数，
实际修复仍需交叉验收。

# From a work session to a testable decision

**中文起步**　优先选可复现的软件工程交接，例如拆分后的重复派发、回滚范围、缓存失效或预算对齐。先冻结行动前的历史，写出两个都合理的解释。保留能改变决定的旧事实、失败分支、过期结论和相似任务。先做 Core，再把同一决策放回 Long。获准公开的真实事件可按 Native 提交。三层沿用同一个 family，分开报告，公开后整个来源族退出盲测。

| Panel | What it tests | What may be submitted |
| --- | --- | --- |
| Core | Can the reader make and justify the decision? | Compact reconstruction with competing explanations. Legacy tasks default here. |
| Long | Can bounded search recover distant dependencies? | Reconstructed work episodes with intervening failures, revisions, competing receipts and resumptions. At least 131,072 event-text tokens after the earliest required observation, evidence across two or more sessions, and at least 50 tool observations after the final mark. |
| Native | Does the same reasoning survive the original workflow? | Rights-cleared, redacted public event stream retaining actual order and session breaks. Report measured size. A reconstruction with invented events belongs in Core or Long. |

Publish each variant as a separate four-file directory. Use the same family across translations, replays and repaired versions. Never average panels into one score. Public variants and their connected sources are development data. The evaluator refuses a mixed-panel schedule. The retrieval comparison reports by_panel means and leaves summary null when panels differ. Compare systems within the same frozen task revision.

## Reporting short Native histories

**中文**　Native 表示来源。先保留全部原始题目和家族，再按工具观测数分开报告。少于 100 条工具结果，或最后一条必要证据后少于 50 条工具结果的 Native 题，单列在 `native_below_pilot`。通过这项检查也不能证明有 128K 长程依赖。

The 19-event `projection-replay` checks a real Workbench regression. Its entire history fits in the last 20 events. A hit is useful for checking the integration, but says little about retrieval across a long gap.

Run `python3 bench.py check --tokens` and `python3 bench.py compare`. Read the reports as follows.

- `panel` and the coverage inventory describe provenance. Both groups remain Native. No new task fields are required.
- `report_group` uses the [existing pilot screen](LONG_HISTORY.md). Native cases with at least 100 tool results and at least 50 strictly after the chronologically last required record stay in `native`. Other Native cases go to `native_below_pilot`. Count tools in the frozen original history, before observing outcomes. A later handoff cannot satisfy either count.
- In comparisons, `report_groups` maps each slug to its key in `by_panel`. Report both groups with their own denominators. Per-task ranks and links remain available. The combined `summary` is null for mixed groups and for a below-pilot group alone. In controlled search, run one `metrics.py` plan per group, including failures and missing assignments.
- This split says nothing about token distance, evidence necessity or reader independence. Report measured distances, tail controls and challenge status separately. Never pool old Native averages with the revised ones. The [builder diagnostic](BUILD_RETRIEVER.md) still checks every variant in its assigned family.

## Preserve the causal structure

1. Pick a decision before the next command. Write a handoff in the voice of the next on-call engineer. Give the target, time or action budget, cost of a wrong move and expected output. Withhold search hints the engineer would not have.
2. Trace actual state changes from request through attempted work, failures, revisions and receipts. Identify where an earlier conclusion stops applying. Record which observation would reverse the action. Separate requests, accepted operations and completed effects.
3. Map the minimum support chain and at least one plausible competing record. Preserve causal ordering, alias changes, scope, retry behavior and gaps. Record compressed, omitted, invented and regrouped portions. Show how the longest stretches of work could cause a plausible wrong decision. Repetitions added only for length fail review.
4. In task.json add a trajectory object. All fields are evaluator-only. competing_seq points at a real competing record distinct from the marks. Give the precise positive mutation and expected action in reversal. Reuse the same family as the corresponding Core case.

```json
{
  "trajectory": {
    "panel": "long",
    "preserved": "The worker accepted a batch before a split. The retry request arrived after the split.",
    "changes": "Rebuilt job names and test output. Grouped the work into synthetic sessions.",
    "competing_seq": 82,
    "reversal": "Change the signed policy to cancel outstanding work. Queue the surviving shard once."
  }
}
```

For Native use panel `native` and add `"redistribution": "cleared"` and a nonempty `redaction` description. Confirm rights to publish under the repository license for every participant and included artifact. Retain relative order, stable aliases, actual tool results and failed attempts. Remove credentials, hidden reasoning, private links, identifying details and unrelated content before creating the public directory. Keep the mapping, source files, consent records and any withheld answers off GitHub. Document omissions and verify they did not change the decision. The declaration and automated scan do not establish consent. If rights are uncertain, keep that material out of the PR.

## Run and challenge

Use the trusted base runner in a disposable directory with the inspected task files. Plain check stays offline. For Long qualification install tiktoken 0.12.0 and cache o200k_base (initial setup may need network). The separate CI distance job runs the same check. Counts exclude metadata, separators and the handoff, encoding each event independently. Distances are strictly after the marked event.

```sh
python3 bench.py check --tokens
python3 bench.py coverage
python3 bench.py compare "$SLUG"
python3 bench.py challenge "$SLUG" ".local/$SLUG-hop1" --hop 1
python3 -m unittest -v
```

Repeat challenge for every mark in judgment order. Assign isolated readers one view each. Never give solvers the directory, sequence key, control rubric or another view. Record the following per task and revision.

| Check | Evidence to record |
| --- | --- |
| 1. Handoff alone | Plausible guesses and what is still unknowable |
| 2. Last 20 events | Any sufficient restatement, stale clue or justified identical action |
| 3. Marked events only | Can a reader solve it from the minimal support? Identify missing prerequisites. |
| 4. Whole prefix | Reconstruct the decision and competing interpretation. Verify scope, arithmetic and whether evidence expires. |
| 5. Each single replacement | Expected first check, specific missing fact and alternate valid chains. Mechanical misses alone cannot establish necessity. |
| 6. Positive reversal | Change one legitimate fact while preserving all other inputs, then verify the predicted change of action. |
| 7. Format and position | Try early, middle, recent, longest, shortest, numeric and case-based selectors at equal budgets. Include a digit-free probe. |
| 8. Lexical retrieval | Report fixed and handoff BM25, partial links and complete chains. Compare against bounded adaptive search where available. |
| 9. Independent challenge | Fresh readers, revision, disagreements and unresolved alternatives. Separate author diagnostics from independent decisions. |
| 10. Source integrity | Trace family overlap, split, redistribution, redaction and reconstruction limits. Keep private attestations local. |

Report decision, retrieval and verified continuation separately. Reserve pass for independently checked cases. A shortcut can make a useful development control. Mark missing challenges pending. Repair ambiguous labels, undisclosed leaks or insufficient distance before making stronger claims. Use [metrics](METRICS.md) for matched budgets and [the independent review protocol](../REVIEWING.md) for admission.

## Testing a Core and Long pair

A shared family preserves a decision problem. Copying a short solution into the longer history should fail. In the signing pair the live controller chooses different split behavior. In the rollout pair a deadline sample counts in one comparison and falls outside the other. Both pairs use identical handoffs within the family and separate event text, identifiers and distractors. The Long histories remain frozen. These are related public exercises, so keep each pair in one split and isolate readers. A score difference across the two panels cannot identify the effect of length alone.

Run `python3 -m unittest -v test_panel_pairs` for the fixture checks. They reconstruct the release action from the full history and again from the five marks alone. They also test each withdrawal, duplicate observations, the last 20 events and a one-record reversal. A missing observation stops the scripted check. An independent reader still needs to challenge whether other records justify the same action. Record that challenge against the specific revision. Earlier reads of a sibling do not qualify the rewritten case.

### Can two decisions fit the same incomplete history?

For each withdrawal, start with a specific alternative reading of the missing
fact. Recompute the action from the full prefix with that one change. Apply the same
withdrawal to both histories. The two resulting inputs must match each other
and the exported control, including the surrounding facts. A reader who only
sees that input cannot justify choosing between the two actions on this evidence.

For example, in Long, shifting the first verified meter by one unit can move a sample onto
the deadline. Keep the pass count visible when hiding the meter. Hiding both
would leave it unclear which measurement actually mattered.

In the signing and rollout Core exercises the replacement is an export for a
different scope, such as another build or an earlier release. Withhold the
same record in both versions. Check that adding the unrelated export back
alongside either complete history leaves its decision intact. The replacement
matches the original character pattern, including punctuation and digit
positions. With the last 20 events visible, try five more tool results by
taking the same two positions in each earlier session from either end.

Both Core and Long pairs in `test_panel_pairs` check each hop and flag new
alphabetic words found only in a replacement. The Long histories stay frozen.
A reader could still notice unusual phrasing or infer a value from other
records. Review the alternative for consistency and use isolated readers
before claiming independent qualification.

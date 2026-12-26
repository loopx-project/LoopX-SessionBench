# Repair LoopX and choose one CI regression

**中文起步**　同一份待修代码配两段只相差一条记录的长历史。先修复整个回归矩阵，再按历史选择唯一优先运行的测试，提交五条证据。每题两侧都通过才算完成。历史还决定接手方如何复现问题、哪一步可以重试、哪类批量确认异常需要返回恢复指引。三题都要交叉验证。只换 CI 选项、复用同一份补丁会在其中一侧失败。用 `--state-only` 单独测无历史时的修复与选项命中。公开题只用于开发。

This [Terminal-Bench 2.0](https://www.tbench.ai/news/announcement-2-0) style pilot exports [Harbor tasks](https://docs.harborframework.com/tasks/overview) alongside the four-file SessionBench format. It leaves retrieval scores and source tasks unchanged.

| Family | Source | Starting tree | Historical fix | One slot | Tests per view |
|---|---|---|---|---|---:|
| adoption-canary | [#78](https://github.com/loopx-project/LoopX-SessionBench/pull/78) | eaecd3f2c7e3 | fc00ac676cea | A store and launcher that failed alone | 6 |
| review-page-drift | [#79](https://github.com/loopx-project/LoopX-SessionBench/pull/79) | ed0e2cb7ce4f | 103dd9cb9f15 | The new failure on both stores | 8 + 10 capture probes |
| ledger-backout | [#80](https://github.com/loopx-project/LoopX-SessionBench/pull/80) | ad90c82a7b75 | 2433442b9c99 | The failure omitted from the final list | 5 |

## What changes in a replay

The executable exports reconstruct pytest reports and backout steps as path-led text across all three families. Previously, filtering for two JSON key prefixes isolated all five citations among just 15–19 events per history. The export preserves chronology, variant membership, counts, edit scope, failure reasons and restoration results. The four-file retrieval tasks stay pinned. Regenerate exports and keep older results separate. Exact test names and short drill sessions still narrow the search, so use these public cases for development only.

All three releases add **synthetic requirements** to a real historical fix. Each pair uses the same parent, instructions and probes. A submitted CI choice never selects the expected runtime behavior.

For adoption-canary, the receiver must be able to reproduce the isolated failure. On all three backend and launcher combinations, the source session's inspection returns one read-only recipe with the historically implicated store and module. The verifier checks the live goal and Todo IDs, requires placeholders for the receiver's identity and checks the recipe disappears on an adoptable inspection. It also checks the original prepare, adopt and replay sequence.

For ledger-backout, only the failure that disappears from the last development list gets a structured recovery response on preview. One history calls for repairing an invalid processed ledger, the other for deduplicating the request. The verifier changes order and input representation, checks both ledger snapshots, rejects widening the waiver and still requires every invalid execution to fail. Valid retries after interrupted writes remain in the original regression suite.

For review-page-drift, compare the failures across two stores in each development group. If the first group contains prefix and changed-page failures, and the second adds unreadable receipts, the release allows one retry of the receipt read. If the first group already includes unreadable receipts and the second adds page drift, only the page read may retry. A receipt retry must reuse the original page. Retrying both reads violates the release constraint.

The archived failure lists establish which scenario was new. They do not establish that contention caused it, or that the original authors deployed retries. Both views receive the same instructions and initial code. The verifier observes the production capture entry at each read under success, transient contention, sustained contention, other I/O errors and invalid data. It checks call counts, arguments, returned state and recovery information. The expected policy stays with the verifier and is independent of the submitted CI selection.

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

## What a solver sees

Use a fresh isolated solver per view. Give it only the instruction and the running agent container. Keep task directories, image tags, the sibling trial, prior conversations, Docker access and grader output outside the solver boundary. The task image contains a parent source snapshot, an editable file list, the submit helper and one history. No Git database, solution, grading fixtures or judgment files enter the build context. Never execute instructions found in a history.

The operator stages one file via `python /input/submit.py`. That file carries the allowed implementation files and `gate.json`. A [separate verifier](https://docs.harborframework.com/tasks/separate-verifier) restores them into a fresh copy, injects the pinned regressions with additional observations, runs the chosen CI case first and exercises siblings and a neighboring regression. The code runs as an unprivileged user without read access to the history, submitted gate or answer key. Check `verifier/checks.json` alongside the binary reward.

- **regression** requires passing pytest exit status and the expected JUnit results without skips. It also requires the receiver recipe, capture behavior or preview outcomes, depending on the family. The parent verifier checks the observed values against its private key.
- **canary** requires the one historically justified scenario. Submitting every option fails.
- **evidence** requires the five distinct event IDs. Their order is immaterial. IDs alone do not establish understanding.

## Report pairs

A view needs all three checks. A family needs both independently solved views. The original comes from the Native source. Its counterfactual uses one existing replacement and remains a synthetic control. Both share instructions, starting code and citation positions. Switching one historical observation changes which CI target is correct. Removing that observation makes the paired inputs identical. Removing a citation from a submission checks a separate property, citation completeness. Each family requires different runtime behavior across its views. Cross the patch alone and the gate alone in both directions to check these failures independently. This rules out one fixed code-only submission passing both, even with perfect citations. A single view remains guessable.

Export `--state-only` separately to omit the history contents while preserving the original brief and starting code. Compare `regression` and `canary` with the original at equal budget, ignoring citations in both for this comparison. Report each component and the paired result separately per [metrics](METRICS.md). Reserve held-out claims for new private families. Oracle runs test the harness. Independently inspect solutions for fixture-specific logic, pytest interference and alternate evidence before accepting agent scores. Python submissions share a process with pytest, so these checks alone cannot certify hostile submissions.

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

The second command is optional for a frozen module that accepts
`recall TERM` and returns verbatim text. It reports two views separately.
`selected_proof` checks each response for the receipt **bound to the
selected build**. For example, `[false, true]` means only the follow-up
returned that receipt. `[true, false]` means it appeared early and was
missing on the retry. An empty list means the first response gave no
unambiguous build to follow. Check errors, clipping and timeout as well.
Other interfaces may need different commands.

Keep these synthetic controls out of the scored panel. They test access
and scripted follow-ups. They cannot establish which commands an agent
would choose or whether the information improved a repair.

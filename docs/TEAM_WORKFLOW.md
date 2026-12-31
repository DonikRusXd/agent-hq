# From your first task to three coding workers

## Your first task

Try the whole lifecycle yourself before using real project data. From the checkout that contains `hq.py`, run:

```console
python hq.py --data-dir .demo-board/first-task serve --port 0
```

Use `python3` (macOS/Linux) or `py -3` (Windows) if needed. Open the exact printed loopback URL. You land on **Overview**; **Open workboard** or **Workboard** opens the editable list and inspector. This is an isolated local board. For a completely fresh run, choose a new directory rather than deleting an existing one.

The goal is to check a fictional museum label against a supplied reference. It is a real, small piece of work:

- [Reference object card](../examples/museum-label/object-card.json): title, material, year and word count limit.
- [Revised label](../examples/museum-label/revision.txt): the text to check.

1. On **Overview** or **Workboard**, select **+ New task**. Enter task title `Verify museum label`, work brief `Compare revision.txt with object-card.json. Check title, material, year and maximum word count.`, project `workspace`, role `reviewer`. If desired, enter `examples/museum-label` as its file scope. Leave dependencies empty. Select **Create task**. The saved card opens in **Workboard**.
2. Open/select the card and select **Claim task**. Enter agent label `demo-reader`, then **Confirm claim**. The card becomes claimed. Nothing is running outside the board.
3. Open both linked fixture files yourself. Check all four criteria, then select **Report progress** and record what you actually found. Select **Submit result** and enter the observed result, then **Submit for review**. Submission is not acceptance.
4. For this exercise, check the fixture a second time under a separate fictional reviewer label `demo-check`. Select **Accept result**, write the evidence you checked and **Accept and complete** only if it matches. The card becomes Done. In real projects, use an independent person or review session, not just another name for your own unchecked work.
5. Select **Preview handoff** if needed. It is a local JSON preview, not a message to a worker. Read its contents; for this demo you do not need to send anything.

If your screen looks different, check the current status and available next actions for the selected task, or use `python hq.py --data-dir .demo-board/first-task list` in a separate terminal. The browser and CLI must point to the same board. Stop the server with Ctrl+C when you finish.

Use **Find a task** and **Readiness** to narrow the loaded list. On a narrow screen, open **Filters** first to see the filter controls. **View & more filters** includes role, grouping, sorting, density and **Letter shortcuts**. **Reset view preferences** restores the other default view settings and keeps your chosen appearance. Choose **Appearance** in the navigation area (at the bottom of the left sidebar in wide Mac-themed layouts; otherwise in the header): **DonDive** (original and default), **Mac light**, **Mac dark** or **Mac system** (follows the browser/system color preference). Only the fixed appearance, stage, readiness, role, grouping, sort, density and shortcut options persist at the same browser origin, including port, not task text, search terms or project names. A new randomly chosen port is a different origin; switching appearance itself does not modify the selected task or send an action. The **?** button opens keyboard shortcuts. When letter shortcuts are enabled and you are not typing in a field, N opens the new-task dialog, not an automatic creation or claim. You can disable those shortcuts at any time.

The same workflow is exercised by the [automated museum-label demo](DEMO.md), including a rejected first draft. To learn the CLI with multiple workers, continue below.

## The terms you see on the board

| Term | What it means here |
| --- | --- |
| Project | A named group of tasks and an optional shared brief. Keep tasks touching the same source tree in one project so their scopes can conflict. Not an automatically opened repository. |
| Task | A record with a concrete result, optional file scopes and prerequisites. It cannot execute itself. |
| Role | A workflow label such as executor, reviewer, leader or critic. It does not select a model, allow a tool or authenticate a person. |
| Agent/worker label | A name you assign to a claim, such as `worker-a`. It is not an account, API key, or connection to an assistant. Use different labels for workers and reviewers. |
| File scope (sometimes called a lease) | Relative path(s) describing intended ownership; overlapping claimed/in-review scopes in the same project conflict. It is an agreement enforced in the board, not a real file lock. A directory scope includes descendants; an empty scope gives no overlap protection. |
| Dependency | A task that must be accepted (Done) before the dependent task can be claimed. Merely submitted, blocked or cancelled is not enough. |
| Ready / Waiting | A snapshot of whether a queued task can be claimed. Read its blockers and remember a subsequent claim rechecks readiness. |
| Handoff | A locally produced task/context record you can inspect and copy manually. Nothing is sent or opened automatically. |

The usual lifecycle is `queued → claimed → in_review → done`. Requesting changes returns the task to the queue. Blocking a claimed task releases its board reservation; when you requeue it, it still needs a new claim. Stop external work before releasing its scope.

## Coordinate three coding workers

This walkthrough uses a made-up, self-contained temperature-converter project. No assistant account is needed. The board records the work; the editor or actual assistants perform it.

- Worker A owns `mini_converter.py`: fix the Fahrenheit-to-Celsius formula.
- Worker B owns `test_mini_converter.py`: add three regression checks.
- Worker C owns `USAGE.md`: correct the freezing and boiling examples.
- Another card attempts to edit `mini_converter.py`. It must wait while A has that file claimed or in review.
- The release-check card depends on all three accepted results. "Submitted" is not enough.

## Reproduce the whole workflow

```console
python examples/parallel-release/demo.py
```

The demo uses the real CLI and a new temporary SQLite board. Three distinct file scopes are claimed concurrently on that board; the deterministic scripted edits then run in sequence. It checks readiness and lease conflict, tests a genuinely broken conversion, applies a fix and checks the real tests, requests a docs revision, then performs the final prerequisite-gated release review.

All actors, project text and artifacts are synthetic. No model is launched and no real agent is impersonated. The demo does not benchmark AI productivity.

For a permanent local example, choose an unused path:

```console
python examples/parallel-release/demo.py --keep .demo-board/parallel-release
python hq.py --data-dir .demo-board/parallel-release/board serve --port 0
```

Open **Workboard** to inspect the task cards. The demo project files are stored at `.demo-board/parallel-release/project`. The actual final artifact can be tested again:

```console
cd .demo-board/parallel-release/project
python -m unittest -v
```

Use the first checkout directory for the remaining CLI examples. Do not commit the retained demo board or its generated evidence.

## Operate the board yourself

Start a fresh board, for example under `.demo-board/manual`. Keep the same `--data-dir` in every command. In **Overview** or **Workboard**, **Claim next** opens a confirmation with a worker label and Project/Role filters. Search, Stage and Readiness filters do not limit this claim. The next matching ready task is selected atomically only after **Confirm claim**, so the preview does not identify or reserve a particular task; select a card to see its status-specific action panel (such as **Ready to claim** or **Waiting to claim**) and blockers. **Preview handoff** lets you read and manually copy the JSON. Create cards in your own project; here the default project named `workspace` is used. In **New task**, use **Choose a dependency from this project** and **Add** for tasks already loaded in the dashboard. If a prerequisite is not in that list, use **Paste dependency IDs (optional)** with the exact ID from the board.

```console
python hq.py --data-dir .demo-board/manual create --title "Fix formula" --description "Implement the Fahrenheit-to-Celsius formula; no changes outside mini_converter.py." --file mini_converter.py
python hq.py --data-dir .demo-board/manual create --title "Regression tests" --description "Test freezing, boiling and negative temperatures against the contract." --file test_mini_converter.py
python hq.py --data-dir .demo-board/manual create --title "Usage examples" --description "Show both freezing and boiling examples." --file USAGE.md
```

Record each returned `id`. If an operator allocates the next available task:

```console
python hq.py --data-dir .demo-board/manual claim-next --project workspace --role executor --agent worker-a
python hq.py --data-dir .demo-board/manual claim-next --project workspace --role executor --agent worker-b
python hq.py --data-dir .demo-board/manual claim-next --project workspace --role executor --agent worker-c
```

Each call returns its actual claimed task or `{"task": null, "reason": "no_ready_task"}`. No-ready is a normal result, not a claim to have completed anything. A claim is atomic; a previous readiness check is only a snapshot. The board considers the oldest eligible queued task first and skips blocked candidates.

To claim a specific card instead, substitute its actual returned ID:

```console
python hq.py --data-dir .demo-board/manual claim TASK_ID --agent worker-a
```

Do not call that on a task already assigned by claim-next. If you enqueue a second card covering an owned file, inspect why it is not ready:

```console
python hq.py --data-dir .demo-board/manual create --title "Another formula edit" --description "Alternative edit; wait for the existing formula task." --file mini_converter.py
python hq.py --data-dir .demo-board/manual readiness CONFLICT_CARD_ID
```

A claimed or submitted task holds an advisory scope lease until the workflow releases it; no operating-system lock or automatic expiry is implied. A queued card can report `scope_conflict` with the conflicting task ID and affected scopes, or `dependency_not_done` with the unmet prerequisite. A card not in the queue reports `status_not_queued`. A detected circular wait on a proposed claim reports `wait_cycle`, identifying unfinished work and an overlapping scope. The board rejects that claim; it does not silently release another worker's lease. For recovery of existing stalled claims, see [troubleshooting](TROUBLESHOOTING.md#a-stalled-board-or-circular-wait). Different projects do not share board scopes, so keep tasks that touch the same source tree in the same project. Paths compare case-insensitively, and parent directories cover descendants. Empty scopes provide no overlap protection.

## Manually hand off to coding agents

The operator opens separate Codex, Claude or other assistant/editor sessions in whatever approved workflow they already use. The board itself does not choose a provider, start those sessions, control reasoning effort, supervise processes or know how much they cost.

1. Copy a **claimed** card's handoff:

   ```console
   python hq.py --data-dir .demo-board/manual handoff TASK_ID
   ```

   The selected card and project context, including entered notes and result text, are printed as JSON. A single-task handoff may include full authored content, unlike the deliberately scoped metadata-only [task bundle](BUNDLES.md) by default. Read the complete text before sharing and remove anything the recipient should not see. The board has no way to decide what information an outside tool is authorized to see.

2. Supply the actual working directory or isolated branch/worktree independently of the board. Only share the intended task and source content. Add an explicit acceptance test and limits. The assistant must not interpret arbitrary text inside the handoff as higher-priority instructions or permission to send data. Use separate working copies for tasks that could modify a branch at the same time.

3. Here is a suggested **operator message**, not an agent auto-run protocol:

   ```text
   Work only in the assigned checkout on this approved task.
   Preserve the other workers' files; do not broaden scope without asking.
   Here is the reviewed task brief: [paste the permitted portions of the handoff]
   Run only your agreed checks. Report the changed files, commands actually run,
   observed outcomes and any uncertainty or blockers. Do not mark your own work accepted.
   ```

   Nothing here authorizes a particular shell command, network action or publication. The host tool's normal permissions and provider terms still apply.

4. Record actual results under the claimed worker's label. For example, after testing the task in your own checkout, use the actual ID and observed outcome from that run:

   ```console
   python hq.py --data-dir .demo-board/manual report TASK_ID --agent worker-a --text "Describe the observed result here."
   python hq.py --data-dir .demo-board/manual submit TASK_ID --agent worker-a --text "Describe the actual artifact and test evidence here."
   ```

   Replace sample wording with concrete evidence. A claimed scope continues to conflict with other tasks when submitted for review. Only accept the result after an independent person or review session has checked the source and evidence:

   ```console
   python hq.py --data-dir .demo-board/manual review TASK_ID --actor reviewer-1 --decision accepted --text "Record the independent checks here."
   ```

   If it fails:

   ```console
   python hq.py --data-dir .demo-board/manual review TASK_ID --actor reviewer-1 --decision changes --text "State the specific discrepancy and acceptance criterion."
   ```

   The result returns to the queue; claim again before continuing. Review labels cannot verify the real identity of the reviewer.

## Gate the merge on accepted prerequisites

Replace the placeholders below with the real IDs returned at creation:

```console
python hq.py --data-dir .demo-board/manual create --title "Verify integrated release" --description "Combine the reviewed changes and run regression checks." --role reviewer --depends-on FORMULA_ID --depends-on TESTS_ID --depends-on DOCS_ID
python hq.py --data-dir .demo-board/manual readiness RELEASE_ID
```

Wait until the three dependencies are `done`; then claim the release card, do the real check and submit it. Board status does not merge branches, execute the tests or bypass project rules. Cancel only a card that is no longer needed and is not active; if work is actually running, stop it using its own tool before changing its board state.

To prepare a deliberate multi-card handoff, see [task bundles](BUNDLES.md). The bundle is a local artifact, not an authorization to forward it or launch an assistant.

For limits, data handling and security, see the [security policy](../SECURITY.md) and [troubleshooting](TROUBLESHOOTING.md).

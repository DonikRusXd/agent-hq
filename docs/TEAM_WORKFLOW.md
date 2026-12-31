# Coordinate three coding workers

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

Inspect the task cards and project files at `.demo-board/parallel-release/project`. The actual final artifact can be tested again:

```console
cd .demo-board/parallel-release/project
python -m unittest -v
```

Use the first checkout directory for the remaining CLI examples. Do not commit the retained demo board or its generated evidence.

## Operate the board yourself

Start a fresh board, for example under `.demo-board/manual`. Keep the same `--data-dir` in every command. In the dashboard, **Claim next** previews the selected filters before **Confirm claim**. The next matching ready task is selected atomically only after confirmation, so the preview does not identify or reserve a particular task; select a card to see its **Next actions** and blockers. **Preview handoff** lets you read and manually copy the JSON. Create cards in your own project; here the default project named `workspace` is used.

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

   The selected card and project context are printed as JSON. Read the complete text before sharing. The board has no way to decide what information an outside tool is authorized to see.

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

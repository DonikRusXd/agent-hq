# Troubleshooting

| Symptom | What to check first |
| --- | --- |
| Python command not found | Run `python --version`. On Windows try `py -3 --version`; on macOS/Linux the interpreter may be called `python3`. Use Python 3.10+ and the same interpreter for server, CLI and examples. |
| Browser cannot reach the server | Use the exact `http://127.0.0.1:PORT/` printed by `hq.py serve`, not a saved port, LAN IP or hostname. Make sure the server terminal is still running. Stop your own demo server with Ctrl+C and restart using `--port 0` if needed. |
| Demo succeeds but I see an empty board | Start the server against the same retained directory used by the demo: e.g. `--data-dir .demo-board/first-look` for the museum-label example. The parallel-release demo stores its board inside the retained output directory at `board/`. |
| I see totals and a timeline instead of task cards | That is the default **Overview**. Select **Open workboard** or **Workboard** for the list; **Activity** opens the recorded journal. Neither view is a live worker/process feed. |
| The color or appearance changed | Select **Appearance**: **DonDive**, **Mac light**, **Mac dark**, or **Mac system**. The last follows your browser/system light-dark preference. **Reset view preferences** keeps the selected appearance. Browser preferences are saved per local origin, including port, so a new port can start with the default view. |
| Board looks empty or a CLI task does not appear in the dashboard | Check the data directory on both commands. `--data-dir` comes before the subcommand. The default is an app-data directory named `JarvisHQ-OSS`; environment variable `JARVIS_HQ_DATA_DIR` can override it. |
| Action saved but refresh failed, or connection lost | Do not immediately repeat the write. Check whether the server terminal is still running, refresh/reopen the board, and inspect the task state first. The previous action may already have been committed. |
| `claim-next` reports `no_ready_task` | This is a normal result. Inspect `list` and `readiness TASK_ID`, and verify any `--project` / `--role` filter. Do not assume that an empty response means the whole project is done. |
| `readiness` reports `scope_conflict` | Read the conflicting task and overlapping path information. Wait for the other task to finish review or consciously redefine the division of work. A submitted task still holds its scope. Do not work around the check by creating a fake project name. |
| `readiness` reports `dependency_not_done` | Verify that every required card is accepted (`done`), not merely submitted, blocked or cancelled. Inspect dependencies using real task IDs. |
| `readiness` reports `wait_cycle` | The proposed claim would create a circular wait involving unfinished work and scope ownership. Inspect the referenced task and overlapping scopes. Do not wait indefinitely or force a claim; coordinate an explicit release of the blocking scope first. |
| `readiness` reports `status_not_queued` | A previously claimed, blocked, submitted, completed or cancelled card is not ready for a new claim. Read its status rather than trying repeatedly. |
| Review rejects your request | Make sure the task is in review and the reviewer label differs from the claiming label. A change request needs a specific reason. A reviewer label is not a verified identity. |
| Database/storage error | Check free disk space and write access for the chosen private data directory. Do not delete, overwrite or repair a real SQLite board blindly. Stop your own server, preserve a backup and use a new disposable board to reproduce the issue. |
| Demo refuses to reuse directory | To inspect an existing retained demo, just start the server with its matching data directory. For a new replay choose another name for `--keep`, such as `.demo-board/parallel-2`; change the server directory to match. Example scripts intentionally refuse existing output directories. Never point a demo at your real board. |
| CLI cannot reach an AI provider | That is outside the board's scope. Agent HQ never calls a provider or launches an AI session, so check your separately opened tool. Do not paste an API key into a card to fix it. |

A readiness result is a snapshot. Between a check and the claim, another participant may claim the scope. If that happens, retry by inspecting the current board, not by bypassing the ownership check.

## Diagnose a board without changing it

If the checkout or release you are using includes `hq_doctor.py`, point it at the **existing** board you want to inspect:

```console
python hq_doctor.py --data-dir .demo-board/first-task
python hq_doctor.py --data-dir .demo-board/first-task --project workspace --format json
```

Doctor reports a read-only workflow snapshot: whether work appears ready, waiting, claimed or awaiting review, relevant task IDs, detected circular waits, and recovery suggestions. It checks the selected project or all tasks, not just the cards currently visible in the browser. It does not start a worker, test the project, modify a task or repair SQLite. A claim is not proof that an external process is running. A `settled` report can include cancelled tasks, and a successful exit means the snapshot was readable, not that the project succeeded or that work is ready.

It needs an explicit existing local board directory; it will not create a missing one or use your default board. WAL boards or lingering WAL sidecars are refused; do not change journal modes or delete sidecars to bypass that check. Task IDs and status metadata can still be sensitive. The report omits authored task titles, scopes, actor names and notes; review it yourself before sharing. For full task context, use the dashboard locally instead of exporting private information.

## A stalled board or circular wait

Agent HQ rejects detected prospective circular waits; it does not silently release somebody else's scope or promise to repair every existing stalled board. In particular, an older board may already have competing work waiting on each other. Coordinate with the actual worker before changing a claimed card. Once that worker has stopped its external work, the matching assignee label can explicitly block the task and explain why:

~~~console
python hq.py --data-dir PATH block TASK_ID --agent WORKER_LABEL --text "Work stopped; temporarily release scope to resolve the wait."
~~~

When the conflicting work is resolved, use `requeue TASK_ID` against the same board and check readiness again. A requeue that would create another detected circular wait can be rejected. A blocked task still needs a new claim before work resumes. Do not mark incomplete work accepted or alter the database to bypass the check. For submitted work, use the normal independent review process.

## A minimal bug report without private data

1. Record `python --version`, OS, and the release/tag/commit of the code used.
2. Start a disposable board: `python hq.py --data-dir .demo-board/repro serve --port 0`.
3. Reproduce with fictional task titles and actor labels. Include the exact commands or clicks, expected result, observed result and relevant sanitized error. Do not attach your real database, handoff, logs, tokens, project paths or session history.
4. Run `python -m unittest discover -s tests -v` from the checkout and report only what actually ran. Follow [CONTRIBUTING](../CONTRIBUTING.md) and [SECURITY](../SECURITY.md) for suspected security problems.

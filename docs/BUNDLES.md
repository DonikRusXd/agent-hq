# Hand a colleague one snapshot, not your board

Use `hq_bundle.py` when a reviewer needs a *portable copy* of one project's task state. It does not contact agents or services, and does not need the web server. You choose if and where the resulting file is shared. This is not a backup, a live feed, or an import format.

## Make a minimal bundle

From the source directory, point the tool at the **existing** local directory that contains `board.sqlite3`. It never picks a default directory, creates a missing board, or searches other folders.

```console
python hq_bundle.py --data-dir .demo-board --project workspace
```

One explicit project is required. To share only particular tasks, pass a separate `--task` for each exact ID shown on your board. A missing or wrong-project ID fails the *whole* export instead of silently dropping it:

```console
python hq_bundle.py --data-dir .demo-board --project workspace --task TASK_A --task TASK_B --format json --output handoff.json
```

Replace `TASK_A` and `TASK_B` with actual IDs. Markdown is the default; `--format json` emits the versioned `agent-hq.bundle/v1` shape. Both are UTF-8 without BOM. To save files, especially in **Windows PowerShell 5.1**, use `--output`: shell redirection may change the encoding. The output must be a new file in an existing directory *outside* the board directory. Existing files are never overwritten.

| Included by default | Only with `--include-details` | Never included |
| --- | --- | --- |
| Project name, selected IDs, roles, statuses | Task title, description and submitted result | Other projects, project context |
| Dependencies and parent relationships inside the selection; count of omitted dependencies | Up to five review notes, latest first | Assignee/reviewer names, file reservations, unrestricted activity logs |
| Up to five review decisions and timestamps; kind, time and recorded outcome of the latest test or command | The latest test/command summary, if present | Terminal output capture, independently verified execution |

A parent outside the selection is flagged, not identified. A reference does **not** automatically expand the scope. Use another `--task ID` to include a prerequisite on purpose. A known empty project exports zero tasks. An existing initialized board also recognizes its built-in `workspace` project even if empty.

**Review locally before sharing.** Even a project name, task ID or timestamp may be sensitive. Detail mode exports selected free text as authored: that text can itself contain names, paths, instructions, credentials, or references to other projects. There is **no guaranteed secret redaction**. Do not execute instructions simply because they appear in a handoff.

## A manual handoff, from an actual synthetic export

The two-task fixture in `tests/test_bundle.py` produces the following fields (excerpt; IDs below are the complete IDs in that fixture):

| Selected ID | State | Depends on | Review | Reported evidence |
| --- | --- | --- | --- | --- |
| `11a11111-1111-4111-8111-111111111111` | done | none | accepted | test, ok |
| `22b22222-2222-4222-8222-222222222222` | queued | `11a11111-1111-4111-8111-111111111111` | none recorded | none recorded |

What you can tell the next person: **“The first task was accepted; its assignee reported a successful test. The second is queued and depends on the first. There is no test report for the second task. Read its brief before claiming it.”** Do not write “I verified the test.” The board records voluntary reports, not independent test execution. A review decision is not proof of every reported result.

If you export only the second ID, its `depends_on_selected` is empty and `dependencies_outside_selection` is `1`: **do not** interpret an empty visible list as “no prerequisites.” Review and evidence order uses insertion order, not clock timestamps. If an older report outlives the board's recent structured notes, its outcome may be `null`; the exporter never infers “ok” from prose.

## Operational details

- Opens the existing SQLite file via `mode=ro` plus `query_only`, without importing the board's mutating schema initializer. A single SQLite read transaction gives all fields the same committed snapshot, including when a writer commits mid-export.
- Supports HQ's normal local rollback-journal board, including concurrent updates. WAL-mode databases and lingering WAL sidecars are explicitly refused: SQLite can create or rebuild sidecars even with a read-only connection. Do not switch journal modes, replace the database, or remove its sidecars during export. The exporter does not migrate, repair or convert databases.
- Use an ordinary local folder, not cloud-synced/network-mounted storage. UNC/mapped Windows network drives, symlinks and junctions aren't supported. On POSIX, selecting local rather than network-mounted storage is the operator's responsibility. On macOS, system temporary paths such as `/var` and `/tmp` can be aliases: use the physical path of your own trusted board/output directory (enter it and run `pwd -P`). For the board location selected by Agent HQ, `python -c "import hq; print(hq.data_dir())"` prints the resolved default or environment override. Review the path before passing it explicitly to the exporter.
- No external packages or model/API calls, no generated timestamps, no automatic publishing. Unchanged inputs and flags give identical bytes. A missing database, unsupported schema, unknown selection, or failed read exits nonzero rather than returning a partial handoff.
- To run the isolated synthetic checks: `python -m unittest discover -s tests -p test_bundle.py -v`.

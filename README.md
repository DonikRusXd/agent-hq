# Agent HQ

**A local task board for coordinating coding assistants and people.**

Use it when more than one worker is touching a project: record who claimed each task, which files they intend to change, what depends on that work, and what has been accepted by a reviewer.

Agent HQ does **not** run AI models, open assistant sessions or execute work. You use your own editors and assistants; the board coordinates their tasks manually.

## Start here

1. If you have a release ZIP, **extract the entire archive**; otherwise use a Git checkout. Open a terminal in the folder containing `hq.py`. [ZIP and Windows launcher instructions](docs/PACKAGING.md).
2. You need Python **3.10 or newer** with its standard-library SQLite module. Check it:

   ```console
   python -c "import sys, sqlite3; print(sys.version.split()[0], sqlite3.sqlite_version)"
   ```

   If `python` is unavailable, substitute `python3` on macOS/Linux or `py -3` on Windows in every command below. No packages, account or API key are required.

3. Pick one way to try it:

### See a working board (recommended for a first look)

```console
python examples/museum-label/demo.py --keep .demo-board/first-look
python hq.py --data-dir .demo-board/first-look serve --port 0
```

After the server starts, open the exact local URL printed in the terminal. The **Overview** is a snapshot of your local board; select **Open workboard** (or the **Workboard** tab) to inspect its tasks. The first command demonstrates a real review workflow with fictional data; it rejects an incorrect draft, accepts a corrected revision, and preserves an isolated demo board. It refuses to overwrite an existing directory. For a repeat, pick a new name in **both** commands. To exercise parallel scopes and blocked dependencies instead, try the [three-worker demo](docs/TEAM_WORKFLOW.md#reproduce-the-whole-workflow).

### Create your own first task

```console
python hq.py --data-dir .demo-board/first-task serve --port 0
```

Open the exact `http://127.0.0.1:…/` address printed in the terminal. The port is chosen at startup. On **Overview**, select **+ New task** and follow the [five-minute walkthrough](docs/TEAM_WORKFLOW.md#your-first-task) to create, claim, record real evidence and review one task yourself.

Both routes use disposable boards separate from your real records. Press Ctrl+C in the server terminal to stop; start again using the same directory to see your saved board.

## Use the board on your project

1. Create a task with a concrete result, a relative file scope and any prerequisite tasks.
2. Claim a ready task using a worker label. The board checks conflicting scopes in the same project; a claim is not a model launch.
3. Work in your own editor or assistant. Preview the handoff, share only approved context manually, then report what actually happened.
4. Submit the result. A separate reviewer verifies the evidence and records acceptance or required changes.

For real work, choose a private data directory outside a shared checkout; put the same `--data-dir PATH` before every subcommand. If you omit it, Agent HQ uses a per-user application data directory (or `JARVIS_HQ_DATA_DIR`).

**Learn next:** [terms and practical workflow](docs/TEAM_WORKFLOW.md) · [manual task bundles](docs/BUNDLES.md) · [troubleshooting](docs/TROUBLESHOOTING.md).

## Navigate your workspace

- **Overview** opens first. It shows the total task count, status counts and recent entries from the local board journal. Ready counts marked “loaded” refer to the tasks currently loaded by the dashboard. The self-contained atmospheric background and original line-art numbers are visual design, not a live feed or process telemetry.
- **Workboard** is the task list and inspector; **Projects** opens project management; **Activity** opens the recorded activity journal.
- Use **Appearance** in the navigation area (at the bottom of the left sidebar in wide Mac-themed layouts; otherwise in the header) to keep the original **DonDive** look or switch to **Mac light**, **Mac dark** or **Mac system** (follows the browser/system color preference). These are browser themes, not native operating-system integrations. Local icons and artwork need no external assets; changing appearance does not change board data or start work.

## Know the boundaries

- Worker and reviewer labels are **not authenticated identities**. The board does not verify who performed the work or whether a reported test actually ran.
- File scopes are **advisory claims**, not filesystem locks or access permissions. Separate working copies and actual authorization still matter.
- Local loopback only. The SQLite board is not application-encrypted. Task briefs, notes and handoffs can contain sensitive text. Review the entire content before sharing; do not paste secrets or expose the server publicly.

[Architecture](docs/ARCHITECTURE.md) · [Security and privacy](SECURITY.md).

## Contribute

```console
python hq.py --help
python -m unittest discover -s tests -v
python examples/parallel-release/demo.py
```

The full test suite is in the Git checkout. [Contributing](CONTRIBUTING.md) · [Roadmap](docs/ROADMAP.md) · [Third-party notices](docs/THIRD_PARTY.md) · [ISC License](LICENSE).

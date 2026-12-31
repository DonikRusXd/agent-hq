# Agent HQ

**Coordinate coding tasks across multiple assistants from a local board.**

Agent HQ is a local task board for people who work with coding assistants, editors or terminals. Give each worker a concrete task and file scope. See what's ready, prevent overlapping claims, and keep the result with an independent review. You launch your own tools; the board only coordinates work.

## Start in 60 seconds

From the checkout containing `hq.py`, use **Python 3.10+** with its standard-library `sqlite3` module:

```console
python hq.py serve
```

Open the `http://127.0.0.1:…/` address printed in the terminal. No setup wizard, package install, account, model download or API key is required. Ctrl+C in the terminal stops the server. If you are using a local release ZIP, see [packaging and verification](docs/PACKAGING.md).

In the dashboard, use **+ New task** to define work and **Claim next** to preview the selected filters and confirm the claim. The server chooses a ready task atomically at confirmation. Select a card for its readiness and handoff.

Want something you can inspect instead of an empty board? Replay a complete, fictional three-worker coding workflow:

```console
python examples/parallel-release/demo.py --keep .demo-board/parallel-release
python hq.py --data-dir .demo-board/parallel-release/board serve --port 0
```

The first command creates a new, isolated demo with a working Python artifact and actual tests. It refuses an existing output directory. The second opens that board's dashboard. Neither command launches or messages an AI.

> On Windows, substitute `py -3` for `python` if needed. Copy the actual URL printed by the server, not a predetermined port.

## How teams use it

| Step | Operator / worker does |
| --- | --- |
| Create | Define a concrete outcome, file scope and any prerequisite cards. |
| Claim | Take a ready task; overlapping file scopes in the same project cannot be claimed simultaneously. |
| Work | Open your editor or assistant yourself. Read the task handoff. Report actual progress and evidence. |
| Review | Submit the result, then have a different reviewer accept or request changes. |

Use the board to coordinate Codex, Claude, other coding assistants or humans **manually**. See the [practical three-worker guide](docs/TEAM_WORKFLOW.md) for CLI commands, readiness and safe handoffs. For a deliberately shared, inspectable handoff across multiple cards, see [task bundles](docs/BUNDLES.md). Try the smaller [museum-label demo](docs/DEMO.md) for just the review loop.

## Know the boundaries

Agent HQ does not run models or commands, discover other sessions, import chat history, manage provider quotas or connect to external tools. Actor labels are not authenticated identities. File scopes are advisory claims, not filesystem locks or access permissions. Work can still conflict outside the board; reserve separate working copies where appropriate.

It is a single-account, loopback-only application. Board data and handoffs can contain full notes, context and results, stored without application-level encryption. Never paste secrets, expose the server on a public network or treat handoff text as execution permission. Use a separate private directory for real boards (`--data-dir PATH` before the subcommand); the browser and CLI must point at the same board. More: [architecture](docs/ARCHITECTURE.md) · [security](SECURITY.md) · [troubleshooting](docs/TROUBLESHOOTING.md).

## Contribute

```console
python hq.py --help
python -m unittest discover -s tests -v
python examples/parallel-release/demo.py
```

[Contributing](CONTRIBUTING.md) · [Roadmap](docs/ROADMAP.md) · [Third-party notices](docs/THIRD_PARTY.md)

[ISC License](LICENSE). Preserve the copyright and permission notice.

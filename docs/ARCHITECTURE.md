# Architecture and trust boundary

## One board, two ways to use it

```text
Browser on this machine ── loopback HTTP ──┐
                                          ├─ task lifecycle ── local SQLite board
Terminal: python hq.py … ──────────────────┘

Editor, terminal, external model: not connected to the board.
A person may copy a handoff out or enter results back in.
```

`hq.py` is the command-line and local-server entry point. The board logic in `workboard.py` implements the task lifecycle. It records progress and results, checks dependencies and rejects conflicting file scopes at claim time. The browser and CLI expose the same board when pointed at the same data directory. Use `python hq.py --help` and `python hq.py SUBCOMMAND --help` for the accepted options.

The project is a standalone distribution of the task-board part of a desktop project, not the full desktop assistant. It deliberately omits session scanners, account integrations, native launchers and executable model runners. No provider or model is required to exercise the task lifecycle.

## What “review” means

A worker claims a card and submits a result. That is a request for review, not a “passed” badge. A reviewer should compare a concrete artifact or test outcome with the acceptance criteria, then accept it or ask for a specific change. The board can distinguish actor strings; it cannot prove two different people are behind them. Do not use a role label as a security boundary.

Dependencies express ordering **between cards**. Scopes describe intended file ownership **within the board**. They do not inspect your working tree, lock a real file, grant filesystem access or replace a code review. A report is text supplied by whoever ran the work. It is not a captured process log.

## Where information goes

The local board stores what you enter. The data directory is a good place to draw a boundary: give demos, tests and real work separate directories. If a handoff will leave your machine, read it first. What is safe in a private task card may not be safe to paste into another service.

The CLI can also delegate child tasks and record explicitly classified command/test summaries. Those summaries are entered manually; no shell commands are executed or discovered by the board.

The service is intended for local loopback use. Do not expose it through port forwarding, a public tunnel or a shared proxy. A loopback address is not protection from untrusted programs running as you. There is no promise of encryption at rest, authenticated users, tamper-evident records or an enterprise audit trail.

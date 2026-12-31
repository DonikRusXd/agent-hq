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

## Snapshot performance (0.4.0)

Readiness for a full board snapshot now uses a transaction-local index of active file scopes instead of comparing every displayed queued scope with every active scope. The index preserves component boundaries, project isolation, reason ordering and leases held by tasks in review. Claim operations still perform their own atomic checks. The existing 500-card display cap stays in place; active scopes from cards outside that window still count.

A synthetic comparison of the previous implementation and the candidate used the same disposable boards on Linux with Python 3.12 and standard-library SQLite. Direct times are median wall-clock measurements of a board snapshot (20 samples, 8 for the dense fixture); HTTP times add loopback request, serialization and client parsing (12 samples, 5 for dense). No production boards or user-machine measurements were used.

| Synthetic fixture | Direct snapshot (before → after) | Loopback HTTP state (before → after) |
| --- | ---: | ---: |
| 100 mixed tasks | 5.34 → 4.08 ms | 12.61 → 20.16 ms |
| 500 mixed tasks | 90.95 → 32.64 ms | 97.41 → 58.39 ms |
| 1,000 mixed tasks (500 displayed) | 134.73 → 30.91 ms | 190.74 → 63.90 ms |
| 500 dense-overlap tasks | 101.55 → 100.77 ms | 346.21 → 343.27 ms |

The mixed fixtures contained active, done, blocked and queued cards with synthetic notes, dependencies and some overlapping scopes. The dense fixture represented 40,000 legitimate blocker reasons, not an ordinary mixed board. Snapshot hashes were identical before and after for all four fixtures. Larger mixed reads benefited; the dense case changed little, and the smaller HTTP result was noisy and did not improve. These numbers are illustrative, not user-PC timings, browser FPS, or a latency guarantee. The full Git checkout includes deterministic regression coverage for scope-index equivalence, reason order, hidden active leases and bounded cache size (`tests/test_performance.py`); the portable runtime does not include developer tests.

### Browser task selection

A separate local Chromium 156 trace used 500 loaded synthetic task rows and 32 selected cards, including a forced layout after each selection. Compare the original DonDive theme before and after using this same scenario; the new Mac light theme has no equivalent pre-change baseline.

| Theme / implementation | Selection median | Selection p95 | Total layout time in the trace | Selected row nodes retained |
| --- | ---: | ---: | ---: | ---: |
| DonDive, before | 80.1 ms | 175.3 ms | 1,304.2 ms | 0 / 32 |
| DonDive, after | 8.0 ms | 14.4 ms | 116.2 ms | 32 / 32 |
| Mac light, after | 11.2 ms | 74.8 ms | 135.8 ms | 32 / 32 |

No external requests or browser errors were observed in these traces. A 750 ms idle sample made no requests; this is a short synthetic observation, not a guarantee about every system or workflow. Mac light showed more variation in upper-tail selection timing. These selection timings describe this local browser test, not the whole app, arbitrary boards, measured FPS, macOS native performance or a universal speed-up.

## What “review” means

A worker claims a card and submits a result. That is a request for review, not a “passed” badge. A reviewer should compare a concrete artifact or test outcome with the acceptance criteria, then accept it or ask for a specific change. The board can distinguish actor strings; it cannot prove two different people are behind them. Do not use a role label as a security boundary.

Dependencies express ordering **between cards**. Scopes describe intended file ownership **within the board**. They do not inspect your working tree, lock a real file, grant filesystem access or replace a code review. A report is text supplied by whoever ran the work. It is not a captured process log.

## Where information goes

The local board stores what you enter. The data directory is a good place to draw a boundary: give demos, tests and real work separate directories. If a handoff will leave your machine, read it first. What is safe in a private task card may not be safe to paste into another service.

The CLI can also delegate child tasks and record explicitly classified command/test summaries. Those summaries are entered manually; no shell commands are executed or discovered by the board.

The service is intended for local loopback use. Do not expose it through port forwarding, a public tunnel or a shared proxy. A loopback address is not protection from untrusted programs running as you. There is no promise of encryption at rest, authenticated users, tamper-evident records or an enterprise audit trail.

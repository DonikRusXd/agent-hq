# Contributing

Small, reproducible contributions are welcome. Prefer a fixture or scenario that somebody else can run without your local machine, private work or an AI account.

## Development loop

1. Use Python 3.10+ (standard library only). From a clean checkout:

   ```console
   python -m unittest discover -s tests -v
   python examples/museum-label/demo.py
   python examples/parallel-release/demo.py
   ```

2. Make one focused change. If the lifecycle, readiness or file-scope logic changes, add an isolated test using temporary data. Include both a valid path and a meaningful rejection. Do not rely on a real local board or on the order of unrelated tests.
3. If the dashboard changes, open `python hq.py --data-dir .demo-board/repro serve --port 0` at the printed address; check the actual visible state and failure feedback as well as success. Keyboard-only navigation and understandable error messages are useful checks.
4. Report the changed files, commands actually run, observed outcomes and limitations. A successful test on one OS is not evidence for all platforms.
5. Inspect your staged file list and diff for private databases, generated notes, local paths, tokens, logs and screenshots. Only use synthetic data in reproducible reports.

## Issues and pull requests

The following Markdown templates are available in the Git checkout and the portable release ZIP. Automated GitHub workflows, where present, are kept in the Git checkout.

- Use the [bug report template](.github/ISSUE_TEMPLATE/bug_report.md) for a reproducible failure.
- A [feature request](.github/ISSUE_TEMPLATE/feature_request.md) should describe a real coordination problem, not just a feature name or a speculative metric.
- Use the [PR checklist](.github/PULL_REQUEST_TEMPLATE.md) to state what you changed, what you actually checked, and what remains uncertain.
- Do not post suspected vulnerability details, credentials or private records publicly; see [SECURITY.md](SECURITY.md).

Useful contributions include regression tests for dependency ordering and scope claims, actionable UI error feedback, clearer local docs and new synthetic examples. Check [the roadmap](docs/ROADMAP.md) before proposing an extensive change.

Do not add automatic provider calls, session scanning or new network exposure as incidental changes. Discuss any trust-boundary change first. Read the [architecture](docs/ARCHITECTURE.md) and [third-party material guidance](docs/THIRD_PARTY.md) before adding code or assets.

## Licensing

This project is released under the [ISC License](LICENSE). Submit only contributions you have the right to license under ISC. Preserve the copyright and permission notice, and document all required third-party terms and notices.

# Contributing

Start with a small reproducible change. A useful issue includes the Python version, OS, commands or clicks, expected result and actual result. Create a fresh local board and use made-up names and messages; do not attach your real board or a screenshot of private tasks.

## Development loop

1. From a clean checkout, run `python -m unittest discover -s tests -v`. Use Python 3.10+; dependencies for the core are from the standard library.
2. Make one focused change. For a lifecycle change, add an isolated test that creates temporary data, checks the success case and checks a meaningful rejection (for example, a second worker trying to claim the same scope).
3. Run the suite again. If you changed the dashboard, start `python hq.py --data-dir .demo-board serve --port 0`, open the printed address and try the affected action. Verify visible failure feedback as well as success. Never use your real board for a fixture.
4. State what changed, how you checked it and what you did **not** check. Include screenshots only of synthetic tasks on a newly created board. Before sharing a patch, inspect the staged file list and diff for databases, temporary files, full paths or private notes.

## Useful contributions

- A reproducible bug in the claim, dependency or review lifecycle.
- Tests covering a documented Python version or platform that you actually ran.
- An accessibility improvement that makes task state or errors easier to understand without relying only on color.
- A smaller or clearer reproducible demo. Label sample content as fictional.

Do not add automatic provider calls, session scanning or public network exposure as incidental changes. Discuss changes to the trust model before implementation. Do not introduce third-party code or assets without recording their origin and applicable terms. For possible security issues, follow [SECURITY.md](SECURITY.md) rather than posting sensitive details in a public issue.

## Licensing

This project is released under the [ISC License](LICENSE). Submit only contributions you have the right to license under ISC. Preserve the copyright and permission notice, and document the applicable terms and required notices for any separately licensed third-party material.

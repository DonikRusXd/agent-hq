# Agent HQ

A local task board for work you do across several assistants, editors or terminals. It answers three questions: **Who has this task? What evidence did they leave? Has someone else checked it?** It does not call a model, spend credits or give an assistant permission to run commands.

For example, two people or tools can end up editing the same documentation page. Give each change a card with a file scope. The board can reject overlapping claims; a separate reviewer can accept the result or request changes. You do the work in your editor. The board keeps the handoff and the review together.

## Run locally

You need Python **3.10 or newer**, including the standard-library `sqlite3` module. No package installation, account, API key, model download or cloud service is needed. From the directory containing `hq.py`:

```console
python hq.py serve
```

Open the **http://127.0.0.1:…** address printed in the terminal. The port is selected at startup, so copy the actual address rather than a number from a screenshot. Keep the terminal open; press **Ctrl+C** there to stop. On Windows, if your Python command is `py -3`, use that in place of `python` throughout.

To try it without mixing demo tasks with your real board, choose a new directory:

```console
python hq.py --data-dir .demo-board serve --port 0
```

The examples create local database files; keep those out of Git. For real projects choose a private data directory outside the checkout. Use the **same directory on every command** that should see the same tasks. `--data-dir` goes **before** the subcommand. The default uses an application data directory named `JarvisHQ-OSS`; you can override it with `JARVIS_HQ_DATA_DIR`.

## Your first handoff

1. **Create** a card with a concrete result to deliver, a role and, where relevant, the files it covers.
2. **Claim** it under a worker label. Report what you actually examined or tested, including anything you could not check.
3. **Submit** a result. Submitted is not the same as done: an independent reviewer can send it back or accept it.
4. **Handoff:** read the card's handoff text, then copy the necessary context into an editor or assistant **yourself**. A handoff does not send anything.

You can also use the command line. Run the first command, then replace `TASK_ID` below with the returned `id` (no angle brackets):

```console
python hq.py --data-dir .demo-board create --title "Check a museum label" --description "Check the exhibit label against the supplied fictional brief." --role reviewer
python hq.py --data-dir .demo-board claim TASK_ID --agent copy-reader
python hq.py --data-dir .demo-board report TASK_ID --agent copy-reader --text "Compared the English label with the fictional exhibit brief."
python hq.py --data-dir .demo-board submit TASK_ID --agent copy-reader --text "Checked the object, date and wording against the brief."
python hq.py --data-dir .demo-board review TASK_ID --actor second-reader --decision accepted
python hq.py --data-dir .demo-board handoff TASK_ID
python hq.py --data-dir .demo-board list
```

Those notes are example wording, not evidence of work. For a complete result you can check for yourself, follow the [five-minute offline demo](docs/DEMO.md). It includes a fictional exhibit, a real acceptance check and an example of returning work for changes.

## What is and isn't included

- **Included:** task ownership, roles, dependencies, overlapping-scope checks, progress notes, submission, review, a local dashboard and a CLI backed by a SQLite board.
- **Not included:** automatic model calls; providers or quotas; remote worker control; shell or project-file monitoring; chat-history import; access to a private desktop installation. A role is a label, not a model or a permission.
- **Local, not multi-tenant:** use this on a computer you trust. Actor labels are not authenticated identities. Scope locks are agreements between board participants, not operating-system file locks. Agent HQ cannot verify that a command in a progress note really ran.

## Development

```console
python hq.py --help
python -m unittest discover -s tests -v
```

**Privacy:** The SQLite file stores what you type without application-level encryption. A manual handoff may contain the full task brief, notes, submitted result and project context. Read it before sharing; limited pattern filtering is not a secret scrubber.

Read [the architecture and trust boundary](docs/ARCHITECTURE.md), [contributing guide](CONTRIBUTING.md) and [security policy](SECURITY.md). Third-party assets and fixtures have their own [provenance rules](docs/THIRD_PARTY.md).

## License

Agent HQ is licensed under the [ISC License](LICENSE). Copyright (c) 2026 DonikRusXd. You may use, modify and distribute the code under the terms of that license. Preserve the required copyright and permission notice.

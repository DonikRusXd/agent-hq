# Run Agent HQ from a portable ZIP

The ZIP contains plain Python source, the browser dashboard, documentation and fictional examples. There is no installer, background service or model download. Git is **not** needed to run the extracted app. Use a ZIP from a source you trust; the filename alone does not establish its origin.

## Start on your computer

Use Python 3.10 or newer with the standard-library SQLite module. Extract the **whole archive** into a new folder; do not run files from inside the archive viewer. Open a terminal inside the extracted folder containing **hq.py** and **VERSION**.

**Windows:** after extraction, double-click **tools/start-windows.cmd**. It opens a terminal, checks Python and SQLite and prints the local dashboard address. Keep the terminal open. If you prefer PowerShell or want to choose the board location, run:

```powershell
python -c "import sys, sqlite3; print(sys.version.split()[0], sqlite3.sqlite_version)"
python hq.py serve --port 0
```

If Windows recognizes the Python launcher but not `python`, use `py -3` instead. You do not need to run as Administrator.

**macOS and Linux (Terminal):**

```sh
python3 -c "import sys, sqlite3; print(sys.version.split()[0], sqlite3.sqlite_version)"
python3 hq.py serve --port 0
```

Open the **http://127.0.0.1:…/** address printed in that terminal. The port changes on purpose. To stop, press **Ctrl+C** in the same terminal. Use the same private data directory when restarting or running CLI commands. The launcher, CLI and those commands use the same default board: the `JarvisHQ-OSS` folder below `LOCALAPPDATA` on Windows, `~/Library/Application Support` on macOS, or `XDG_DATA_HOME` (falling back to `~/.local/share`) on Linux. You can set `JARVIS_HQ_DATA_DIR` for all commands, including the Windows launcher, or use `--data-dir PATH` before the subcommand. Python older than 3.10, or a missing `sqlite3` import? Install a supported Python build with SQLite, not a package named “sqlite3” from pip.

**Try it without real data.** Run `python examples/museum-label/demo.py` (or `python3` on macOS/Linux). It takes the example through a rejected draft and an accepted revision on a disposable board. No dashboard or registration needed. See [the example](DEMO.md).

**Upgrade or remove.** Stop the server, back up your private board directory, extract the new version into a *different* empty folder and point it at your data directory. If you no longer want the application, remove the extraction folder. Your board remains separate; do not remove it unless you mean to erase your records. The ZIP is not a board backup or a copy of an installed desktop profile.

## Build or verify offline (maintainers)

These commands require **Git and a trusted Git checkout**, not merely the extracted ZIP. An independent source checkout matters: comparing a suspect file to its own included checksum is not an authenticity check. Starting in the repository root:

```console
python tools/release.py dry-run
python tools/release.py build --out-dir .
python tools/release.py verify agent-hq-0.3.0.zip
python tools/release.py smoke-test agent-hq-0.3.0.zip
```

Use the current filename printed by the build. See [CHANGELOG.md](../CHANGELOG.md) for release changes. For regular builds, use an existing output directory **outside the checkout** (quote paths with spaces). The builder never overwrites an existing file. Keep the generated ZIP out of Git. No release command uploads anything or creates a tag.

- **dry-run** prints the exact file list, source commit and expected SHA-256 without writing an archive. The committed **VERSION** file names it.
- **build** reads only the named regular files from the committed Git objects at HEAD, not the index or working-tree files. Even if someone has staged a change, edited a public file locally, or committed an unrelated database, the builder does not pick it up. Edits meant for release must first be committed. A secret written *inside* an allowed public file can still leak: review the commit before distributing it.
- **verify** compares every archive byte (including member names, content and metadata) against a reconstruction from this checkout's committed release inputs. It does not execute code or extract the archive. An identically named ZIP from a different source snapshot is not interchangeable. If distributing a checksum, share it via an independently trusted channel; this project does not sign archives.
- **smoke-test** performs that verification first, extracts to a fresh temporary directory, checks the shipped doctor against a disposable empty board without changes to its SQLite file contents, runs the shipped fictional demo(s), then starts the extracted dashboard and requests the HTML, JavaScript and stylesheet over local loopback. It stops the child server and cleans up the temporary board. Run only with a trusted checkout. No Python packages, internet service, production data, credentials or model calls are involved.

Two builds of the same release inputs should have identical bytes across checkouts: sorted forward-slash names under one versioned folder, fixed timestamps and file modes, canonical Git blob contents and no compression-library variability (stored ZIP). Git metadata, CI, developer tests, credentials, live boards and workstation paths are not release inputs. The explicitly named public contribution templates (Markdown only) are included so the offline links in CONTRIBUTING.md still work. The full test suite and release builder live in the Git checkout.

## Platform coverage

The Windows development check exercises a build from a clean Git worktree, two byte-identical ZIPs, a freshly extracted demo, and HTTP responses from the extracted board. The CI definition covers Python **3.10 and 3.13 on Windows, macOS and Linux**, plus **3.11 and 3.12 on Linux**. A defined workflow is not a passed run: macOS/Linux and other Python versions have not been verified by that local Windows check. CI uses read-only repository permissions and never publishes a release.

"""Build, reproduce and locally smoke-test the portable Agent HQ distribution."""
import argparse
from dataclasses import dataclass
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time
import zipfile

ROOT = Path(__file__).resolve().parents[1]

# Release policy: exact names, never a directory walk, extension glob or Git archive of ".".
REQUIRED = (
    "LICENSE", "VERSION", "CHANGELOG.md", "README.md", "CONTRIBUTING.md", "SECURITY.md",
    "hq.py", "workboard.py", "hq_doctor.py", "hq_bundle.py", "tools/start-windows.cmd", "web/app.js", "web/index.html", "web/style.css",
    "docs/ARCHITECTURE.md", "docs/BUNDLES.md", "docs/DEMO.md", "docs/THIRD_PARTY.md", "docs/PACKAGING.md",
    "examples/museum-label/demo.py", "examples/museum-label/first-draft.txt",
    "examples/museum-label/object-card.json", "examples/museum-label/revision.txt",
)
# Public extensions can be integrated separately. If one file of a feature is
# present, its entire named group must exist as regular files in the same commit.
FEATURES = (
    (".github/ISSUE_TEMPLATE/bug_report.md", ".github/ISSUE_TEMPLATE/feature_request.md",
     ".github/PULL_REQUEST_TEMPLATE.md"),
    ("docs/TEAM_WORKFLOW.md",), ("docs/TROUBLESHOOTING.md",), ("docs/ROADMAP.md",),
    ("examples/parallel-release/demo.py", "examples/parallel-release/fixture/mini_converter.py",
     "examples/parallel-release/fixture/test_mini_converter.py", "examples/parallel-release/fixture/USAGE.md",
     "examples/parallel-release/changes/mini_converter.py", "examples/parallel-release/changes/test_mini_converter.py",
     "examples/parallel-release/changes/USAGE-first.md", "examples/parallel-release/changes/USAGE-final.md"),
)
MAX_FILE, MAX_TOTAL = 4 * 1024 * 1024, 24 * 1024 * 1024
EPOCH = (1980, 1, 1, 0, 0, 0)


class ReleaseError(ValueError):
    pass


def git(root, *args, stdin=None):
    result = subprocess.run(
        ["git", "--no-replace-objects", "-C", str(root), *args], input=stdin,
        capture_output=True, timeout=30, check=False,
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": "", "GIT_TERMINAL_PROMPT": "0"},
    )
    if result.returncode:
        raise ReleaseError("Git could not read the local commit. Use a trusted checkout with a committed HEAD.")
    return result.stdout


@dataclass
class Snapshot:
    commit: str
    version: str
    files: dict[str, bytes]

    @property
    def prefix(self):
        return f"agent-hq-{self.version}"


def snapshot(root):
    commit = git(root, "rev-parse", "--verify", "HEAD^{commit}").strip().decode("ascii")
    allowed = sorted(set(REQUIRED).union(*FEATURES))
    entries = {}
    encoded = {name.encode("ascii") for name in allowed}
    tree = git(root, "ls-tree", "-l", "-z", commit, "--", *allowed)
    for row in tree.split(b"\0"):
        if not row:
            continue
        meta, path = row.split(b"\t", 1)
        # A directory in place of a file could return private child paths. Never read their blobs.
        if path not in encoded:
            raise ReleaseError("Release input unexpectedly contains a directory in place of a regular file.")
        name = path.decode("ascii")
        mode, kind, oid, size = meta.split()
        if mode not in (b"100644", b"100755") or kind != b"blob" or not size.isdigit():
            raise ReleaseError(f"Release input is not a regular Git file: {name}")
        if int(size) > MAX_FILE:
            raise ReleaseError(f"Release input exceeds the size budget: {name}")
        entries[name] = (oid, int(size))
    required = set(REQUIRED)
    for feature in FEATURES:
        if set(feature).intersection(entries):
            required.update(feature)
    missing = sorted(required.difference(entries))
    if missing:
        raise ReleaseError("Missing committed release file(s): " + ", ".join(missing))
    if sum(size for _, size in entries.values()) > MAX_TOTAL:
        raise ReleaseError("Release input exceeds the total size budget.")

    names = sorted(entries)
    order = [entries[n][0] for n in names]
    stream = io.BytesIO(git(root, "cat-file", "--batch", stdin=b"\n".join(order) + b"\n"))
    files = {}
    for name in names:
        oid, size = entries[name]
        if stream.readline(160).split() != [oid, b"blob", str(size).encode("ascii")]:
            raise ReleaseError("Inconsistent Git object header.")
        files[name] = stream.read(size)
        if len(files[name]) != size or stream.read(1) != b"\n":
            raise ReleaseError("Incomplete Git object.")
    if stream.read(1):
        raise ReleaseError("Unexpected Git object data.")
    if not re.fullmatch(rb"(?:0|[1-9][0-9]{0,3})(?:\.(?:0|[1-9][0-9]{0,3})){2}\r?\n?", files["VERSION"]):
        raise ReleaseError("VERSION must be one numeric major.minor.patch version.")
    return Snapshot(commit, files["VERSION"].decode("ascii").strip(), files)


def archive(snap):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED, allowZip64=False) as z:
        for name, contents in sorted(snap.files.items()):
            info = zipfile.ZipInfo(f"{snap.prefix}/{name}", EPOCH)
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            z.writestr(info, contents)
    return buffer.getvalue()


def verified_bytes(path, expected):
    # Verify the complete canonical byte stream, including paths and metadata, BEFORE parsing or extraction.
    if not path.is_file() or path.stat().st_size != len(expected):
        raise ReleaseError("Archive is missing, is not a file, or has a different size from this commit.")
    with path.open("rb") as handle:
        data = handle.read(len(expected) + 1)
    if data != expected:
        raise ReleaseError("Archive differs from the canonical release built from this commit.")
    return data


def run_demo(root, relative):
    proc = subprocess.run([sys.executable, "-E", "-s", "-B", str(root / relative)], cwd=root,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    if proc.returncode:
        raise ReleaseError(f"Extracted demo failed: {relative}\n{proc.stderr[-1200:]}")
    print(f"PASS: {relative}")


def smoke_doctor(root, board_dir):
    # Exercise the actual shipped doctor and its bundled dependencies, never a real board.
    def command(entry, *args):
        result = subprocess.run([sys.executable, "-E", "-s", "-B", str(root / entry),
                                 "--data-dir", str(board_dir), *args], cwd=root,
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        if result.returncode:
            raise ReleaseError(f"Extracted {entry} failed: {result.stderr[-1200:]}")
        return result.stdout

    command("hq.py", "list")
    before = {p.name: p.read_bytes() for p in board_dir.iterdir()}
    report = json.loads(command("hq_doctor.py", "--format", "json"))
    expected = {
        "schema": "agent-hq.doctor/v1", "scope": "whole_board", "workflow_state": "empty",
        "total_tasks": 0, "ready_count": 0, "queued_waiting_count": 0,
        "counts": {status: 0 for status in ("queued", "claimed", "in_review", "done", "blocked", "cancelled")},
        "open_tasks": [], "wait_cycles": [], "integrity_issues": [],
    }
    if not isinstance(report, dict) or any(report.get(key) != value for key, value in expected.items()):
        raise ReleaseError("Extracted doctor did not report the expected empty-board state.")
    after = {p.name: p.read_bytes() for p in board_dir.iterdir()}
    if set(before) != {"board.sqlite3"} or after != before:
        raise ReleaseError("Extracted doctor changed the test board or its sidecars.")
    print("PASS: extracted doctor reported the empty local board without changing its file contents.")


def smoke(snap, verified):
    # This executes trusted project code. It is separate from verification and never runs on arbitrary archives.
    with tempfile.TemporaryDirectory(prefix="agent-hq-zip-test-") as temp:
        # This directory was just created by us, not supplied as a board path.
        # Resolve platform temp aliases (e.g. macOS /var -> /private/var) here;
        # keep the doctor's refusal of aliased user-supplied paths intact.
        base = Path(temp).resolve()
        with zipfile.ZipFile(io.BytesIO(verified)) as z:
            z.extractall(base)
        root = base / snap.prefix
        if os.name == "nt":
            subprocess.run(["cmd.exe", "/d", "/c", r"tools\start-windows.cmd", "--check"],
                           cwd=root, check=True, timeout=20)
        smoke_doctor(root, base / "doctor-board")
        run_demo(root, "examples/museum-label/demo.py")
        if "examples/parallel-release/demo.py" in snap.files:
            run_demo(root, "examples/parallel-release/demo.py")
        stdout = base / "startup.txt"
        with stdout.open("wb") as out, (base / "errors.txt").open("wb") as err:
            proc = subprocess.Popen(
                [sys.executable, "-E", "-s", "-B", str(root / "hq.py"),
                 "--data-dir", str(base / "board"), "serve", "--port", "0"],
                cwd=root, stdout=out, stderr=err, stdin=subprocess.DEVNULL,
            )
            try:
                deadline = time.monotonic() + 15
                match = None
                while time.monotonic() < deadline and proc.poll() is None:
                    match = re.search(rb"(?m)^http://127\.0\.0\.1:([0-9]{1,5})/\r?$", stdout.read_bytes())
                    if match:
                        break
                    time.sleep(.05)
                if not match:
                    raise ReleaseError("Extracted dashboard did not announce its loopback address.")
                for path, mime in (("/", "text/html"), ("/app.js", "javascript"), ("/style.css", "text/css")):
                    conn = http.client.HTTPConnection("127.0.0.1", int(match[1]), timeout=5)
                    try:
                        conn.request("GET", path)
                        response = conn.getresponse()
                        if (response.status != 200 or mime not in response.getheader("Content-Type", "")
                                or not response.read(128).strip()):
                            raise ReleaseError(f"Extracted dashboard failed GET {path}")
                    finally:
                        conn.close()
            finally:
                if proc.poll() is None:
                    proc.terminate()
                try:
                    proc.wait(5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(5)
        print("PASS: freshly extracted dashboard served HTML, JavaScript and CSS on loopback only.")


def main(argv=None, root=ROOT):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("dry-run", help="show the committed source inventory without writing anything")
    build = commands.add_parser("build", help="create a deterministic ZIP; never overwrites a file")
    build.add_argument("--out-dir", type=Path, default=Path.cwd(), help="existing output directory")
    for cmd, helptext in (("verify", "compare a ZIP with this checkout's committed release inputs; no execution"),
                          ("smoke-test", "verify first, then test the extracted trusted project offline")):
        commands.add_parser(cmd, help=helptext).add_argument("archive", type=Path)
    args = parser.parse_args(argv)
    try:
        snap = snapshot(root)
        expected = archive(snap)
        name = snap.prefix + ".zip"
        print(f"Source: {snap.commit} | {len(snap.files)} public files\n"
              f"SHA-256: {hashlib.sha256(expected).hexdigest()}  {name}")
        if args.action == "dry-run":
            print("\n".join(snap.files))
        elif args.action == "build":
            destination = args.out_dir / name
            with destination.open("xb") as output:
                output.write(expected)
            print(f"Built: {destination}")
        else:
            data = verified_bytes(args.archive, expected)
            print("Verified: ZIP matches the release inputs byte for byte.")
            if args.action == "smoke-test":
                smoke(snap, data)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

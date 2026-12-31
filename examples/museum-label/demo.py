"""Replay a fictional museum-label review through the REAL Agent HQ CLI, offline."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent


def errors(label, card):
    years = re.findall(r"\b[0-9]{4}\b", label)
    problems = []
    if card["title"].casefold() not in label.casefold():
        problems.append("missing object title")
    if card["material"].casefold() not in label.casefold():
        problems.append("missing material")
    if years != [str(card["year"])]:
        problems.append(f"wrong year: expected {card['year']}, found {', '.join(years) or 'none'}")
    if len(label.split()) > card["max_words"]:
        problems.append("too many words")
    return problems


def replay(hq, data):
    def cli(*args):
        proc = subprocess.run(
            [sys.executable, str(hq), "--data-dir", str(data), *args],
            text=True, encoding="utf-8", capture_output=True, timeout=15, check=False,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8"},
        )
        if proc.returncode:
            raise RuntimeError(f"{args[0]} failed: {proc.stderr.strip()}")
        return json.loads(proc.stdout)

    def require(condition, message):
        if not condition:
            raise RuntimeError(message)

    card = json.loads((HERE / "object-card.json").read_text(encoding="utf-8"))
    draft = (HERE / "first-draft.txt").read_text(encoding="utf-8").strip()
    revision = (HERE / "revision.txt").read_text(encoding="utf-8").strip()
    cli("project", "--name", "museum-demo", "--summary", "Fictional offline task-board demonstration.")
    task = cli("create", "--project", "museum-demo", "--role", "executor",
               "--title", "Prepare the pocket sundial label",
               "--description", "Use the fictional object card. Include title, material and exact year in at most 24 words.",
               "--file", "exhibit/label.txt")["id"]
    print("1. Created a real card on the demo board.")
    cli("claim", task, "--agent", "demo-copy")
    cli("report", task, "--agent", "demo-copy", "--text", "First draft ready for fact-check against object-card.json.")
    first = cli("submit", task, "--agent", "demo-copy", "--text", draft)
    require(first["status"] == "in_review", "submission must not auto-accept")
    print("2. Submitted the first draft; it is in review, not done.")
    found = errors(draft, card)
    require(found == ["wrong year: expected 1924, found 1934"], "unexpected first-draft findings")
    returned = cli("review", task, "--actor", "demo-check", "--decision", "changes",
                   "--text", found[0] + ". Correct the year; keep the object and material.")
    require(returned["status"] == "queued", "changes must return the card to the queue")
    print("3. Reviewer requested a change:", found[0] + ".")
    cli("claim", task, "--agent", "demo-copy")
    require(not errors(revision, card), "the sample revision failed the reference check")
    cli("report", task, "--agent", "demo-copy", "--text", "Corrected the year; retained title and material.")
    cli("submit", task, "--agent", "demo-copy", "--text", revision)
    final = cli("review", task, "--actor", "demo-check", "--decision", "accepted",
                "--text", "Compared title, material, year and word count with the fictional card.")
    require(final["status"] == "done", "review did not accept the revision")
    exported = cli("handoff", task)
    require(exported["task"]["id"] == task and exported["mode"] == "manual",
            "handoff is not the expected manual record")
    print("4. Accepted the corrected label. Manual handoff obtained; nothing was sent.")
    print(f"PASS | task {task}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hq", type=Path, default=HERE.parents[1] / "hq.py",
                        help="path to this checkout's hq.py (normally autodetected)")
    parser.add_argument("--keep", type=Path, metavar="NEW_DIRECTORY",
                        help="preserve a NEW demo database for viewing; refuses to reuse an existing directory")
    args = parser.parse_args()
    hq = args.hq.resolve()
    if not hq.is_file():
        parser.error("hq.py not found; run against an extracted checkout, or pass --hq")
    if args.keep:
        data = args.keep.resolve()
        try:
            data.mkdir(parents=True, exist_ok=False)
        except FileExistsError:
            parser.error("--keep needs a new directory, not an existing board")
        replay(hq, data)
        print(f"Inspect with: python hq.py --data-dir \"{data}\" serve --port 0")
    else:
        with tempfile.TemporaryDirectory(prefix="agent-hq-demo-") as directory:
            replay(hq, Path(directory))


if __name__ == "__main__":
    main()

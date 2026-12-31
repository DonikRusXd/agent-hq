"""Deterministic three-worker coding demo: actual CLI, actual file edits, actual tests."""
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def replay(hq, output):
    board, project = output / "board", output / "project"
    shutil.copytree(HERE / "fixture", project)
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8"}
    logs = []

    def cli(*args, fails=False):
        proc = subprocess.run([sys.executable, str(hq), "--data-dir", str(board), *args],
                              text=True, encoding="utf-8", capture_output=True,
                              cwd=output, env=env, timeout=20)
        if fails:
            require(proc.returncode == 1, f"Expected rejection for {args[0]}: {proc.stdout}")
            require(bool(proc.stderr.strip()), f"Missing rejection message for {args[0]}")
            return
        require(proc.returncode == 0, f"{args[0]} failed: {proc.stderr.strip()}")
        return json.loads(proc.stdout)

    def check(item_id, ready, reason_codes):
        item = cli("readiness", item_id)
        require(item["task_id"] == item_id and item["ready"] is ready,
                f"Unexpected readiness: {item}")
        require({r["code"] for r in item["reasons"]} == set(reason_codes),
                f"Unexpected readiness blockers: {item['reasons']}")
        return item["reasons"]

    def create(title, desc, file, *args):
        return cli("create", "--project", "temperature-demo", "--title", title,
                   "--description", desc, "--file", file, *args)["id"]

    def next_claim(agent, expected, role="executor"):
        received = cli("claim-next", "--project", "temperature-demo", "--role", role,
                       "--agent", agent)
        if expected is None:
            require(received == {"task": None, "reason": "no_ready_task"},
                    f"Unexpected work available: {received}")
        else:
            require(received["task"] is not None and received["task"]["id"] == expected
                    and received["task"]["assignee"] == agent and received["reason"] is None,
                    f"Unexpected assignment: {received}")

    def state(task_id, expected):
        tasks = cli("list")["tasks"]
        card = next(t for t in tasks if t["id"] == task_id)
        require(card["status"] == expected, f"{card['title']} is {card['status']}, not {expected}")

    def report(task, agent, note):
        cli("report", task, "--agent", agent, "--text", note)

    def submit(task, agent, note):
        card = cli("submit", task, "--agent", agent, "--text", note)
        require(card["status"] == "in_review", "submission unexpectedly accepted")

    def review(task, actor, decision, note):
        card = cli("review", task, "--actor", actor, "--decision", decision, "--text", note)
        require(card["status"] == ("done" if decision == "accepted" else "queued"),
                f"Unexpected review result: {card['status']}")

    def apply(source, target=None):
        dst = project / (target or source)
        shutil.copyfile(HERE / "changes" / source, dst)
        return dst

    def test_project(label, expected_ok):
        proc = subprocess.run([sys.executable, "-m", "unittest", "-v"],
                              cwd=project, env=env, text=True, encoding="utf-8",
                              capture_output=True, timeout=20)
        output_text = proc.stdout + proc.stderr
        require((proc.returncode == 0) is expected_ok, output_text)
        require("Ran 3 tests" in output_text, "Expected three real regression tests")
        if expected_ok:
            require("OK" in output_text, output_text)
        else:
            require("FAILED (failures=3)" in output_text, output_text)
        logs.append(f"{label}\n{output_text.strip()}\n")
        return output_text

    def check_usage():
        usage = (project / "USAGE.md").read_text(encoding="utf-8")
        return [word for word in ("32 F = 0 C", "212 F = 100 C") if word not in usage]

    cli("project", "--name", "temperature-demo", "--summary",
        "Fictional Python release. Actors are labels for deterministic demo steps; no AI runs.")
    code = create("Fix conversion formula", "Implement C=(F-32)*5/9.", "mini_converter.py")
    tests = create("Add temperature tests", "Cover freezing, boiling and negative temperatures.",
                   "test_mini_converter.py")
    docs = create("Correct usage notes", "Show both endpoint examples in documentation.", "USAGE.md")

    next_claim("demo-code", code)
    next_claim("demo-tests", tests)
    next_claim("demo-docs", docs)
    for task in (code, tests, docs):
        state(task, "claimed")
    overlap = create("Overlapping formula edit", "Demonstrate an intentional conflicting claim.",
                     "mini_converter.py")
    release = create("Verify integrated release", "Run all three regressions and check both usage examples.",
                     "release-evidence.txt", "--role", "reviewer",
                     "--depends-on", code, "--depends-on", tests, "--depends-on", docs)
    print("1. All three distinct scopes are simultaneously claimed on one real board.")

    conflicts = check(overlap, False, ["scope_conflict"])
    require(any(reason["task_id"] == code for reason in conflicts), "wrong conflicting owner")
    blocked_on = check(release, False, ["dependency_not_done"])
    require({r["task_id"] for r in blocked_on} == {code, tests, docs}, "wrong prerequisites")
    cli("claim", overlap, "--agent", "demo-overlap", fails=True)
    cli("claim", release, "--agent", "demo-release", fails=True)
    next_claim("demo-extra", None)
    next_claim("demo-release", None, role="reviewer")
    print("2. The overlap and the three unsatisfied dependencies are correctly rejected.")

    handoff = cli("handoff", code)
    require(handoff["task"]["id"] == code and handoff["mode"] == "manual",
            "Unexpected handoff contract")
    # No handoff is sent anywhere; the deterministic substitutions below are the workers.
    apply("test_mini_converter.py")
    test_project("BEFORE: regression tests on the broken fixture", expected_ok=False)
    report(tests, "demo-tests", "Ran python -m unittest -v: 3 expected failures against the faulty formula.")
    apply("mini_converter.py")
    test_project("AFTER: regression tests on the corrected fixture", expected_ok=True)
    report(code, "demo-code", "Ran python -m unittest -v after applying the fix: all 3 tests passed.")
    submit(code, "demo-code", "Corrected F-to-C formula; all three regression cases pass.")
    check(overlap, False, ["scope_conflict"])  # A scope is still held in review.
    cli("review", code, "--actor", "demo-code", "--decision", "accepted", fails=True)
    cli("cancel", overlap)
    state(overlap, "cancelled")

    require("fahrenheit - 32" in (project / "mini_converter.py").read_text(), "Missing formula")
    review(code, "demo-review", "accepted", "Checked formula against the contract and the passing regressions.")
    submit(tests, "demo-tests", "Added freezing, boiling and negative cases; all three passed after the fix.")
    review(tests, "demo-review", "accepted", "Verified three real named cases and observed their passing run.")
    print("3. Real Python tests went from 3 failures to 3 passes; reviewer accepted code and tests.")

    apply("USAGE-first.md", "USAGE.md")
    missing = check_usage()
    require(missing == ["212 F = 100 C"], "Expected exactly one usage error")
    submit(docs, "demo-docs", "First revision updates the freezing example.")
    review(docs, "demo-review", "changes", "Missing the boiling example: 212 F = 100 C.")
    reasons = check(release, False, ["dependency_not_done"])
    require({r["task_id"] for r in reasons} == {docs}, "release should wait only for docs")
    cli("claim", docs, "--agent", "demo-docs")
    apply("USAGE-final.md", "USAGE.md")
    require(not check_usage(), "Final usage example mismatch")
    report(docs, "demo-docs", "Both reference examples are present.")
    submit(docs, "demo-docs", "Added the boiling example.")
    review(docs, "demo-review", "accepted", "Checked both reference examples in USAGE.md.")
    print("4. A separate scripted reviewer rejected incomplete usage notes; corrected revision accepted.")

    check(release, True, [])
    next_claim("demo-release", release, role="reviewer")
    test_project("RELEASE: integrated verification", expected_ok=True)
    require(not check_usage(), "Usage failed final check")
    hashes = [f"{hashlib.sha256((project / name).read_bytes()).hexdigest()}  {name}"
              for name in ("mini_converter.py", "test_mini_converter.py", "USAGE.md")]
    evidence = "\n".join(logs + ["SHA-256 OF FINAL ARTIFACTS", *hashes, ""])
    (project / "release-evidence.txt").write_text(evidence, encoding="utf-8")
    submit(release, "demo-release", "3 regressions passed; both usage examples checked. See release-evidence.txt.")
    review(release, "demo-review", "accepted", "Verified recorded tests and final file digests.")
    for task in (code, tests, docs, release):
        state(task, "done")
    print("5. Release readiness became true only after all three accepted; final verification passed.")
    print("PASS | fictional converter, four accepted cards, one intentional conflict cancelled")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hq", type=Path, default=HERE.parents[1] / "hq.py",
                        help="path to the root hq.py (normally detected automatically)")
    parser.add_argument("--keep", type=Path, metavar="NEW_DIRECTORY",
                        help="retain the synthetic board and working files in a new directory")
    opts = parser.parse_args()
    hq = opts.hq.resolve()
    if not hq.is_file():
        parser.error("hq.py was not found")
    if opts.keep:
        out = opts.keep.resolve()
        try:
            out.mkdir(parents=True, exist_ok=False)
        except FileExistsError:
            parser.error("--keep requires a new directory, not an existing board")
        replay(hq, out)
        print(f"Open: python hq.py --data-dir \"{out / 'board'}\" serve --port 0")
        print(f"Final artifact: {out / 'project'}")
    else:
        with TemporaryDirectory(prefix="agent-hq-parallel-demo-") as out:
            replay(hq, Path(out))


if __name__ == "__main__":
    main()

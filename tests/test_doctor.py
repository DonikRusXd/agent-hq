"""Read-only doctor behavior against disposable boards, including a real CLI."""
from __future__ import annotations

from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import hashlib
import json
import sqlite3
import subprocess
import sys
import threading
import unittest
import uuid

import hq_doctor as doctor
import workboard as board

ROOT = Path(__file__).resolve().parents[1]


class DoctorTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / "private-board"
        self.path = self.data / "board.sqlite3"
        override = patch.object(board, "DB", self.path)
        override.start()
        self.addCleanup(override.stop)

    def create(self, name, *, project="workspace", files=(), deps=(), role="executor"):
        return board.create({"title": name, "description": "private brief",
                             "project": project, "role": role, "files": list(files),
                             "depends_on": list(deps)}, [project])["id"]

    def cli(self, *args):
        return subprocess.run([sys.executable, "-B", str(ROOT / "hq_doctor.py"),
                               "--data-dir", str(self.data), *args],
                              capture_output=True, timeout=15)

    def file_snapshot(self):
        return {p.name: (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
                for p in self.data.iterdir()}

    def test_real_cli_privacy_and_core_readiness(self):
        board.context("secret label", "secret project context", ["secret label"])
        a = self.create("private A", files=["private/folder"])
        b = self.create("private B", files=["private/folder/b"], deps=[a])
        c = self.create("private C", files=["results"])
        d = self.create("private D")
        cancelled = self.create("private E")
        f = self.create("private F", deps=[cancelled])
        g = self.create("private G")
        other = self.create("private other", project="secret label", files=["private/folder"])
        board.claim(a, "private-agent")
        child = board.delegate(a, "private-agent", {"title": "private child",
                               "description": "private child brief", "files": ["tests"],
                               "role": "critic"}, ["workspace"])["id"]
        board.claim(c, "private-agent")
        board.progress(c, "private-agent", "private test note", kind="test", outcome="ok")
        board.submit(c, "private-agent", "private submitted result")
        board.claim(d, "private-agent")
        board.block(d, "private-agent", "private block explanation")
        board.cancel(cancelled)
        proc = self.cli("--project", "workspace", "--format", "json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        report = json.loads(proc.stdout)
        task = {t["id"]: t for t in report["open_tasks"]}
        self.assertEqual(report["workflow_state"], "work_available")
        self.assertEqual(report["ready_count"], 2)
        self.assertEqual(report["counts"],
                         {"queued": 4,"claimed": 1,"in_review": 1,"done": 0,"blocked": 1,"cancelled": 1})
        self.assertEqual(task[b]["reasons"],
                         [{"code": r["code"], "task_id": r["task_id"], "status": r["status"]}
                          for r in board.readiness(b)["reasons"]])
        self.assertIn("dependency_wait", task[b]["hints"])
        self.assertIn("scope_conflict", task[b]["hints"])
        self.assertIn("dependency_cancelled", task[f]["hints"])
        self.assertEqual(task[a]["completion_waits"], [{"code": "unfinished_child",
                         "task_id": child, "status": "queued"}])
        self.assertIn("review", task[c]["hints"])
        self.assertIn("blocked", task[d]["hints"])
        self.assertTrue(task[g]["ready"])
        self.assertNotIn(other, task)
        whole = doctor.diagnose(self.data)
        self.assertEqual(whole["total_tasks"], report["total_tasks"] + 1)
        for content in (proc.stdout.decode("utf-8"), self.cli().stdout.decode("utf-8"),
                        doctor.render(whole, "json"), doctor.render(whole, "markdown")):
            for private in ("secret label", "secret project context", "private brief", "private A",
                            "private-agent", "private/folder", "private test", "private submitted",
                            "private block explanation", "private child brief"):
                self.assertNotIn(private, content)
        # Readiness() intentionally uses a board write transaction; take another
        # baseline for the isolated doctor-only read to check physical sameness.
        before = self.file_snapshot()
        self.assertEqual(proc.stdout, self.cli("--project", "workspace", "--format", "json").stdout)
        self.assertEqual(before, self.file_snapshot())

    def test_empty_missing_invalid_or_unknown_does_not_create_or_leak(self):
        proc = self.cli("--format", "json")
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse(proc.stdout)
        self.assertFalse(self.data.exists())
        board.status()
        self.assertEqual(doctor.diagnose(self.data)["workflow_state"], "empty")
        board.context("empty", "private context", ["empty"])
        self.assertEqual(doctor.diagnose(self.data, "empty")["total_tasks"], 0)
        self.assertEqual(doctor.diagnose(self.data, "workspace")["total_tasks"], 0)
        with self.assertRaises(doctor.DoctorError):
            doctor.diagnose(self.data, "private missing project")
        unrelated = self.root / "unrelated"
        unrelated.mkdir()
        with closing(sqlite3.connect(unrelated / "board.sqlite3")) as conn, conn:
            conn.execute("CREATE TABLE private_info(x text)")
        with self.assertRaises(doctor.DoctorError):
            doctor.diagnose(unrelated)
        other = self.root / "zero"
        other.mkdir()
        (other / "board.sqlite3").write_bytes(b"")
        with self.assertRaises(ValueError):
            doctor.diagnose(other)
        fresh = self.root / "malformed"
        fresh.mkdir()
        (fresh / "board.sqlite3").write_bytes(b"private garbage")
        with self.assertRaises(ValueError):
            doctor.diagnose(fresh)

    def test_status_modes_are_snapshot_not_process_detection(self):
        a = self.create("A")
        self.assertEqual(doctor.diagnose(self.data)["workflow_state"], "work_available")
        board.claim(a, "agent")
        self.assertEqual(doctor.diagnose(self.data)["workflow_state"], "active_claims")
        board.submit(a, "agent", "result")
        self.assertEqual(doctor.diagnose(self.data)["workflow_state"], "awaiting_review")
        board.review(a, "accepted", "", actor="reviewer")
        self.assertEqual(doctor.diagnose(self.data)["workflow_state"], "settled")
        b = self.create("B")
        board.claim(b, "agent")
        board.block(b, "agent", "external condition")
        self.assertEqual(doctor.diagnose(self.data)["workflow_state"], "no_ready_work")

    def test_legacy_actual_cross_parent_cycle_detected_without_modification(self):
        a = self.create("leader A", files=["a"], role="leader")
        b = self.create("leader B", files=["b"], role="leader")
        board.claim(a, "A")
        board.claim(b, "B")
        child_a = board.delegate(a, "A", {"title": "child A", "description": "temp",
                              "files": ["b"]}, ["workspace"])["id"]
        child_b = self.create("child B", files=["a"])
        # Simulate a legacy board before cross-parent cycle prevention.
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("UPDATE tasks SET parent_id=? WHERE id=?", (b, child_b))
        before = self.file_snapshot()
        report = doctor.diagnose(self.data)
        self.assertEqual(report["workflow_state"], "circular_wait")
        self.assertEqual(report["wait_cycles"], [sorted([a, b, child_a, child_b])])
        self.assertEqual(report["ready_count"], 0)
        for t in report["open_tasks"]:
            self.assertIn("existing_cycle", t["hints"])
        self.assertEqual(before, self.file_snapshot())

    def test_prospective_cycle_reason_uses_real_core_checker(self):
        # P held 'a', user stopped P and released its lease. P delegated a
        # dependency waiter indirectly holding a scope P would conflict with.
        p = self.create("P", files=["a"], role="leader")
        q = self.create("Q", files=["b"])
        board.claim(p, "leader")
        board.claim(q, "other")
        board.delegate(p, "leader", {"title": "child", "description": "temp",
                       "files": ["c"], "depends_on": [q]}, ["workspace"])
        # Model a permitted ordinary wait plus legacy parent reference on Q's child.
        board.block(p, "leader", "stopped")
        # Q's delegate can wait for a while P is blocked; the prospective P claim
        # would create a new cycle only after its own queued child needs that wait.
        board.delegate(q, "other", {"title": "other child", "description": "temp",
                       "files": ["a"]}, ["workspace"])
        board.requeue(p)
        core = board.readiness(p)
        self.assertEqual(core["reasons"][0]["code"], "wait_cycle")
        result = next(t for t in doctor.diagnose(self.data)["open_tasks"] if t["id"] == p)
        self.assertFalse(result["ready"])
        self.assertEqual(result["reasons"], [{"code": r["code"], "status": r["status"],
                         "task_id": r["task_id"]} for r in core["reasons"]])
        self.assertIn("wait_cycle", result["hints"])

    def test_corrupt_foreign_or_missing_references_never_disclose_foreign_id(self):
        a = self.create("A")
        b = self.create("B", project="other private")
        arbitrary = "foreign private path"
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("UPDATE tasks SET depends_on=?, parent_id=? WHERE id=?",
                         (json.dumps([b, arbitrary]), b, a))
        report = doctor.diagnose(self.data, "workspace")
        rendered = doctor.render(report, "json")
        self.assertFalse(report["open_tasks"][0]["ready"])
        self.assertNotIn(b, rendered)
        self.assertNotIn(arbitrary, rendered)
        self.assertEqual({i["code"] for i in report["integrity_issues"]},
                         {"dependency_invalid", "parent_invalid"})

    def test_malformed_scope_or_task_id_fails_without_partial_output(self):
        a = self.create("A")
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("UPDATE tasks SET files='not readable' WHERE id=?", (a,))
        before = self.file_snapshot()
        result = self.cli("--format", "json")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(result.stdout)
        self.assertNotIn(b"not readable", result.stderr)
        self.assertEqual(before, self.file_snapshot())

    def test_wal_live_and_closed_refused_with_no_file_changes(self):
        a = self.create("A")
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("UPDATE tasks SET status='claimed' WHERE id=?", (a,))
            conn.commit()
            before = self.file_snapshot()
            proc = self.cli()
            self.assertNotEqual(proc.returncode, 0)
            self.assertFalse(proc.stdout)
            self.assertEqual(before, self.file_snapshot())
        before = self.file_snapshot()
        self.assertNotEqual(self.cli().returncode, 0)
        self.assertEqual(before, self.file_snapshot())

    def test_consistent_snapshot_while_rollback_writer_commits(self):
        a = self.create("A")
        b = self.create("B", deps=[a])
        board.claim(a, "worker")
        board.submit(a, "worker", "result")
        connect = sqlite3.connect
        writer = connect(self.path, timeout=10, check_same_thread=False)
        self.addCleanup(writer.close)
        start, committing, finished = threading.Event(), threading.Event(), threading.Event()
        failures, observed = [], []
        writer.set_trace_callback(lambda q: committing.set() if q == "COMMIT" else None)

        def write():
            if not start.wait(4):
                return
            try:
                writer.execute("UPDATE tasks SET status='done' WHERE id=?", (a,))
                writer.commit()
            except Exception as exc:
                failures.append(exc)
            finally:
                finished.set()

        worker = threading.Thread(target=write)
        worker.start()
        try:
            def read(*args, **kwargs):
                c = connect(*args, **kwargs)
                def trace(sql):
                    if sql.startswith("select status from tasks"):
                        start.set()
                        observed.append((committing.wait(5), finished.is_set()))
                c.set_trace_callback(trace)
                return c
            with patch.object(doctor.sqlite3, "connect", side_effect=read):
                old = doctor.diagnose(self.data)
        finally:
            start.set()
            worker.join(12)
        self.assertFalse(worker.is_alive())
        self.assertEqual(failures, [])
        self.assertEqual(observed, [(True, False)])
        self.assertEqual(old["counts"]["in_review"], 1)
        self.assertEqual(old["ready_count"], 0)
        self.assertEqual(old["workflow_state"], "awaiting_review")
        new = doctor.diagnose(self.data)
        self.assertEqual(new["counts"]["done"], 1)
        self.assertEqual(new["ready_count"], 1)

    def test_all_tasks_not_limited_to_list_page(self):
        board.status()
        ids = [str(uuid.uuid4()) for _ in range(525)]
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.executemany("INSERT INTO tasks(id,title,project,role,description,status,files,depends_on,created,updated) "
                             "VALUES(?,?,?,?,?,?,?,?,?,?)",
                             [(key, "private title", "workspace", "executor", "private text",
                               "queued", "[]", "[]", "2026-01-01", "2026-01-01") for key in ids])
        report = doctor.diagnose(self.data)
        self.assertEqual(report["total_tasks"], 525)
        self.assertEqual(report["ready_count"], 525)
        self.assertEqual(len(board.listing()["tasks"]), 500)
        self.assertEqual(len(report["open_tasks"]), 525)


if __name__ == "__main__":
    unittest.main()

"""Exercise the public handoff exporter against disposable, synthetic boards only."""
from contextlib import closing
import hashlib
import itertools
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import hq_bundle as bundle
import workboard as board

ROOT = Path(__file__).resolve().parents[1]
A = "11a11111-1111-4111-8111-111111111111"
B = "22b22222-2222-4222-8222-222222222222"
C = "33c33333-3333-4333-8333-333333333333"
PROJECT = "Лаборатория"


class BundleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # System temp roots may be aliases, e.g. /var -> /private/var on macOS.
        # Resolve our own trusted scratch root, not arbitrary exporter inputs.
        self.root = Path(tmp.name).resolve()
        self.data = self.root / "board #1"
        self.path = self.data / "board.sqlite3"
        override = patch.object(board, "DB", self.path)
        override.start()
        self.addCleanup(override.stop)
        counter = itertools.count()
        with patch.object(board.uuid, "uuid4", side_effect=[A, B, C]), patch.object(
                board, "now", side_effect=lambda: f"2026-01-01T12:00:{next(counter):02}+00:00"):
            board.context(PROJECT, "private context", [PROJECT])
            board.context("Other", "private other project context", ["Other"])
            dependencies = []
            for key, title, project in [(A, "Проверить макет", PROJECT), (B, "Печать", PROJECT),
                                        (C, "other project sensitive title", "Other")]:
                board.create({"title": title, "description": "never publish description",
                              "project": project, "files": ["private/notes.txt"],
                              "depends_on": dependencies if key == B else []}, [project])
                if key == A:
                    dependencies = [key]
            board.claim(A, "private-assignee")
            board.progress(A, "private-assignee", "Два примера прошли.", kind="test", outcome="ok")
            board.submit(A, "private-assignee", "private deliverable")
            board.review(A, "accepted", "Макет принят.", "private-reviewer")

    def cli(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "hq_bundle.py"), *map(str, args)],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              env={**os.environ, "PYTHONIOENCODING": "ascii"}, timeout=12)

    def test_public_cli_utf8_windows_pipe_and_file_are_identical(self):
        args = ["--data-dir", self.data, "--project", PROJECT, "--format", "json", "--include-details"]
        p = self.cli(*args)
        self.assertEqual(p.returncode, 0, p.stderr)
        data = json.loads(p.stdout.decode("utf-8"))
        t = data["tasks"][0]
        self.assertEqual(t["title"], "Проверить макет")
        self.assertEqual(t["recent_reviews"][0]["note"], "Макет принят.")
        self.assertEqual(t["latest_reported_evidence"]["summary"], "Два примера прошли.")
        self.assertEqual(t["latest_reported_evidence"]["source"], "agent_report")
        self.assertNotIn("private-reviewer", p.stdout.decode("utf-8"))
        self.assertFalse(p.stdout.startswith(b"\xef\xbb\xbf"))
        self.assertNotIn(b"\r\n", p.stdout)
        outfile = self.root / "Передача.json"
        q = self.cli(*args, "--output", outfile)
        self.assertEqual(q.returncode, 0, q.stderr)
        self.assertEqual(q.stdout, b"")
        self.assertEqual(outfile.read_bytes(), p.stdout)
        self.assertNotEqual(self.cli(*args, "--output", outfile).returncode, 0)
        self.assertEqual(outfile.read_bytes(), p.stdout)
        self.assertNotEqual(self.cli(*args, "--output", self.data / "bad.json").returncode, 0)
        self.assertFalse((self.data / "bad.json").exists())

    def test_minimal_snapshot_hides_narratives_and_is_repeatable(self):
        before = (hashlib.sha256(self.path.read_bytes()).digest(), self.path.stat().st_mtime_ns,
                  set(self.data.iterdir()))
        expected = bundle.read_bundle(self.data, PROJECT)
        self.assertEqual(expected, bundle.read_bundle(self.data, PROJECT, [B, A, A]) |
                         {"scope": "whole_project"})
        self.assertEqual([t["id"] for t in expected["tasks"]], [A, B])
        t1, t2 = expected["tasks"]
        self.assertEqual(t1["status"], "done")
        self.assertEqual(t1["recent_reviews"][0]["decision"], "accepted")
        self.assertEqual(t1["latest_reported_evidence"]["outcome"], "ok")
        self.assertEqual(t2["depends_on_selected"], [A])
        for fmt in ("json", "markdown"):
            out = bundle.render(expected, fmt)
            self.assertEqual(out, bundle.render(bundle.read_bundle(self.data, PROJECT), fmt))
            for withheld in ("private", "Два примера", "Макет принят", "Проверить макет", C,
                             "private/notes.txt"):
                self.assertNotIn(withheld, out)
        self.assertEqual(before, (hashlib.sha256(self.path.read_bytes()).digest(),
                                  self.path.stat().st_mtime_ns, set(self.data.iterdir())))

    def test_selection_does_not_follow_hidden_edges(self):
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("UPDATE tasks SET parent_id=? WHERE id=?", (A, B))
        t = bundle.read_bundle(self.data, PROJECT, [B], details=True)["tasks"][0]
        self.assertEqual(t["depends_on_selected"], [])
        self.assertEqual(t["dependencies_outside_selection"], 1)
        self.assertTrue(t["parent_outside_selection"])
        self.assertIsNone(t["selected_parent"])
        self.assertNotIn(A, json.dumps(t))
        for keys in ([C], [B, C]):
            with self.assertRaises(bundle.BundleError):
                bundle.read_bundle(self.data, PROJECT, keys)
        self.assertNotIn("other project sensitive title",
                         bundle.render(bundle.read_bundle(self.data, PROJECT, details=True), "json"))

    def test_missing_empty_malformed_and_unknown_board_or_project(self):
        for path, payload in [(self.root / "missing", None), (self.root / "zero", b""),
                              (self.root / "bad", b"not a sqlite database")]:
            if payload is not None:
                path.mkdir()
                (path / "board.sqlite3").write_bytes(payload)
            p = self.cli("--data-dir", path, "--project", PROJECT)
            self.assertNotEqual(p.returncode, 0)
            self.assertEqual(p.stdout, b"")
            if payload is None:
                self.assertFalse(path.exists())
            else:
                self.assertEqual((path / "board.sqlite3").read_bytes(), payload)
        bad = self.root / "unrelated"
        bad.mkdir()
        with closing(sqlite3.connect(bad / "board.sqlite3")) as conn, conn:
            conn.execute("CREATE TABLE private_data(val TEXT)")
        self.assertRaises(bundle.BundleError, bundle.read_bundle, bad, PROJECT)
        self.assertRaises(bundle.BundleError, bundle.read_bundle, self.data, "Unknown")
        board.context("Empty", "private", ["Empty"])
        for project in ("Empty", "workspace"):
            self.assertEqual(bundle.read_bundle(self.data, project)["tasks"], [])
        self.assertNotEqual(self.cli("--project", PROJECT).returncode, 0)
        self.assertNotEqual(self.cli("--data-dir", self.data).returncode, 0)

    def test_malformed_metadata_and_network_shapes_fail_before_output(self):
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("UPDATE tasks SET depends_on='not json' WHERE id=?", (A,))
        p = self.cli("--data-dir", self.data, "--project", PROJECT)
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(p.stdout, b"")
        for value in (r"\\host\board", "//host/path", "file://server/path"):
            self.assertRaises(bundle.BundleError, bundle.db_path, value)

    def test_explicit_symlink_input_and_output_remain_refused(self):
        alias = self.root / "board-alias"
        target = self.root / "output-real"
        target.mkdir()
        output_alias = self.root / "output-alias"
        try:
            alias.symlink_to(self.data, target_is_directory=True)
            output_alias.symlink_to(target, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("Local symbolic links unavailable")
        before = self.path.read_bytes()
        with self.assertRaisesRegex(bundle.BundleError, "symlinks or junctions"):
            bundle.read_bundle(alias, PROJECT)
        result = self.cli("--data-dir", self.data, "--project", PROJECT,
                          "--output", output_alias / "handoff.json")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, b"")
        self.assertEqual(list(target.iterdir()), [])
        self.assertEqual(self.path.read_bytes(), before)

    def test_details_are_literal_and_terminal_controls_removed(self):
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("UPDATE tasks SET title=? WHERE id=?", ("<script>\n# heading\x1b[2J", B))
        out = bundle.render(bundle.read_bundle(self.data, PROJECT, [B], True), "markdown")
        self.assertIn("    <script>\n    # heading", out)
        self.assertNotIn("\x1b", out)

    def test_evicted_notes_never_turn_prose_into_verified_outcomes(self):
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("UPDATE tasks SET notes='[]' WHERE id=?", (A,))
        ev = bundle.read_bundle(self.data, PROJECT, [A])["tasks"][0]["latest_reported_evidence"]
        self.assertEqual(ev["kind"], "test")
        self.assertIsNone(ev["outcome"])

    def test_empty_wal_does_not_create_sidecars(self):
        with sqlite3.connect(self.path) as writer:
            writer.execute("PRAGMA journal_mode=WAL")
        writer.close()
        before = set(self.data.iterdir())
        self.assertRaises(bundle.BundleError, bundle.read_bundle, self.data, PROJECT)
        self.assertEqual(before, set(self.data.iterdir()))

    def test_live_wal_is_refused_before_any_sqlite_connection(self):
        with closing(sqlite3.connect(self.path)) as writer, writer:
            writer.execute("PRAGMA journal_mode=WAL")
            writer.execute("UPDATE tasks SET status='in_review' WHERE id=?", (B,))
            writer.commit()
            before = {p.name: p.read_bytes() for p in self.data.iterdir()}
            self.assertTrue({"board.sqlite3-wal", "board.sqlite3-shm"} <= set(before))
            with patch.object(bundle.sqlite3, "connect") as connect:
                self.assertRaises(bundle.BundleError, bundle.read_bundle, self.data, PROJECT)
                connect.assert_not_called()
            self.assertEqual(before, {p.name: p.read_bytes() for p in self.data.iterdir()})

    def test_real_two_connection_snapshot_during_concurrent_commit(self):
        # A normal rollback writer changes the second task and attempts to
        # commit between the reader's SELECTs. SQLite postpones that commit
        # until the reader closes its consistent snapshot.
        connect = sqlite3.connect
        writer = connect(self.path, timeout=10, check_same_thread=False)
        self.addCleanup(writer.close)
        self.assertEqual(writer.execute("PRAGMA journal_mode").fetchone()[0], "delete")
        writer.execute("UPDATE tasks SET status='in_review' WHERE id=?", (B,))
        writer.commit()
        switch, committed, commit_started = threading.Event(), threading.Event(), threading.Event()
        failures, observed = [], []
        writer.set_trace_callback(lambda sql: commit_started.set() if sql == "COMMIT" else None)

        def write():
            if not switch.wait(5):
                return
            try:
                writer.execute("UPDATE tasks SET status='done' WHERE id=?", (B,))
                writer.execute("INSERT INTO events(time,task_id,action,actor,detail) VALUES(?,?,?,?,?)",
                               ("2026-01-02", B, "accepted", "reviewer", "Second revision"))
                writer.commit()
            except Exception as exc:
                failures.append(exc)
            finally:
                committed.set()

        worker = threading.Thread(target=write)
        worker.start()
        try:
            def read_connection(*args, **kw):
                conn = connect(*args, **kw)

                def callback(sql):
                    if sql.startswith("SELECT e.task_id"):
                        switch.set()
                        observed.append((commit_started.wait(5), committed.is_set()))

                conn.set_trace_callback(callback)
                return conn
            with patch.object(bundle.sqlite3, "connect", side_effect=read_connection):
                first = bundle.read_bundle(self.data, PROJECT, [B])["tasks"][0]
        finally:
            switch.set()
            worker.join(12)
        self.assertFalse(worker.is_alive())
        self.assertEqual(observed, [(True, False)])
        self.assertTrue(committed.is_set())
        self.assertEqual(failures, [])
        self.assertEqual((first["status"], first["recent_reviews"]), ("in_review", []))
        second = bundle.read_bundle(self.data, PROJECT, [B])["tasks"][0]
        self.assertEqual((second["status"], second["recent_reviews"][0]["decision"]), ("done", "accepted"))

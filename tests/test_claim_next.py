"""Isolated v0.2 readiness, queue concurrency and request-decoder regressions."""
from concurrent.futures import ThreadPoolExecutor
import http.client
import json
import os
from pathlib import Path
import queue
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

import workboard as board


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "hq.py"
PROJECTS = ["alpha", "beta"]


class QueueTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / "test.sqlite3"
        patcher = patch.object(board, "DB", self.db)
        patcher.start()
        self.addCleanup(patcher.stop)

    def new(self, title, *, project="alpha", role="executor", files=None, deps=None):
        return board.create({"title": title, "description": "Synthetic test",
                             "project": project, "role": role,
                             "files": files or [], "depends_on": deps or []}, PROJECTS)

    def claim(self, task, label):
        return board.claim(task["id"], label)

    def finish(self, task, label):
        board.submit(task["id"], label, "Complete")
        board.review(task["id"], "accepted", "", "second-reviewer")

    def test_multiple_readiness_blockers_and_lease_in_review(self):
        dep = self.new("dependency")
        self.claim(dep, "dep-worker")
        held = self.new("reservation", files=["Src/API"])
        self.claim(held, "file-worker")
        waiting = self.new("wait", files=["src", "docs"], deps=[dep["id"]])
        expected = {"task_id": waiting["id"], "ready": False, "reasons": [
            {"code": "dependency_not_done", "task_id": dep["id"], "status": "claimed"},
            {"code": "scope_conflict", "task_id": held["id"], "status": "claimed",
             "scopes": ["src"]},
        ]}
        self.assertEqual(board.readiness(waiting["id"]), expected)
        listing = board.listing(include_status=True)
        self.assertEqual(next(t for t in listing["tasks"] if t["id"] == waiting["id"])["readiness"], expected)
        self.assertEqual(board.claim_next(project="alpha"), {"task": None, "reason": "no_ready_task"})
        with self.assertRaises(ValueError):
            self.claim(waiting, "worker")
        board.submit(held["id"], "file-worker", "Result")
        expected["reasons"][1]["status"] = "in_review"
        self.assertEqual(board.readiness(waiting["id"]), expected)
        self.finish(dep, "dep-worker")
        self.assertEqual(board.readiness(waiting["id"])["reasons"], expected["reasons"][1:])
        board.review(held["id"], "accepted", "", "third-reviewer")
        self.assertTrue(board.readiness(waiting["id"])["ready"])
        claimed = board.claim_next(project="alpha")
        self.assertEqual((claimed["task"]["id"], claimed["task"]["assignee"]),
                         (waiting["id"], "operator"))
        self.assertEqual(board.readiness(waiting["id"])["reasons"],
                         [{"code": "status_not_queued", "status": "claimed"}])

    def test_fifo_tiebreak_skip_filters_and_cancelled_dependency(self):
        prerequisite = self.new("prerequisite")
        board.cancel(prerequisite["id"])
        blocked = self.new("blocked", deps=[prerequisite["id"]], role="reviewer")
        first = self.new("first", role="reviewer")
        second = self.new("second", role="reviewer")
        oldest_other = self.new("other project", project="beta", role="reviewer")
        oldest_role = self.new("other role")
        with board.tx() as c:
            c.execute("update tasks set created='2020-01-02T00:00:00+00:00'")
            for task in (blocked, oldest_other, oldest_role):
                c.execute("update tasks set created='2020-01-01T00:00:00+00:00' where id=?",
                          (task["id"],))
        self.assertEqual(board.readiness(blocked["id"])["reasons"],
                         [{"code": "dependency_not_done", "task_id": prerequisite["id"],
                           "status": "cancelled"}])
        picked = [board.claim_next("r1", project="alpha", role="reviewer"),
                  board.claim_next("r2", project="alpha", role="reviewer")]
        self.assertEqual([p["task"]["id"] for p in picked], sorted([first["id"], second["id"]]))
        self.assertTrue(all(p["reason"] is None for p in picked))
        self.assertIsNone(board.claim_next(project="alpha", role="reviewer")["task"])
        self.assertEqual(board.claim_next(project="beta")["task"]["id"], oldest_other["id"])
        self.assertEqual(board.claim_next(role="executor")["task"]["id"], oldest_role["id"])
        self.assertIsNone(board.claim_next(project="unknown")["task"])

    def test_leases_are_project_specific_and_released_when_blocked(self):
        held = self.new("alpha-reserve", files=["src"])
        same = self.new("same project", files=["SRC/main.py"])
        other = self.new("other project", project="beta", files=["src/main.py"])
        self.claim(held, "worker")
        self.assertEqual(board.claim_next(project="beta")["task"]["id"], other["id"])
        self.assertFalse(board.readiness(same["id"])["ready"])
        board.block(held["id"], "worker", "Temporarily stopped")
        self.assertEqual(board.claim_next(project="alpha")["task"]["id"], same["id"])
        board.requeue(held["id"])
        self.assertFalse(board.readiness(held["id"])["ready"])

    def test_no_mutation_for_empty_or_invalid_filter(self):
        before = board.listing(include_status=True)
        for filters in ({"agent": None}, {"agent": "  "}, {"agent": 123},
                        {"role": []}, {"role": "anything"}, {"project": True},
                        {"project": " "}, {"project": "x" * 121}):
            with self.subTest(filters=filters), self.assertRaises(ValueError):
                board.claim_next(**filters)
        self.assertEqual(board.claim_next(), {"task": None, "reason": "no_ready_task"})
        self.assertEqual(board.listing(include_status=True), before)

    def test_search_not_limited_to_recent_list(self):
        hidden = self.new("oldest eligible")
        dependency = self.new("held prerequisite")
        self.claim(dependency, "worker")
        with board.tx() as c:
            c.execute("update tasks set created='2001-01-01T00:00:00+00:00' where id=?",
                      (hidden["id"],))
            for i in range(501):
                board._create(c, {"project": "alpha", "title": f"blocked {i}",
                                  "description": "Example", "depends_on": [dependency["id"]]},
                              PROJECTS)
        snapshot = board.listing(include_status=True)
        self.assertEqual(snapshot["status"]["total"], 503)
        self.assertEqual(len(snapshot["tasks"]), 500)
        self.assertNotIn(hidden["id"], [task["id"] for task in snapshot["tasks"]])
        self.assertEqual(board.claim_next()["task"]["id"], hidden["id"])

    def test_simultaneous_claims_respect_unique_tasks_and_overlapping_scopes(self):
        scoped = [self.new(f"same file {i}", files=["src", "config/file.ini"]) for i in range(4)]
        distinct = [self.new(f"distinct {i}", files=[f"docs/section-{i}"]) for i in range(3)]
        barrier = threading.Barrier(8)
        def race(i):
            barrier.wait(timeout=10)
            return board.claim_next(f"worker-{i}")
        with ThreadPoolExecutor(max_workers=8) as pool:
            outputs = list(pool.map(race, range(8)))
        results = [r["task"] for r in outputs if r["task"]]
        claimed = {r["id"] for r in results}
        self.assertEqual(len(results), 4)
        self.assertEqual(len(claimed), 4)
        self.assertEqual(len(claimed & {t["id"] for t in scoped}), 1)
        self.assertTrue({t["id"] for t in distinct} <= claimed)
        self.assertEqual(board.status()["tasks"]["claimed"], 4)

    def test_missing_dependency_fails_closed_without_repair(self):
        task = self.new("Legacy task")
        with board.tx() as c:
            c.execute("update tasks set depends_on=? where id=?",
                      (json.dumps(["missing-id"]), task["id"]))
        before = board.listing(include_status=True)
        self.assertEqual(board.readiness(task["id"])["reasons"],
                         [{"code": "dependency_not_done", "task_id": "missing-id",
                           "status": None}])
        self.assertEqual(board.claim_next()["reason"], "no_ready_task")
        with self.assertRaises(ValueError):
            self.claim(task, "worker")
        self.assertEqual(board.listing(include_status=True), before)

    def test_invalid_windows_scope_labels(self):
        for file in ("src/a\u0000b", "src/a\nother", "src/a\x7fb", "src/a<b", "src/a>b",
                     'src/a"b', "src/a|b", "src/NUL.txt", "CON", "src/aux/a", "src/prn",
                     "src/Com1.json", "COM¹/file", "src/LPT9", "src/CONOUT$/file"):
            with self.subTest(file=file), self.assertRaises(ValueError):
                self.new("bad scope", files=[file])
        self.assertEqual(self.new("valid scope", files=["src/console.txt"])["files"],
                         ["src/console.txt"])


class EntryPoints(unittest.TestCase):
    """Real subprocesses share only the explicit one-off test board."""
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / "board"
        self.env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
        self.env.pop("PYTHONHOME", None)
        self.env.pop("PYTHONPATH", None)
        for key in ("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "XDG_DATA_HOME",
                    "JARVIS_HQ_DATA_DIR"):
            self.env[key] = str(self.root / "redirected" / key)

    def command(self, *args):
        return [sys.executable, str(CLI), "--data-dir", str(self.db), *args]

    def cli(self, *args, ok=True):
        result = subprocess.run(self.command(*args), cwd=self.root, env=self.env,
                                capture_output=True, timeout=15, encoding="utf-8")
        if ok:
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)
        self.assertNotEqual(result.returncode, 0)
        return result.stderr

    def start(self):
        p = subprocess.Popen(self.command("serve", "--port", "0"), cwd=self.root,
                             env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             encoding="utf-8")
        def close():
            if p.poll() is None:
                p.terminate()
            try:
                p.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()
                p.communicate(timeout=3)
        self.addCleanup(close)
        lines = queue.Queue()
        threading.Thread(target=lambda: lines.put(p.stdout.readline()), daemon=True).start()
        try:
            parts = urlsplit(lines.get(timeout=10).strip())
        except queue.Empty:
            self.fail("Isolated server did not announce its address")
        self.assertEqual(parts.hostname, "127.0.0.1")
        self.assertGreater(parts.port, 0)
        self.port = parts.port
        self.origin = f"http://127.0.0.1:{self.port}"

    def req(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            resp = conn.getresponse()
            return resp.status, json.loads(resp.read())
        finally:
            conn.close()

    def action(self, payload, headers=None):
        return self.req("POST", "/api/action", json.dumps(payload), headers or self.headers)

    def test_cli_concurrency_multiple_procs(self):
        tasks = [self.cli("create", "--title", f"Task {i}", "--description", "Example")
                 for i in range(2)]
        procs = []
        try:
            for i in range(6):
                procs.append(subprocess.Popen(self.command("claim-next", "--agent", f"worker-{i}"),
                                              cwd=self.root, env=self.env, stdout=subprocess.PIPE,
                                              stderr=subprocess.PIPE, encoding="utf-8"))
            outputs = []
            for proc in procs:
                out, err = proc.communicate(timeout=15)
                self.assertEqual(proc.returncode, 0, err)
                outputs.append(json.loads(out))
        finally:
            for proc in procs:
                if proc.poll() is None:
                    proc.kill()
                    proc.communicate(timeout=5)
        selected = [r["task"] for r in outputs if r["task"]]
        self.assertEqual({t["id"] for t in selected}, {t["id"] for t in tasks})
        self.assertEqual(len(selected), 2)
        self.assertEqual(sum(r["reason"] == "no_ready_task" for r in outputs), 4)
        self.assertFalse((self.root / "redirected").exists())

    def test_http_and_cli_shared_claim_and_readiness_contract(self):
        task = self.cli("create", "--title", "Review", "--description", "Synthetic",
                        "--role", "reviewer")
        self.assertTrue(self.cli("readiness", task["id"])["ready"])
        self.start()
        _, current = self.req("GET", "/api/state")
        self.headers = {"Origin": self.origin, "X-HQ-CSRF": current["csrf"],
                        "Content-Type": "application/json"}
        self.assertTrue(current["tasks"][0]["readiness"]["ready"])
        request = {"action": "claim-next", "role": "reviewer", "project": "workspace",
                   "agent": "ui-worker"}
        self.assertEqual(self.req("POST", "/api/action", json.dumps(request),
                                  {"Content-Type": "application/json"})[0], 403)
        for bad in ({"agent": None}, {"role": 12}, {"project": ""}):
            self.assertEqual(self.action({**request, **bad})[0], 400)
        code, result = self.action(request)
        self.assertEqual(code, 200)
        self.assertEqual(result["task"]["id"], task["id"])
        self.assertEqual(result["task"]["assignee"], "ui-worker")
        self.assertIsNone(result["reason"])
        code, explained = self.action({"action": "readiness", "id": task["id"]})
        self.assertEqual(code, 200)
        self.assertEqual(explained, self.cli("readiness", task["id"]))
        self.assertEqual(self.action(request), (200, {"task": None, "reason": "no_ready_task"}))
        _, current = self.req("GET", "/api/state")
        self.assertEqual(current["status"]["tasks"]["claimed"], 1)
        self.assertEqual(current["tasks"][0]["readiness"], explained)

    def test_http_cli_race_single_task(self):
        task = self.cli("create", "--title", "Race", "--description", "Synthetic")
        self.start()
        _, current = self.req("GET", "/api/state")
        self.headers = {"Origin": self.origin, "X-HQ-CSRF": current["csrf"],
                        "Content-Type": "application/json"}
        barrier = threading.Barrier(2)
        def via_cli():
            barrier.wait(timeout=5)
            return self.cli("claim-next", "--agent", "terminal-worker")
        def via_http():
            barrier.wait(timeout=5)
            code, result = self.action({"action": "claim-next", "agent": "browser-worker"})
            self.assertEqual(code, 200)
            return result
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(via_cli), pool.submit(via_http)]
            results = [future.result(timeout=20) for future in futures]
        assigned = [result["task"] for result in results if result["task"]]
        self.assertEqual(len(assigned), 1)
        self.assertEqual(assigned[0]["id"], task["id"])
        self.assertEqual(sum(r["reason"] == "no_ready_task" for r in results), 1)
        _, current = self.req("GET", "/api/state")
        self.assertEqual(current["status"]["tasks"]["claimed"], 1)
        self.assertEqual(sum(e["action"] == "claimed" for e in current["events"]), 1)

    def test_http_snapshot_matches_counts_while_board_is_written(self):
        self.start()
        _, current = self.req("GET", "/api/state")
        self.headers = {"Origin": self.origin, "X-HQ-CSRF": current["csrf"],
                        "Content-Type": "application/json"}
        barrier = threading.Barrier(2)
        def write():
            barrier.wait(timeout=5)
            for i in range(16):
                code, _ = self.action({"action": "create", "title": f"Example {i}",
                                       "description": "Synthetic", "project": "workspace"})
                self.assertEqual(code, 200)
        def read():
            barrier.wait(timeout=5)
            for _ in range(16):
                code, current = self.req("GET", "/api/state")
                self.assertEqual(code, 200)
                self.assertEqual(current["status"]["total"], len(current["tasks"]))
                self.assertEqual(current["status"]["tasks"]["queued"], len(current["tasks"]))
                self.assertTrue(all(t["readiness"]["ready"] for t in current["tasks"]))
        with ThreadPoolExecutor(max_workers=2) as pool:
            writers = [pool.submit(write), pool.submit(read)]
            for future in writers:
                future.result(timeout=30)
        self.assertEqual(self.cli("list")["status"]["total"], 16)

    def raw_post(self, headers, body):
        """Use a write-half-close to make short request lengths observable."""
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
            first = ["POST /api/action HTTP/1.1", f"Host: 127.0.0.1:{self.port}",
                     f"Origin: {self.origin}", f"X-HQ-CSRF: {self.headers['X-HQ-CSRF']}",
                     "Connection: close"]
            wire = ("\r\n".join(first + list(headers) + ["", ""])).encode("ascii") + body
            sock.sendall(wire)
            sock.shutdown(socket.SHUT_WR)
            response = http.client.HTTPResponse(sock)
            response.begin()
            status = response.status
            response.read()
            response.close()
            return status

    def test_http_strict_decoder_never_mutates_on_ambiguous_or_short_request(self):
        self.start()
        _, current = self.req("GET", "/api/state")
        self.headers = {"Origin": self.origin, "X-HQ-CSRF": current["csrf"],
                        "Content-Type": "application/json"}
        good = b'{"action":"create","title":"A","project":"workspace","description":"Demo"}'
        for payload in (
            b'{"action":"nonsense","action":"create","title":"A","project":"workspace","description":"Demo"}',
            good[:-1] + b',"unused":{"x":1,"x":2}}',
            good[:-1] + b',"unused":NaN}',
            good[:-1] + b',"unused":Infinity}',
            good[:-1] + b',"unused":-Infinity}',
            good[:-1] + b',"unused":1e999}',
        ):
            with self.subTest(payload=payload):
                self.assertEqual(self.raw_post(["Content-Type: application/json",
                    f"Content-Length: {len(payload)}"], payload), 400)
        self.assertEqual(self.raw_post(["Content-Type: application/json",
            f"Content-Length: {len(good) + 5}"], good), 400)
        self.assertEqual(self.raw_post(["Content-Type: application/json",
            "Content-Type: application/json", f"Content-Length: {len(good)}"], good), 415)
        self.assertEqual(self.raw_post(["Content-Type: application/json",
            "Transfer-Encoding:", f"Content-Length: {len(good)}"], good), 400)
        self.assertEqual(self.raw_post(["Content-Type: application/json",
            f"Content-Length: {len(good)}", f"Content-Length: {len(good)}"], good), 400)
        self.assertEqual(self.cli("list")["status"]["total"], 0)
        self.assertEqual(self.raw_post(["Content-Type: application/json",
            f"Content-Length: {len(good)}"], good), 200)
        self.assertEqual(self.cli("list")["status"]["total"], 1)


if __name__ == "__main__":
    unittest.main()

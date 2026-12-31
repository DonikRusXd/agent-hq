"""Independent regression checks for the standalone board, entirely synthetic.

Every live HTTP request targets a freshly launched local test server. No model,
host application's process, production board, workspace file, or account is used.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import http.client
import json
import os
from pathlib import Path
import queue
import re
import socket
import sqlite3
import uuid
import subprocess
import sys
import tempfile
import threading
import unittest
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "hq.py"


class Sandbox(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="hq-qa-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.data = self.root / "board"
        self.env = dict(os.environ)
        for key in ("HOME", "USERPROFILE", "LOCALAPPDATA", "XDG_DATA_HOME",
                    "APPDATA", "TEMP", "TMP"):
            profile = self.root / key
            profile.mkdir(exist_ok=True)
            self.env[key] = str(profile)
        self.env.pop("PYTHONPATH", None)
        self.env.pop("PYTHONHOME", None)
        self.env.update(JARVIS_HQ_DATA_DIR=str(self.root / "unused"),
                        PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
        self.cmd = [sys.executable, "-B", str(CLI), "--data-dir", str(self.data)]
        self.flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    def cli(self, *args, ok=True):
        proc = subprocess.run(self.cmd + list(args), env=self.env, cwd=self.root,
                              stdin=subprocess.DEVNULL, capture_output=True,
                              encoding="utf-8", timeout=20, creationflags=self.flags)
        if ok:
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return json.loads(proc.stdout)
        self.assertNotEqual(proc.returncode, 0)
        return proc

    def start(self):
        cmd = self.cmd + ["serve", "--port", "0"]
        cmd.insert(1, "-u")
        proc = subprocess.Popen(cmd,
                                env=self.env, cwd=self.root,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, encoding="utf-8",
                                creationflags=self.flags)
        def close():
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate(timeout=5)
        self.addCleanup(close)
        # Bound startup wait even if a regression prevents the server printing a URL.
        lines = queue.Queue()
        thread = threading.Thread(target=lambda: lines.put(proc.stdout.readline()),
                                  daemon=True)
        thread.start()
        try:
            line = lines.get(timeout=10).strip()
        except queue.Empty:
            line = ""
        if not line:
            # Reap this synthetic server before reading its diagnostics.
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3)
            thread.join(3)
            self.fail(f"Synthetic local server did not announce its address (exit {proc.returncode}): "
                      f"{proc.stderr.read()[-2000:]}")
        url = urlsplit(line)
        self.assertEqual(url.hostname, "127.0.0.1")
        self.assertGreater(url.port, 0)
        self.port = url.port
        self.host = f"127.0.0.1:{self.port}"
        self.origin = "http://" + self.host
        self.csrf = self.state()["csrf"]
        return close

    def request(self, method="GET", path="/api/state", body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=8)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            response = conn.getresponse()
            return response.status, response.read(), dict(response.getheaders())
        finally:
            conn.close()

    def framed(self, headers, body, *, declared=None, close_write=False):
        """Protocol contract check on our test server (including repeated headers)."""
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=8)
        try:
            conn.putrequest("POST", "/api/action", skip_host=True)
            for name, value in headers:
                conn.putheader(name, value)
            conn.putheader("Content-Length", str(len(body) if declared is None else declared))
            conn.endheaders(body)
            if close_write:
                conn.sock.shutdown(socket.SHUT_WR)
            response = conn.getresponse()
            return response.status, response.read()
        finally:
            conn.close()

    def write_headers(self, csrf=None):
        return {
            "Host": self.host,
            "Origin": self.origin,
            "X-HQ-CSRF": self.csrf if csrf is None else csrf,
            "Content-Type": "application/json",
        }

    def state(self):
        code, body, _ = self.request()
        self.assertEqual(code, 200, body)
        return json.loads(body)

    def action(self, payload, *, csrf=None, expected=200):
        body = json.dumps(payload).encode("utf-8")
        status, raw, _ = self.request("POST", "/api/action", body, self.write_headers(csrf))
        self.assertEqual(status, expected, raw)
        return json.loads(raw)

    def create(self, title, files=(), *, project="workspace", role="executor", deps=()):
        return self.action({"action":"create", "project":project, "title":title,
                            "description":"Fictional QA brief", "role":role,
                            "files":list(files), "depends_on":list(deps)})

    @staticmethod
    def create_body(title="Fictional card"):
        return json.dumps({"action":"create", "project":"workspace", "title":title,
                           "description":"Synthetic request"}).encode("utf-8")

    def assert_no_tasks(self):
        board = self.state()
        self.assertEqual(board["status"]["total"], 0)
        self.assertEqual(board["tasks"], [])
        self.assertEqual(board["events"], [])


class ProtocolRegression(Sandbox):
    def test_duplicate_authentication_headers_fail_closed(self):
        self.start()
        body = self.create_body()
        valid = list(self.write_headers().items())
        for name in ("Host", "Origin", "X-HQ-CSRF"):
            with self.subTest(header=name):
                status, _ = self.framed(valid + [(name, self.write_headers()[name])], body)
                self.assertEqual(status, 403)
        self.assert_no_tasks()
        self.assertEqual(self.action({"action":"create","project":"workspace",
                                      "title":"Valid card","description":"Safe request"})["status"],
                         "queued")

    def test_duplicate_content_type_is_ambiguous(self):
        self.start()
        headers = list(self.write_headers().items()) + [("Content-Type", "text/plain")]
        status, _ = self.framed(headers, self.create_body())
        self.assertIn(status, (400, 415))
        self.assert_no_tasks()

    def test_invalid_transfer_framing_is_denied(self):
        self.start()
        headers = list(self.write_headers().items())
        raw = self.create_body()
        for extra in (("Content-Length", str(len(raw))), ("Transfer-Encoding", "")):
            with self.subTest(header=extra[0]):
                code, _ = self.framed(headers + [extra], raw)
                self.assertEqual(code,400)
        self.assert_no_tasks()

    def test_short_body_with_complete_json_never_applies_operation(self):
        self.start()
        body = self.create_body()
        status, _ = self.framed(list(self.write_headers().items()), body,
                                declared=len(body)+1, close_write=True)
        self.assertEqual(status, 400)
        self.assert_no_tasks()

    def test_duplicate_json_keys_and_nonfinite_values_are_rejected(self):
        self.start()
        # These are ambiguous/malformed ordinary objects, not execution payloads.
        cases = [
            b'{"action":"create","project":"workspace","title":"One","title":"Two","description":"Synthetic"}',
            b'{"action":"create","project":"workspace","title":"One","description":"Synthetic","extra":NaN}',
            b'{"action":"create","project":"workspace","title":"One","description":"Synthetic","extra":{"n":Infinity}}',
            b'{"action":"create","project":"workspace","title":"One","description":"Synthetic","extra":{"n":1e400}}',
            b'{"action":"create","project":"workspace","title":"One","description":"Synthetic","extra":{"one":1,"one":2}}',
        ]
        for raw in cases:
            with self.subTest(case=cases.index(raw)):
                status, _, _ = self.request("POST", "/api/action", raw, self.write_headers())
                self.assertEqual(status, 400)
        self.assert_no_tasks()

    def test_malformed_unicode_does_not_persist_or_crash(self):
        self.start()
        for raw in (
            br'{"action":"create","project":"workspace","title":"\ud800","description":"Synthetic"}',
            b'{"action":"create","project":"workspace","title":"\xff","description":"Synthetic"}',
        ):
            with self.subTest(case=raw):
                code, _, _ = self.request("POST", "/api/action", raw, self.write_headers())
                self.assertEqual(code, 400)
        self.assert_no_tasks()
        title = "Fictional café · 仕事 · Тест · 🙂"
        self.assertEqual(self.create(title)["title"], title)

    def test_only_documented_static_assets_and_manual_actions(self):
        self.start()
        for name in ("/hq.py","/workboard.py","/tests/test_app.py","/board.sqlite3",
                     "/README.md","/.git/config","/web/index.html"):
            with self.subTest(path=name):
                self.assertEqual(self.request(path=name)[0],404)
        code, raw, headers = self.request(path="/")
        self.assertEqual(code, 200)
        self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        self.assertEqual(headers["Cache-Control"],"no-store")
        title = 'Alpha <b>beta</b> & "copyright"'
        task = self.create(title)
        self.assertEqual(self.action({"action":"handoff","id":task["id"]})["mode"],"manual")
        self.assertEqual(self.request(path="/")[1],raw)
        self.action({"action":"launch","id":task["id"]},expected=400)
        self.assertEqual(self.cli("handoff",task["id"])["task"]["title"],title)

    def test_browser_uses_text_dom_and_no_external_scripts(self):
        js=(ROOT/"web"/"app.js").read_text(encoding="utf-8")
        html=(ROOT/"web"/"index.html").read_text(encoding="utf-8")
        self.assertIn("textContent",js)
        self.assertNotRegex(js,r"\.(?:innerHTML|outerHTML)\s*=|\b(?:insertAdjacentHTML|document\.write|eval)\s*\(")
        self.assertNotRegex(html,r"(?i)<script\b[^>]*\bsrc\s*=\s*['\"](?:https?:)?//")
        self.assertNotRegex(js,r"(?i)fetch\s*\(\s*['\"](?:https?:)?//")


class PersistenceRegression(Sandbox):
    def test_restart_preserves_task_history_lease_and_rotates_csrf(self):
        stop = self.start()
        self.action({"action":"project","name":"fictional","summary":"Permanent local brief"})
        title = "Étiquette · Заметка · 作業"
        first = self.create(title,["Src/Label"],project="fictional")
        competing = self.create("Second row",["src/label/detail.txt"],project="fictional")
        self.action({"action":"claim","id":first["id"],"agent":"worker"})
        self.action({"action":"report","id":first["id"],"agent":"worker","text":"Synthetic note"})
        old_csrf = self.csrf
        packet = self.action({"action":"handoff","id":first["id"]})
        stop()
        self.start()
        self.assertNotEqual(old_csrf, self.csrf)
        self.action({"action":"claim","id":competing["id"],"agent":"other"},csrf=old_csrf,expected=403)
        # An HTTP restart must not lose a lease or notes.
        self.assertEqual(self.action({"action":"handoff","id":first["id"]}),packet)
        self.action({"action":"claim","id":competing["id"],"agent":"other"},expected=400)
        self.action({"action":"submit","id":first["id"],"agent":"worker","text":"Synthetic result"})
        self.action({"action":"review","id":first["id"],"actor":"critic","decision":"accepted"})
        self.assertEqual(self.action({"action":"claim","id":competing["id"],"agent":"other"})["status"],"claimed")
        self.assertFalse((self.root/"unused").exists())
        self.assertFalse((self.root/"Src").exists())

    def test_concurrent_cli_claims_across_processes_preserve_single_scope(self):
        first=self.cli("create","--title","A","--description","Synthetic","--file","SRC/part")
        second=self.cli("create","--title","B","--description","Synthetic","--file","src/Part/item")
        def claim(item):
            proc=subprocess.run(self.cmd+["claim",item["id"],"--agent",item["title"]],
                                cwd=self.root,env=self.env,stdin=subprocess.DEVNULL,
                                capture_output=True,timeout=20,creationflags=self.flags)
            return proc.returncode
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(claim,(first,second)))
        self.assertEqual(sorted(results),[0,1])
        self.assertEqual(self.cli("list")["status"]["tasks"]["claimed"],1)

    def test_file_scope_aliases_and_escape_are_inert(self):
        self.start()
        first=self.create("A",["Src\\Part","src/part","SRC//part"])
        self.assertEqual(first["files"],["src/part"])
        for scope in ("../synthetic","/synthetic","X:/synthetic","src/../synthetic","name:stream","a*"):
            self.action({"action":"create","project":"workspace","title":"Bad scope","description":"Synthetic",
                         "files":[scope]},expected=400)
        self.assertEqual(self.state()["status"]["total"],1)
        self.assertFalse((self.root/"Src").exists())

    def test_windows_invalid_scope_labels_are_rejected(self):
        # Scope is advisory text, but these names do not denote usable Windows file scopes.
        self.start()
        for scope in ("logs/aux.txt", "src/COM1/file", "nul", "folder/LPT²",
                      "src/a|b", "src/a<b", 'src/a"b', "src/b>c", "src/a\x00b",
                      "src/a\x1fb", "src/a\x7fb", "src/part./nested", "src/part /nested"):
            with self.subTest(scope=repr(scope)):
                self.action({"action":"create","project":"workspace","title":"Bad scope",
                             "description":"Synthetic","files":[scope]},expected=400)
        self.assert_no_tasks()


class NextClaimRegression(Sandbox):
    def readiness(self, task):
        return self.action({"action":"readiness","id":task["id"]})

    def next_claim(self, **fields):
        return self.action({"action":"claim-next",**fields})

    def test_claim_next_fifo_skips_unfinished_deps_and_active_lease(self):
        self.start()
        dep = self.create("Dependency",role="critic")
        active = self.create("Scope owner",["src/area"],role="critic")
        waiting = self.create("Waiting for dependency",deps=[dep["id"]])
        locked = self.create("Waiting for scope",["SRC/area/item"])
        first = self.create("Ready first")
        second = self.create("Ready second")
        self.action({"action":"claim","id":active["id"],"agent":"owner"})
        self.assertFalse(self.readiness(waiting)["ready"])
        self.assertFalse(self.readiness(locked)["ready"])
        self.assertTrue(self.readiness(first)["ready"])
        for task, code in ((waiting,"dependency_not_done"),(locked,"scope_conflict")):
            result=self.readiness(task)
            self.assertEqual(result["task_id"],task["id"])
            self.assertIn(code,[reason["code"] for reason in result["reasons"]])
        snapshot = self.state()["tasks"]
        self.assertEqual(next(row["readiness"] for row in snapshot if row["id"]==waiting["id"]),self.readiness(waiting))
        filters={"agent":"worker","project":"workspace","role":"executor"}
        self.assertEqual(self.next_claim(**filters)["task"]["id"],first["id"])
        self.assertEqual(self.next_claim(**filters)["task"]["id"],second["id"])
        self.assertEqual(self.next_claim(**filters),{"task":None,"reason":"no_ready_task"})
        # Review, not submit, releases the lease/dependency ordering.
        self.action({"action":"claim","id":dep["id"],"agent":"dependency-owner"})
        self.action({"action":"submit","id":dep["id"],"agent":"dependency-owner","text":"Result"})
        self.action({"action":"submit","id":active["id"],"agent":"owner","text":"Result"})
        self.assertEqual(self.next_claim(**filters),{"task":None,"reason":"no_ready_task"})
        self.action({"action":"review","id":dep["id"],"actor":"reviewer","decision":"accepted"})
        self.assertEqual(self.next_claim(**filters)["task"]["id"],waiting["id"])
        self.action({"action":"review","id":active["id"],"actor":"reviewer","decision":"accepted"})
        self.assertEqual(self.next_claim(**filters)["task"]["id"],locked["id"])

    def test_claim_next_contends_atomically_across_http_and_cli(self):
        self.start()
        task=self.create("Only ready card",["docs/synthetic"])
        def http_claim():
            return self.next_claim(agent="http-worker")
        def cli_claim():
            return self.cli("claim-next","--agent","cli-worker")
        with ThreadPoolExecutor(max_workers=2) as pool:
            a=pool.submit(http_claim); b=pool.submit(cli_claim)
            outcomes=[a.result(),b.result()]
        self.assertEqual(sum(row["task"] is not None for row in outcomes),1)
        self.assertEqual(sum(row["reason"]=="no_ready_task" for row in outcomes),1)
        self.assertEqual(next(row["task"]["id"] for row in outcomes if row["task"]),task["id"])
        board=self.state()
        self.assertEqual(board["status"]["tasks"]["claimed"],1)
        self.assertEqual(sum(ev["action"]=="claimed" and ev["task_id"]==task["id"] for ev in board["events"]),1)

    def test_claim_next_fifo_not_limited_to_display_page(self):
        # Database fixture only: 501 queued synthetic rows, no fabricated activity.
        # Earliest row must remain eligible even when omitted by the display cap.
        self.cli("list")
        ids=[str(uuid.uuid4()) for _ in range(501)]
        old="2001-01-01T00:00:00+00:00"
        later="2002-01-01T00:00:00+00:00"
        with closing(sqlite3.connect(self.data/"board.sqlite3")) as db:
            db.executemany(
                "INSERT INTO tasks (id,title,project,role,description,status,files,depends_on,created,updated) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                [(task,f"Fixture {i}","workspace","executor","Synthetic","queued","[]","[]",
                  old if i==0 else later,old if i==0 else later) for i,task in enumerate(ids)])
            db.commit()
        result=self.cli("claim-next","--agent","worker","--role","executor")
        self.assertEqual(result["task"]["id"],ids[0])
        self.assertEqual(self.cli("list")["status"]["total"],501)

    def test_invalid_claim_next_filters_leave_state_unchanged(self):
        self.start()
        task=self.create("Ready card")
        for fields in ({"agent":42},{"agent":" "},{"role":"not-a-role"},{"role":[]},
                       {"project":" "},{"project":{}}):
            with self.subTest(fields=fields):
                self.action({"action":"claim-next",**fields},expected=400)
        self.assertEqual(self.state()["status"]["tasks"]["queued"],1)
        result=self.next_claim(project=None,role=None,agent="operator")
        self.assertEqual(result["task"]["id"],task["id"])

    def test_state_snapshot_consistency_during_concurrent_writes(self):
        self.start()
        def write():
            for i in range(20):
                self.create(f"Synthetic row {i}")
        def read():
            for i in range(20):
                state=self.state()
                counts=state["status"]["tasks"]
                self.assertEqual(state["status"]["total"],len(state["tasks"]))
                expected={key:0 for key in counts}
                for t in state["tasks"]:
                    expected[t["status"]]+=1
                    self.assertIn(t["project"],state["projects"])
                self.assertEqual(counts,expected)
        with ThreadPoolExecutor(max_workers=2) as pool:
            w=pool.submit(write); r=pool.submit(read)
            w.result();r.result()
        self.assertEqual(self.state()["status"]["total"],20)


if __name__ == "__main__":
    unittest.main()
"""Isolated end-to-end checks: real CLI/server, free port, private temp DB."""
import http.client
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
from urllib.parse import urlsplit

import hq

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "hq.py"


class RoundTrip(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / "test-data"
        self.env = os.environ.copy()
        # Never select a real home/AppData root; exclude machine-specific overrides.
        for key in ("HOME", "USERPROFILE", "LOCALAPPDATA", "XDG_DATA_HOME", "APPDATA"):
            self.env[key] = str(self.root / key)
        self.env["JARVIS_HQ_DATA_DIR"] = str(self.root / "env-override")
        self.env.update(PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")

    def cli(self, *args, ok=True):
        done = subprocess.run([sys.executable, str(CLI), "--data-dir", str(self.db), *args],
                              cwd=self.root, env=self.env, capture_output=True,
                              timeout=15, encoding="utf-8")
        if ok:
            self.assertEqual(done.returncode, 0, done.stderr)
            return json.loads(done.stdout)
        self.assertNotEqual(done.returncode, 0)
        return done.stderr

    def start(self):
        proc = subprocess.Popen([sys.executable, "-u", str(CLI), "--data-dir", str(self.db),
                                 "serve", "--port", "0"], cwd=self.root, env=self.env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                encoding="utf-8")
        def close():
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill(); proc.communicate(timeout=3)
        self.addCleanup(close)
        parts = urlsplit(proc.stdout.readline().strip())
        self.assertEqual(parts.hostname, "127.0.0.1")
        self.assertGreater(parts.port, 0)
        self.port = parts.port
        self.origin = f"http://127.0.0.1:{self.port}"

    def req(self, method="GET", path="/api/state", body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            resp = conn.getresponse()
            return resp.status, resp.read(), dict(resp.getheaders())
        finally:
            conn.close()

    def test_numeric_loopback_bind_does_not_call_reverse_dns(self):
        with patch.object(hq.socket, "getfqdn", side_effect=AssertionError("DNS lookup")):
            with hq.BoardServer(("127.0.0.1", 0), hq.Handler) as server:
                self.assertEqual(server.server_name, "127.0.0.1")
                self.assertGreater(server.server_port, 0)
                self.assertEqual(server.server_address, ("127.0.0.1", server.server_port))
                worker = threading.Thread(target=server.serve_forever, daemon=True)
                worker.start()
                try:
                    self.port = server.server_port
                    code, body, _ = self.req(path="/api/state", headers={"Host": "invalid.invalid"})
                    self.assertEqual(code, 403)
                    code, body, headers = self.req(path="/")
                    self.assertEqual(code, 200)
                    self.assertIn(b"Team workboard", body)
                    self.assertEqual(headers["Cache-Control"], "no-store")
                finally:
                    server.shutdown()
                    worker.join(5)
                    self.assertFalse(worker.is_alive())

    def test_macos_default_path_resolves_trusted_home_alias_without_mkdir(self):
        physical = self.root.resolve() / "physical-home"
        physical.mkdir()
        alias = self.root.resolve() / "home-alias"
        try:
            alias.symlink_to(physical, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("Local symbolic links unavailable")
        with (patch.object(hq.sys, "platform", "darwin"),
              patch.object(hq.Path, "home", return_value=alias), patch.dict(os.environ)):
            os.environ.pop("JARVIS_HQ_DATA_DIR", None)
            expected = physical / "Library" / "Application Support" / "JarvisHQ-OSS"
            self.assertEqual(hq.data_dir(), expected)
            self.assertFalse(expected.exists())

    def test_cli_queue_real_database(self):
        self.cli("project", "--name", "sample", "--summary", "Use the documented API")
        task = self.cli("create", "--project", "sample", "--title", "Check examples",
                        "--description", "Verify the walkthrough", "--role", "reviewer",
                        "--file", "docs/examples")
        ident = task["id"]
        self.cli("claim", ident, "--agent", "reviewer-1")
        self.cli("report", ident, "--agent", "reviewer-1", "--text", "Smoke tests passed",
                 "--kind", "test", "--outcome", "ok")
        self.cli("submit", ident, "--agent", "reviewer-1", "--text", "Examples verified")
        self.cli("review", ident, "--actor", "reviewer-1", "--decision", "accepted", ok=False)
        self.cli("review", ident, "--actor", "operator", "--decision", "accepted")
        pack = self.cli("handoff", ident)
        self.assertEqual(pack["task"]["status"], "done")
        self.assertEqual(pack["mode"], "manual")
        self.assertEqual(pack["context"]["summary"], "Use the documented API")
        self.assertEqual(pack["task"]["notes"][0]["source"], "agent_report")
        self.assertFalse((self.root / "env-override").exists())
        self.assertEqual(set(self.root.iterdir()), {self.db})

    def test_cli_unicode_json_in_redirected_output(self):
        self.env["PYTHONIOENCODING"] = "ascii"
        title = "Готово · café · 仕事"
        task = self.cli("create", "--title", title, "--description", "Unicode sample")
        self.assertEqual(self.cli("handoff", task["id"])["task"]["title"], title)

    def test_cli_delegation_requires_finished_child(self):
        t = self.cli("create", "--title", "Parent", "--description", "Coordinate")
        self.cli("claim", t["id"], "--agent", "leader")
        c = self.cli("delegate", t["id"], "--agent", "leader", "--title", "Child",
                     "--description", "Independent review", "--role", "critic")
        self.assertEqual(c["parent_id"], t["id"])
        self.cli("submit", t["id"], "--agent", "leader", "--text", "Early", ok=False)
        self.cli("cancel", c["id"])
        self.assertEqual(self.cli("submit", t["id"], "--agent", "leader",
                                  "--text", "Ready")["status"], "in_review")

    def test_env_override_and_separate_boards(self):
        args = [sys.executable, str(CLI), "list"]
        out = subprocess.run(args, cwd=self.root, env=self.env, capture_output=True,
                             timeout=10, check=True, encoding="utf-8")
        self.assertEqual(json.loads(out.stdout)["status"]["total"], 0)
        self.assertEqual(set(self.root.iterdir()), {self.root / "env-override"})
        self.cli("create", "--title", "Unique", "--description", "Only in second board")
        out = subprocess.run(args, cwd=self.root, env=self.env, capture_output=True,
                             timeout=10, check=True, encoding="utf-8")
        self.assertEqual(json.loads(out.stdout)["status"]["total"], 0)

    def test_fixed_port_is_exclusive(self):
        self.start()
        other = self.root / "second-server"
        cmd = [sys.executable, str(CLI), "--data-dir", str(other),
               "serve", "--port", str(self.port)]
        second = subprocess.run(cmd, cwd=self.root, env=self.env, capture_output=True,
                                timeout=8, encoding="utf-8")
        self.assertEqual(second.returncode, 1)
        self.assertFalse(second.stdout)
        self.assertEqual(self.req()[0], 200)

    def test_http_page_assets_headers_content(self):
        self.start()
        for path, marker in [("/", b"Team workboard"), ("/style.css", b"color-scheme"),
                             ("/app.js", b"showTasks")]:
            code, body, heads = self.req(path=path)
            self.assertEqual(code, 200)
            self.assertIn(marker, body)
            self.assertEqual(heads["Cache-Control"], "no-store")
            self.assertEqual(heads["X-Frame-Options"], "DENY")
        self.assertEqual(self.req(path="/no-file")[0], 404)
        self.assertEqual(self.req(path="/index.html")[0], 404)
        self.assertEqual(self.req(headers={"Host": "localhost:1"})[0], 403)
        self.assertEqual(self.req(headers={"Origin": "https://invalid.example"})[0], 403)

    def test_http_write_validation_and_valid_roundtrip(self):
        self.start()
        csrf = json.loads(self.req()[1])["csrf"]
        headers = {"Origin": self.origin, "Content-Type": "application/json", "X-HQ-CSRF": csrf}
        task = {"action":"create","project":"workspace","title":"UI task",
                "description":"Manually review","role":"critic"}
        body = json.dumps(task)
        for key in ("Origin", "X-HQ-CSRF"):
            invalid = {k:v for k, v in headers.items() if k != key}
            self.assertEqual(self.req("POST", "/api/action", body, invalid)[0], 403)
        self.assertEqual(self.req("POST", "/api/action", body, {**headers, "Content-Type":"text/plain"})[0], 415)
        self.assertEqual(self.req("POST", "/api/action", "[", headers)[0], 400)
        self.assertEqual(self.req("POST", "/api/action", "a"*65537, headers)[0], 413)
        self.assertEqual(self.req("POST", "/api/action", '{"action":"not-an-action"}', headers)[0],400)
        self.assertEqual(self.cli("list")["status"]["total"], 0)
        code, response, _ = self.req("POST", "/api/action", body, headers)
        self.assertEqual(code, 200)
        ident = json.loads(response)["id"]
        self.assertEqual(self.cli("handoff", ident)["task"]["title"], "UI task")
        self.assertEqual(json.loads(self.req()[1])["status"]["total"], 1)


if __name__ == "__main__":
    unittest.main()

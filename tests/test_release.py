"""Regression tests for release selection, deterministic encoding and verification."""
from pathlib import Path
import contextlib
import hashlib
import io
import os
import stat
import subprocess
import tempfile
import sys
import unittest
from unittest import mock
import zipfile

from tools import release


def git(root, *args, data=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(
        ["git", "-c", "user.name=Test Fixture", "-c", "user.email=fixture@example.invalid",
         "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false",
         "-c", "core.hooksPath=" + str(root / ".empty-test-hooks"),
         "-C", str(root), *args], input=data, env=env, capture_output=True, check=True, timeout=30
    ).stdout


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="agent-hq-release-unit-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.repo = self.base / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "--quiet")
        for name in release.REQUIRED:
            p = self.repo / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"0.2.0\n" if name == "VERSION" else f"public fixture: {name}\n".encode())
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "public fixture")

    def run_cli(self, *args):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return release.main(list(map(str, args)), self.repo)

    def test_deterministic_git_blobs_only(self):
        initial = release.archive(release.snapshot(self.repo))
        (self.repo / "board.sqlite3").write_bytes(b"private fixture never release")
        (self.repo / "private").mkdir()
        (self.repo / "private" / "profile.txt").write_bytes(b"private fixture never release")
        git(self.repo, "add", "-f", "board.sqlite3", "private/profile.txt")
        git(self.repo, "commit", "-qm", "intentionally unlisted fixture")
        (self.repo / "untracked.txt").write_bytes(b"private fixture never release")
        (self.repo / "hq.py").write_bytes(b"private fixture never release")
        git(self.repo, "add", "hq.py")
        (self.repo / "README.md").write_bytes(b"private fixture never release")
        snap = release.snapshot(self.repo)
        self.assertEqual(initial, release.archive(snap))
        self.assertNotIn(b"private fixture", initial)
        with zipfile.ZipFile(io.BytesIO(initial)) as z:
            self.assertEqual(z.namelist(), [snap.prefix + "/" + n for n in sorted(release.REQUIRED)])
            for info in z.infolist():
                self.assertEqual(info.date_time, release.EPOCH)
                self.assertEqual(info.compress_type, zipfile.ZIP_STORED)
                self.assertEqual(info.external_attr >> 16, stat.S_IFREG | 0o644)
                self.assertEqual(z.read(info), snap.files[info.filename.split("/", 1)[1]])

    def test_dry_run_no_output_and_build_exclusive(self):
        self.assertEqual(self.run_cli("dry-run"), 0)
        self.assertEqual(list(self.base.glob("*.zip")), [])
        self.assertEqual(list(self.repo.glob("*.zip")), [])
        self.assertEqual(self.run_cli("build", "--out-dir", self.base), 0)
        output = self.base / "agent-hq-0.2.0.zip"
        original = output.read_bytes()
        self.assertEqual(self.run_cli("verify", output), 0)
        self.assertEqual(self.run_cli("build", "--out-dir", self.base), 1)
        self.assertEqual(original, output.read_bytes())

    def test_input_must_be_complete_regular_file_set(self):
        git(self.repo, "rm", "-q", "hq.py")
        git(self.repo, "commit", "-qm", "incomplete")
        with self.assertRaisesRegex(release.ReleaseError, "hq.py"):
            release.snapshot(self.repo)
        # Set a symbolic-link Git entry without requiring symlink privileges on Windows.
        oid = git(self.repo, "hash-object", "-w", "--stdin", data=b"private.txt").decode().strip()
        git(self.repo, "update-index", "--add", "--cacheinfo", "120000," + oid + ",hq.py")
        git(self.repo, "commit", "-qm", "unsupported entry")
        with self.assertRaisesRegex(release.ReleaseError, "not a regular Git file"):
            release.snapshot(self.repo)

    def test_named_contribution_templates_only(self):
        names = (".github/ISSUE_TEMPLATE/bug_report.md", ".github/ISSUE_TEMPLATE/feature_request.md",
                 ".github/PULL_REQUEST_TEMPLATE.md")
        for name in (*names, ".github/workflows/ignored-fixture.yml"):
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"public template fixture\n")
        git(self.repo, "add", ".github")
        git(self.repo, "commit", "-qm", "public templates and excluded workflow")
        selected = release.snapshot(self.repo).files
        self.assertTrue(set(names).issubset(selected))
        self.assertNotIn(".github/workflows/ignored-fixture.yml", selected)

    def test_partial_feature_and_invalid_version_fail_closed(self):
        templates = (".github/ISSUE_TEMPLATE/bug_report.md", ".github/ISSUE_TEMPLATE/feature_request.md",
                     ".github/PULL_REQUEST_TEMPLATE.md")
        p = self.repo / templates[0]
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"# fixture\n")
        git(self.repo, "add", templates[0])
        git(self.repo, "commit", "-qm", "partial feature")
        with self.assertRaisesRegex(release.ReleaseError, "feature_request.md"):
            release.snapshot(self.repo)
        for name in templates[1:]:
            (self.repo / name).write_bytes(b"docs\n")
        (self.repo / "VERSION").write_bytes(b"not-a-semantic-version\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "invalid release version")
        with self.assertRaisesRegex(release.ReleaseError, "VERSION"):
            release.snapshot(self.repo)

    def test_doctor_and_bundle_are_required_public_sources(self):
        snap = release.snapshot(self.repo)
        self.assertIn("hq_doctor.py", snap.files)
        self.assertIn("hq_bundle.py", snap.files)
        git(self.repo, "rm", "-q", "hq_doctor.py", "hq_bundle.py")
        git(self.repo, "commit", "-qm", "missing doctor and dependency")
        with self.assertRaisesRegex(release.ReleaseError, "hq_bundle.py, hq_doctor.py"):
            release.snapshot(self.repo)

    def test_smoke_resolves_its_own_temporary_parent_alias_before_doctor(self):
        real_parent = self.base / "real temp"
        alias = self.base / "temp alias"
        real_parent.mkdir()
        try:
            alias.symlink_to(real_parent, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("creating directory symlinks is unavailable")
        snap = release.snapshot(self.repo)
        contents = release.archive(snap)
        make_temp = tempfile.TemporaryDirectory

        class DoctorReached(Exception):
            pass

        def aliased_temp(*args, **kwargs):
            return make_temp(*args, dir=alias, **kwargs)

        def assert_canonical_paths(extracted, board):
            self.assertTrue(extracted.is_dir())
            self.assertEqual(extracted, extracted.resolve())
            self.assertEqual(board, board.resolve())
            self.assertEqual(extracted.parent, board.parent)
            self.assertEqual(extracted.parent.parent, real_parent.resolve())
            raise DoctorReached

        with mock.patch.object(release.tempfile, "TemporaryDirectory", side_effect=aliased_temp), \
                mock.patch.object(release.subprocess, "run"), \
                mock.patch.object(release, "smoke_doctor", side_effect=assert_canonical_paths):
            with self.assertRaises(DoctorReached):
                release.smoke(snap, contents)

    def test_modified_appended_missing_and_foreign_input_never_executed(self):
        good = release.archive(release.snapshot(self.repo))
        name = self.base / "test.zip"
        index = good.index(b"public fixture")
        same_size_bad = good[:index] + b"X" + good[index + 1:]
        with mock.patch.object(release, "smoke") as smoke:
            for payload in (same_size_bad, good + b"trailer", good[:-10], b"not a zip"):
                with self.subTest(sha256=hashlib.sha256(payload).hexdigest()):
                    name.write_bytes(payload)
                    self.assertEqual(self.run_cli("smoke-test", name), 1)
            smoke.assert_not_called()


@unittest.skipUnless(os.name == "nt", "Windows launcher only")
class LauncherTests(unittest.TestCase):
    def test_launcher_and_runtime_resolve_the_same_board_location(self):
        with tempfile.TemporaryDirectory(prefix="agent-hq-launcher-unit-") as folder:
            base = Path(folder)
            env = dict(os.environ, LOCALAPPDATA=str(base / "fake profile"), PYTHONIOENCODING="utf-8")
            env.pop("JARVIS_HQ_DATA_DIR", None)
            root = release.ROOT
            for override in (False, True):
                if override:
                    env["JARVIS_HQ_DATA_DIR"] = str(base / "custom board")
                args = ["cmd.exe", "/d", "/c", r"tools\start-windows.cmd", "--check"]
                launched = subprocess.run(args, cwd=root, env=env, text=True, encoding="utf-8",
                                        capture_output=True, check=True, timeout=20).stdout
                cli = subprocess.run([sys.executable, "-B", "-c", "import hq; print(hq.data_dir())"],
                                     cwd=root, env=env, text=True, encoding="utf-8",
                                     capture_output=True, check=True, timeout=20).stdout.strip()
                expected = base / ("custom board" if override else "fake profile")
                if not override:
                    expected /= "JarvisHQ-OSS"
                # Windows TEMP may use the 8.3 spelling of the existing parent.
                # The board directory does not exist yet, so compare canonical
                # paths rather than requiring textual equality or samefile().
                expected = expected.resolve()
                self.assertEqual(Path(cli).resolve(), expected)
                self.assertEqual(Path(launched.strip().splitlines()[-1]).resolve(), expected)
                self.assertFalse(expected.exists(), "--check must not create a board")


if __name__ == "__main__":
    unittest.main()

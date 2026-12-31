"""Semantic and structural regressions for transaction-local scope lookup.

No machine-specific time thresholds. The separate synthetic profile measures
wall time; these tests require exact old-oracle results and less pair scanning.
"""
from contextlib import closing
import json
from pathlib import Path
import random
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import uuid

import workboard as board


def old_oracle(leases, scopes):
    """The pre-index full-read semantics including ordering and duplicates."""
    out = []
    for task_id, status, held in leases:
        overlap = [scope for scope in scopes if any(board.intersects(scope, h) for h in held)]
        if overlap:
            out.append((task_id, status, overlap))
    return out


class IndexParity(unittest.TestCase):
    def test_exact_ancestor_descendant_component_boundaries_and_dedup(self):
        leases = [
            ("older", "in_review", ["src/ab", "src/a/one", "src/a/two", "src/a"]),
            ("empty", "claimed", []),
            ("middle", "claimed", ["src/a/one", "src/b", "тесты/файл"]),
            ("newer", "claimed", ["src/a-long", "src/abc", "docs"]),
        ]
        candidates = ["src/a", "src/a/one/sub", "src", "src/aa", "тесты", "src/a", "docs/guide"]
        index = board._ScopeIndex(leases)
        self.assertEqual(list(index.overlaps(candidates)), old_oracle(leases, candidates))
        self.assertEqual(list(index.overlaps(["src/aa"])), [])
        self.assertEqual(list(index.overlaps(["src/ab"])), [("older", "in_review", ["src/ab"])])

    def test_randomized_index_matches_quadratic_oracle(self):
        rng = random.Random(2401)
        paths = ["src", "src/a", "src/ab", "src/a.1", "src/a/x", "src/a/x/y",
                 "src/A/Z", r"src\B\x", "src/B/y", "src-long", "src/β", "src/β/deep",
                 "тесты", "тесты/файл", "тесты/файлы", "docs", "docs/guide", "Foo/ß",
                 "foo/ss/a", "README.md", "readme.md/notes"]
        for _ in range(200):
            leases = [(str(i), rng.choice(["claimed", "in_review"]),
                       board.scopes(rng.sample(paths, rng.randint(0, 7))))
                      for i in range(rng.randint(0, 25))]
            scopes = board.scopes(rng.sample(paths, rng.randint(0, 12)))
            if scopes and rng.randrange(2):
                scopes.insert(0, scopes[-1])  # even legacy duplicate inputs keep the old list semantics
            rng.shuffle(scopes)
            self.assertEqual(list(board._ScopeIndex(leases).overlaps(scopes)),
                             old_oracle(leases, scopes))


    def test_transaction_query_cache_is_bounded_even_for_broad_queries(self):
        leases=[(str(i),"claimed",[f"a/b/c/d/e/f/{i}"]) for i in range(4000)]
        index=board._ScopeIndex(leases)
        for scope in ("a","a/b","a/b/c","a/b/c/d","a/b/c/d/e","a/b/c/d/e/f"):
            result=list(index.overlaps([scope]))
            self.assertEqual(len(result),4000)
            self.assertEqual(result[0],("0","claimed",[scope]))
            self.assertEqual(result[-1],("3999","claimed",[scope]))
        for i in range(500):
            self.assertEqual(list(index.overlaps([f"unmatched/{i}"])),[])
        self.assertLessEqual(len(index.query_cache),256)
        self.assertLessEqual(index.cached_ranks,16384)
        self.assertEqual(index.cached_ranks,sum(map(len,index.query_cache.values())))


class BoardIntegration(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name).resolve() / "board.sqlite3"
        override = patch.object(board, "DB", self.data)
        override.start()
        self.addCleanup(override.stop)

    def create(self, title, scopes, project="workspace", deps=()):
        return board.create({"title": title, "description": "synthetic",
                             "project": project, "role": "executor",
                             "files": scopes, "depends_on": list(deps)}, [project])["id"]

    def test_full_and_first_only_same_order_review_lease_and_fresh_transaction(self):
        a = self.create("older owner", ["SRC/A", "src/sub/a"])
        b = self.create("newer owner", ["src/B"])
        queued = self.create("queued", ["SRC", "src/a/deep"])
        other = self.create("other project", ["SRC"], project="other")
        board.claim(a, "one")
        board.claim(b, "two")
        board.submit(a, "one", "awaiting review")
        with board.tx() as conn:
            checker = board._Claimability(conn)
            result = checker.check(board.get(conn, queued))
            first = checker.check(board.get(conn, queued), first_only=True)
            self.assertEqual(first["reasons"], result["reasons"][:1])
            self.assertEqual(result["reasons"],
                             [{"code": "scope_conflict", "task_id": a, "status": "in_review",
                               "scopes": ["src", "src/a/deep"]},
                              {"code": "scope_conflict", "task_id": b, "status": "claimed",
                               "scopes": ["src"]}])
            self.assertTrue(checker.check(board.get(conn, other))["ready"])
        with self.assertRaises(ValueError):
            board.claim(queued, "three")
        board.review(a, "accepted", "", actor="different")
        result = board.readiness(queued)
        self.assertEqual([r["task_id"] for r in result["reasons"]], [b])
        board.submit(b, "two", "done")
        board.review(b, "accepted", "", actor="different")
        self.assertTrue(board.readiness(queued)["ready"])

    def test_large_listing_keeps_cap_and_all_exact_reasons_without_pairwise_scan(self):
        board.status()
        n = 1000
        active = 200
        ids = [str(uuid.uuid5(uuid.NAMESPACE_OID, "test-index-" + str(i))) for i in range(n)]
        leases = []
        records = []
        candidate_scopes = {}
        for i, key in enumerate(ids):
            status = "in_review" if i < active and i % 2 else "claimed" if i < active else "queued"
            if i < active:
                scopes = [f"src/module{i}/work.py", f"tests/check{i}.py"]
                leases.append((key, status, scopes))
            elif i % 23 == 0:
                scopes = ["src"]
            elif i % 5 == 0:
                scopes = [f"src/module{i % active}"]
            else:
                scopes = [f"src/feature{i}", f"docs/{i}.md"]
            candidate_scopes[key] = scopes
            records.append((key, "synthetic", "workspace", "executor", "brief",
                            status, "worker" if i < active else None, json.dumps(scopes),
                            "[]", f"{i:06d}", f"{i:06d}"))
        with closing(sqlite3.connect(self.data)) as conn, conn:
            conn.executemany("INSERT INTO tasks(id,title,project,role,description,status,assignee,files,depends_on,created,updated) "
                             "VALUES(?,?,?,?,?,?,?,?,?,?,?)", records)
        # All 500 displayed tasks are newer queued tasks; even if older active
        # reservations are not displayed they must still block matching paths.
        with patch.object(board, "intersects", wraps=board.intersects) as scan:
            result = board.listing(include_status=True)
        self.assertEqual(result["status"]["total"], n)
        self.assertEqual(len(result["tasks"]), 500)
        self.assertEqual([t["id"] for t in result["tasks"]], list(reversed(ids[-500:])))
        self.assertLess(scan.call_count, 1000)  # old algorithm called this >100,000 times
        for t in result["tasks"]:
            expected = [{"code": "scope_conflict", "task_id": key, "status": status, "scopes": overlap}
                        for key, status, overlap in old_oracle(leases, candidate_scopes[t["id"]])]
            self.assertEqual(t["readiness"]["reasons"], expected)
            self.assertEqual(t["readiness"]["ready"], not expected)


if __name__ == "__main__":
    unittest.main()

"""Read-only, privacy-minimal diagnostics for an existing local Agent HQ board."""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import closing
import json
import re
import sqlite3
import sys

import hq_bundle
import workboard

SCHEMA = "agent-hq.doctor/v1"
WARNING = ("Local workflow snapshot only, not proof of running processes or completed work. "
           "Task IDs and status metadata may still be private; review before sharing.")
TERMINAL = {"done", "cancelled"}
ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z")
HINTS = {
    "ready": "Claim using the usual workflow only if you are assigned to do this work.",
    "active_claim": "Check the actual worker through its own tool. A claim is an advisory reservation, not a running-process signal.",
    "dependency_wait": "Inspect the prerequisite task by ID. It must be accepted (done), not merely submitted.",
    "dependency_cancelled": "A cancelled prerequisite cannot be accepted. Review or recreate the dependent task deliberately; do not bypass its dependency.",
    "dependency_invalid": "A reference is missing or outside its project. Preserve a backup and investigate the board with the operator; do not edit SQLite blindly.",
    "scope_conflict": "Wait for the holder to finish and be reviewed. If the worker really stopped, have its assignee block the task to release the scope.",
    "wait_cycle": "Do not force a claim that closes a circular wait. Finish an existing blocker or resolve the work division with the operator.",
    "review": "Have a different reviewer check the actual result, then accept it or request specific changes. The lease stays held during review.",
    "blocked": "Open this card locally to read its recorded reason. Resolve the obstacle, then have the operator requeue it when safe.",
    "children": "Finish or deliberately cancel eligible delegated children before submitting the parent. Do not cancel running work.",
    "parent_invalid": "The parent reference is inconsistent. Back up the board and investigate without guessing or repairing it automatically.",
    "existing_cycle": "A current wait cycle exists. Identify a genuinely stopped lease holder, have its assignee block it, finish the other work, then requeue when safe.",
}


class DoctorError(ValueError):
    """Sanitized failure safe to show without revealing database contents."""


def checked_id(value):
    if not isinstance(value, str) or ID.fullmatch(value) is None:
        raise DoctorError("Malformed task identity; no diagnosis produced.")
    return value


def load_rows(conn, project):
    schema = conn.execute(
        "SELECT name,type,sql FROM sqlite_master WHERE name IN ('tasks','events','contexts')"
    ).fetchall()
    if len(schema) != 3 or any(
        row["type"] != "table" or not isinstance(row["sql"], str)
        or not re.match(r"CREATE\s+TABLE\s", row["sql"], re.I) for row in schema
    ):
        raise DoctorError("Not a supported Agent HQ board (schema mismatch).")
    # An unrelated/legacy schema with similarly named tables is not enough.
    # Inspect schema metadata only; no project summaries or event details are read.
    required = {
        "tasks": ("id", {"id", "title", "project", "role", "description", "status", "assignee",
                          "files", "depends_on", "created", "updated", "result", "notes", "parent_id"}),
        "contexts": ("project", {"project", "summary", "updated"}),
        "events": ("n", {"n", "time", "task_id", "action", "actor", "detail"}),
    }
    for table, (primary, columns) in required.items():
        # 'table' is a fixed internal allowlist, not an input or DB value.
        info = conn.execute(f"PRAGMA table_info({table})").fetchall()
        if (not columns <= {r["name"] for r in info}
                or [r["name"] for r in info if r["pk"]] != [primary]):
            raise DoctorError("Not a supported Agent HQ board (schema mismatch).")
    where = "" if project is None else " WHERE project=?"
    args = [] if project is None else [project]
    rows = conn.execute(
        "SELECT id,project,role,status,parent_id,files,depends_on FROM tasks"
        + where + " ORDER BY id", args
    ).fetchall()
    if not rows and project not in (None, "workspace") and not conn.execute(
        "SELECT 1 FROM contexts WHERE project=?", (project,)
    ).fetchone():
        raise DoctorError("Unknown project.")
    tasks = {}
    for row in rows:
        item = dict(row)
        key = checked_id(item["id"])
        if key in tasks:
            raise DoctorError("Duplicate task identity; no diagnosis produced.")
        if (item["status"] not in workboard.STATUSES or item["role"] not in workboard.ROLES
                or not isinstance(item["project"], str) or not item["project"]
                or len(item["project"]) > 120):
            raise DoctorError("Malformed task state; no diagnosis produced.")
        try:
            item["files"] = hq_bundle.sequence(item["files"], str)
            # Scope validation matches the real board, without returning scope text.
            if workboard.scopes(item["files"]) != item["files"]:
                raise DoctorError("Malformed task scope metadata.")
            item["depends_on"] = hq_bundle.sequence(item["depends_on"], str)
            if len(item["depends_on"]) > 40:
                raise DoctorError("Malformed task dependency metadata.")
        except (ValueError, TypeError):
            raise DoctorError("Malformed task metadata; no diagnosis produced.") from None
        tasks[key] = item
    return tasks


def same_project(source, ref, tasks):
    # Do not expose an arbitrary or foreign identifier in a filtered report.
    target = tasks.get(ref) if isinstance(ref, str) else None
    return target is not None and target["project"] == source["project"]


def cycle_components(edges):
    """Iterative strongly-connected components; avoids recursion on long chains."""
    seen = set()
    order = []
    for root in sorted(edges):
        if root in seen:
            continue
        seen.add(root)
        stack = [(root, iter(sorted(edges[root])))]
        while stack:
            current, children = stack[-1]
            nxt = next(children, None)
            if nxt is None:
                stack.pop()
                order.append(current)
            elif nxt not in seen:
                seen.add(nxt)
                stack.append((nxt, iter(sorted(edges[nxt]))))
    reverse = {key: set() for key in edges}
    for src, targets in edges.items():
        for target in targets:
            reverse[target].add(src)
    seen.clear()
    groups = []
    for root in reversed(order):
        if root in seen:
            continue
        seen.add(root)
        todo, group = [root], []
        while todo:
            current = todo.pop()
            group.append(current)
            for nxt in reverse[current]:
                if nxt not in seen:
                    seen.add(nxt)
                    todo.append(nxt)
        if len(group) > 1 or root in edges[root]:
            groups.append(sorted(group))
    return sorted(groups)


def analyze(conn, tasks, project):
    statuses = Counter(t["status"] for t in tasks.values())
    counts = {status: statuses[status] for status in workboard.STATUSES}
    unfinished = {key for key, t in tasks.items() if t["status"] not in TERMINAL}
    children = {}
    issues = []
    bad_parents = set()
    for key, task in tasks.items():
        parent = task["parent_id"]
        if parent is not None:
            if same_project(task, parent, tasks):
                if key in unfinished:
                    children.setdefault(parent, []).append(key)
            elif key in unfinished:
                issues.append({"task_id": key, "code": "parent_invalid"})
                bad_parents.add(key)
    edges = {key: set() for key in unfinished}
    claimability = workboard._Claimability(conn)
    open_tasks = []
    ready_count = 0
    for key in sorted(unfinished):
        task = tasks[key]
        status = task["status"]
        hints = set()
        reasons = []
        waits = []
        invalid = any(not same_project(task, dep, tasks) for dep in task["depends_on"])
        if invalid:
            issues.append({"task_id": key, "code": "dependency_invalid"})
            hints.add("dependency_invalid")
        for dep in task["depends_on"]:
            if same_project(task, dep, tasks) and dep in unfinished:
                edges[key].add(dep)
        for child in children.get(key, ()):
            edges[key].add(child)
            waits.append({"code": "unfinished_child", "task_id": child,
                          "status": tasks[child]["status"]})
            hints.add("children")
        is_ready = False
        if status == "queued":
            # Call the *same* claimability checker used by actual claim/claim-next.
            # Only known fields leave this process; never serialize its raw reason
            # records because those may contain scope paths.
            checked = claimability.check(task)
            for reason in checked["reasons"]:
                code = reason["code"]
                target = reason.get("task_id")
                if code not in {"dependency_not_done", "scope_conflict", "wait_cycle"}:
                    raise DoctorError("Unrecognized claimability reason; upgrade the diagnostic.")
                if not same_project(task, target, tasks):
                    # Corrupt/foreign reference: don't output the raw ID or status.
                    if code == "dependency_not_done":
                        continue
                    raise DoctorError("Inconsistent claimability relation; no diagnosis produced.")
                target_status = tasks[target]["status"]
                reasons.append({"code": code, "task_id": target, "status": target_status})
                if code != "wait_cycle" and target in unfinished:
                    edges[key].add(target)
                if code == "dependency_not_done":
                    hints.add("dependency_cancelled" if target_status == "cancelled" else "dependency_wait")
                else:
                    hints.add(code)
            if invalid:
                reasons.append({"code": "dependency_invalid", "status": None})
            if key in bad_parents:
                reasons.append({"code": "parent_invalid", "status": None})
            is_ready = checked["ready"] and not invalid and key not in bad_parents
            if is_ready:
                hints.add("ready")
                ready_count += 1
        elif status == "claimed":
            reasons.append({"code": "active_claim"})
            hints.add("active_claim")
        elif status == "in_review":
            reasons.append({"code": "awaiting_review"})
            hints.add("review")
        elif status == "blocked":
            reasons.append({"code": "blocked_recorded"})
            hints.add("blocked")
        if key in bad_parents:
            hints.add("parent_invalid")
        open_tasks.append({"id": key, "role": task["role"], "status": status,
                           "ready": is_ready, "reasons": reasons,
                           "completion_waits": waits, "hints": sorted(hints)})
    cycles = cycle_components(edges)
    circular = {key for group in cycles for key in group}
    for t in open_tasks:
        if t["id"] in circular:
            t["hints"] = sorted(set(t["hints"]) | {"existing_cycle"})
    if not tasks:
        state = "empty"
    elif not unfinished:
        state = "settled"
    elif cycles:
        state = "circular_wait"
    elif ready_count:
        state = "work_available"
    elif counts["in_review"]:
        state = "awaiting_review"
    elif any(t["status"] == "claimed" and not t["completion_waits"] for t in open_tasks):
        state = "active_claims"
    else:
        state = "no_ready_work"
    used = set(h for task in open_tasks for h in task["hints"])
    return {"schema": SCHEMA, "warning": WARNING,
            "scope": "whole_board" if project is None else "one_project",
            "workflow_state": state, "total_tasks": len(tasks),
            "counts": counts, "ready_count": ready_count,
            "queued_waiting_count": counts["queued"] - ready_count,
            "wait_cycles": cycles, "integrity_issues": sorted(issues, key=lambda i: (i["task_id"], i["code"])),
            "open_tasks": open_tasks, "recovery_hints": {h: HINTS[h] for h in sorted(used)}}


def diagnose(data_dir, project=None):
    if project is not None and (not isinstance(project, str) or not project.strip() or len(project) > 120):
        raise DoctorError("Choose one nonempty project name of up to 120 characters.")
    path = hq_bundle.db_path(data_dir)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)) as conn:
        # Recheck the rollback-mode header after opening and before any page
        # reads: a switch/replace between the first check and connect must not
        # start a WAL read. This is not an OS lock against external mode changes
        # after preflight; do not switch journal modes while diagnosing.
        hq_bundle.db_path(data_dir)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
        conn.execute("PRAGMA trusted_schema=OFF")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("BEGIN")
        return analyze(conn, load_rows(conn, project), project)


def render(report, fmt):
    if fmt == "json":
        return json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    lines = ["# Agent HQ doctor", "", WARNING, "",
             "Scope: " + report["scope"], "Workflow: " + report["workflow_state"],
             "Total: {} | Ready: {} | Queued waiting: {}".format(
                 report["total_tasks"], report["ready_count"], report["queued_waiting_count"]),
             "States: " + ", ".join(f"{k}={v}" for k, v in report["counts"].items()), ""]
    if not report["open_tasks"]:
        lines.append("No open tasks in the selected scope.")
    for t in report["open_tasks"]:
        lines.append(f"- {t['id']} · {t['status']} · {t['role']}" + (" · ready" if t["ready"] else ""))
        for reason in t["reasons"] + t["completion_waits"]:
            target = reason.get("task_id")
            lines.append("  - " + reason["code"] + (f": {target} ({reason['status']})" if target else ""))
        for hint in t["hints"]:
            lines.append("  - " + report["recovery_hints"][hint])
    if report["wait_cycles"]:
        lines += ["", "Current wait cycles:"]
        lines += ["- " + " / ".join(group) for group in report["wait_cycles"]]
    if report["integrity_issues"]:
        lines += ["", "Integrity warnings (manual investigation only):"]
        lines += [f"- {i['task_id']}: {i['code']}" for i in report["integrity_issues"]]
    return "\n".join(lines).rstrip() + "\n"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, epilog=WARNING)
    p.add_argument("--data-dir", required=True, help="existing local rollback-journal board directory")
    p.add_argument("--project", help="optional exact project name; otherwise all tasks")
    p.add_argument("--format", choices=("json", "markdown"), default="markdown")
    args = p.parse_args(argv)
    try:
        obj = diagnose(args.data_dir, args.project)
        sys.stdout.buffer.write(render(obj, args.format).encode("utf-8"))
        return 0
    except (DoctorError, hq_bundle.BundleError) as exc:
        print("Error:", exc, file=sys.stderr)
    except (sqlite3.Error, OSError, ValueError, TypeError, KeyError, RuntimeError, OverflowError):
        print("Error: unavailable, locked or malformed board; no diagnosis produced.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

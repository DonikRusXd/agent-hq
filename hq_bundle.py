"""Export a read-only, scoped snapshot of one Agent HQ project for manual handoff."""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import stat
import sys
import unicodedata
from contextlib import closing
from pathlib import Path

WARNING = ("Private metadata or details may be present. Inspect before sharing. "
           "No guaranteed secret redaction. Reports are voluntary, not independent verification.")
STATUSES = ("queued", "claimed", "in_review", "done", "blocked", "cancelled")
ROLES = ("leader", "executor", "reviewer", "critic")
OUTCOMES = ("ok", "failed", "skipped")
REVIEW_LIMIT = 5
SCHEMA = "agent-hq.bundle/v1"


class BundleError(ValueError):
    """An error that can be shown without reproducing private DB contents."""


def local_path(value):
    """Refuse network path syntax before touching the filesystem."""
    raw = os.fspath(value)
    if not raw or raw.startswith(("//", "\\\\")) or "://" in raw:
        raise BundleError("Use an explicit local filesystem path.")
    path = Path(raw).absolute()
    if os.name == "nt":
        import ctypes
        if any(part.endswith((" ", ".")) or ":" in part or Path(part).is_reserved()
               for part in path.parts[1:] if part not in (".", "..")):
            raise BundleError("Use a normal local path without device names or alternate data streams.")
        if path.anchor.startswith("\\\\") or ctypes.windll.kernel32.GetDriveTypeW(path.anchor) == 4:
            raise BundleError("Network paths are not supported.")
    return path


def plain_filesystem_path(path):
    for part in (*reversed(path.parents), path):
        try:
            info = part.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise BundleError("Use a local path without symlinks or junctions.")
    if os.name == "nt" and path.resolve().anchor.startswith("\\\\"):
        raise BundleError("Network paths are not supported.")
    return path


def db_path(data_dir):
    path = plain_filesystem_path(local_path(data_dir) / "board.sqlite3")
    if not path.is_file():
        raise BundleError("No existing board.sqlite3 in the selected directory.")
    # HQ uses the default rollback journal. SQLite can create/rebuild WAL
    # sidecars despite mode=ro, including if the last writer exits after a
    # preflight check. Refuse WAL rather than create ancillary files or use
    # immutable=1, which can silently miss committed updates on live boards.
    with path.open("rb") as db:
        header = db.read(100)
    if len(header) != 100 or header[:16] != b"SQLite format 3\x00":
        raise BundleError("Not a populated SQLite board.")
    if header[18:20] != b"\x01\x01":
        raise BundleError("Export requires the normal rollback-journal board; WAL is unsupported.")
    plain_filesystem_path(Path(f"{path}-journal"))
    for suffix in ("-wal", "-shm"):
        sidecar = plain_filesystem_path(Path(f"{path}{suffix}"))
        if sidecar.exists():
            raise BundleError("WAL sidecars are present. Do not remove them to force an export.")
    return path


def sequence(raw, item_type):
    try:
        result = json.loads(raw)
    except (TypeError, ValueError, RecursionError):
        raise BundleError("Malformed task metadata.") from None
    if not isinstance(result, list) or not all(isinstance(i, item_type) for i in result):
        raise BundleError("Malformed task metadata.")
    return result


def safe_text(value):
    if not isinstance(value, str):
        raise BundleError("Malformed text field.")
    return "".join(c if c in "\n\t" or unicodedata.category(c) not in {"Cc", "Cf", "Cs"}
                   else "\ufffd" for c in value.replace("\r\n", "\n"))


def known(value, choices):
    if value not in choices:
        raise BundleError("Unrecognized task metadata; this board may require a newer exporter.")
    return value


def read_bundle(data_dir, project, task_ids=(), details=False):
    if not isinstance(project, str) or not project.strip() or len(project) > 120:
        raise BundleError("Choose one nonempty project name of up to 120 characters.")
    ids = sorted(set(task_ids))
    if len(ids) > 250 or any(not isinstance(k, str) or not k or len(k) > 120 for k in ids):
        raise BundleError("Select at most 250 nonempty task IDs.")
    db = db_path(data_dir)
    reviews = {}  # newest five per task; project context and other projects are never exported
    evidence = {}
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=2)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
        conn.execute("PRAGMA trusted_schema=OFF")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("BEGIN")  # all SELECTs observe the same committed snapshot
        schema = conn.execute(
            "SELECT name, type, sql FROM sqlite_master WHERE name IN ('tasks','events','contexts')"
        ).fetchall()
        if len(schema) != 3 or any(r["type"] != "table" or not
                                    re.match(r"CREATE\s+TABLE\s", r["sql"], re.I) for r in schema):
            raise BundleError("Not a supported Agent HQ board (schema mismatch).")
        where = "t.project = ?"
        args = [project]
        if ids:
            where += " AND t.id IN (" + ",".join("?" for _ in ids) + ")"
            args.extend(ids)
        cols = "t.id,t.status,t.role,t.parent_id,t.depends_on,t.notes"
        if details:
            cols += ",t.title,t.description,t.result"
        rows = conn.execute(f"SELECT {cols} FROM tasks t WHERE {where} ORDER BY t.id", args).fetchall()
        if ids and len(rows) != len(ids):
            raise BundleError("One or more selected tasks do not exist in the selected project.")
        if not rows and project != "workspace" and not conn.execute(
                "SELECT 1 FROM contexts WHERE project=?", (project,)).fetchone():
            raise BundleError("Unknown project.")
        visible = {r["id"] for r in rows}
        event_cols = "e.task_id,e.time,e.action" + (",e.detail" if details else "")
        events = conn.execute(f"""SELECT {event_cols} FROM events e
            JOIN tasks t ON e.task_id=t.id WHERE {where}
            AND e.action IN ('accepted','changes','test','command') ORDER BY e.n DESC""", args)
        for ev in events:
            key, action = ev["task_id"], ev["action"]
            if action in ("accepted", "changes"):
                history = reviews.setdefault(key, [])
                if len(history) < REVIEW_LIMIT:
                    item = {"decision": action, "time": safe_text(ev["time"])}
                    if details:
                        item["note"] = safe_text(ev["detail"])
                    history.append(item)
            elif key not in evidence:
                report = {"kind": action, "time": safe_text(ev["time"]),
                          "outcome": None, "source": "agent_report"}
                if details:
                    report["summary"] = safe_text(ev["detail"])
                evidence[key] = report
        tasks = []
        for row in rows:
            key = row["id"]
            dep = set(sequence(row["depends_on"], str))
            parent = row["parent_id"]
            notes = sequence(row["notes"], dict)
            report = evidence.get(key)
            if report:
                # Outcomes are structured in recent notes. Do not infer
                # success from prose, from the review decision, or from a title.
                for note in reversed(notes):
                    if (note.get("time") == report["time"] and note.get("kind") == report["kind"]
                            and note.get("source") == "agent_report"):
                        if note.get("outcome") is not None:
                            report["outcome"] = known(note["outcome"], OUTCOMES)
                        if details:
                            report["summary"] = safe_text(note.get("text", ""))
                        break
            item = {
                "id": safe_text(key), "role": known(row["role"], ROLES),
                "status": known(row["status"], STATUSES),
                "depends_on_selected": [safe_text(i) for i in sorted(dep & visible)],
                "dependencies_outside_selection": len(dep - visible),
                "selected_parent": safe_text(parent) if parent in visible else None,
                "parent_outside_selection": parent is not None and parent not in visible,
                "recent_reviews": reviews.get(key, []), "latest_reported_evidence": report,
            }
            if details:
                item.update({k: safe_text(row[k]) for k in ("title", "description", "result")})
            tasks.append(item)
    return {"schema": SCHEMA, "warning": WARNING, "project": safe_text(project),
            "scope": "selected_tasks" if ids else "whole_project", "include_details": bool(details),
            "tasks": tasks}


def md_inline(value):
    # Escape authored Markdown/HTML and keep metadata on exactly one line.
    return re.sub(r"([\\\x60*_{}\[\]()#!|~])", r"\\\1",
                  value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                  .replace("\n", " ").replace("\t", " "))


def literal(label, value):
    if not value:
        return []
    return ["", label + ":", "", *("    " + line for line in value.split("\n")), ""]


def render(obj, fmt):
    if fmt == "json":
        return json.dumps(obj, ensure_ascii=False, indent=2) + "\n"
    if fmt != "markdown":
        raise BundleError("Unknown format.")
    lines = ["# Agent HQ handoff", "", WARNING, "", "Project: " + md_inline(obj["project"]),
             "Scope: " + obj["scope"] + "; tasks: " + str(len(obj["tasks"])),
             "Narrative details: " + ("included" if obj["include_details"] else "withheld"), ""]
    if not obj["tasks"]:
        lines.append("No tasks in this project.")
    for t in obj["tasks"]:
        lines += ["## Task " + md_inline(t["id"]), "", f"- Status: {t['status']} ({t['role']})",
                  "- Depends on in selection: " + (", ".join(map(md_inline, t["depends_on_selected"])) or "none"),
                  f"- Dependencies outside selection: {t['dependencies_outside_selection']}",
                  "- Parent: " + (md_inline(t["selected_parent"]) if t["selected_parent"] else
                                  "outside selection" if t["parent_outside_selection"] else "none")]
        if obj["include_details"]:
            for field in ("title", "description", "result"):
                lines += literal(field.title(), t[field])
        lines += ["", "Recent reviews (newest first, up to five):"]
        for review in t["recent_reviews"]:
            lines.append("- " + review["decision"] + " at " + md_inline(review["time"]))
            lines += literal("Review note", review.get("note"))
        if not t["recent_reviews"]:
            lines.append("- None recorded.")
        ev = t["latest_reported_evidence"]
        lines += ["", "Latest reported evidence (not independently verified):"]
        if ev is None:
            lines.append("- No command or test report recorded.")
        else:
            lines.append(f"- {ev['kind']} / {ev['outcome'] or 'outcome not recorded'} at "
                         + md_inline(ev["time"]))
            lines += literal("Report", ev.get("summary"))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, epilog=WARNING)
    parser.add_argument("--data-dir", required=True, help="existing local Agent HQ data directory")
    parser.add_argument("--project", required=True, help="one exact project name")
    parser.add_argument("--task", action="append", default=[], help="one task ID (repeat to select more)")
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    parser.add_argument("--include-details", action="store_true", help="include potentially private narrative text")
    parser.add_argument("--output", help="create a NEW local UTF-8 file outside the board directory")
    ns = parser.parse_args(argv)
    try:
        obj = read_bundle(ns.data_dir, ns.project, ns.task, ns.include_details)
        raw = render(obj, ns.format).encode("utf-8")
        if ns.output is None:
            sys.stdout.buffer.write(raw)
        else:
            output = plain_filesystem_path(local_path(ns.output))
            if output.resolve().is_relative_to(local_path(ns.data_dir).resolve()):
                raise BundleError("Choose an output path outside the board directory.")
            # Never clobber. Restrict new owner permissions on POSIX.
            with open(output, "xb", opener=lambda name, flags: os.open(name, flags, 0o600)) as sink:
                sink.write(raw)
        return 0
    except BundleError as exc:
        print("Error:", exc, file=sys.stderr)
    except FileExistsError:
        print("Error: output already exists; choose a new file.", file=sys.stderr)
    except sqlite3.Error:
        print("Error: unavailable, locked or incompatible board database.", file=sys.stderr)
    except OSError:
        print("Error: cannot read the local board or write the selected output.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

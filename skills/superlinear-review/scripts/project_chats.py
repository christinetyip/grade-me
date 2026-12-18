#!/usr/bin/env python3
"""Read only project-attributed conversational turns from local agent histories."""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
from urllib.parse import unquote, urlparse

PAGE = 12000
PART = 3000
SOURCES = ("codex", "claude", "gemini", "antigravity", "t3")
SKIP_PREFIXES = (
    "<environment_context>",
    "# AGENTS.md instructions for ",
    "<local-command-stdout>",
    "<system-reminder>",
)


def norm_path(value):
    return os.path.normcase(os.path.normpath(str(value)))


def resolve_project_roots(project):
    resolved = project.resolve()
    roots = {norm_path(project), norm_path(resolved)}
    try:
        proc = subprocess.run(
            ["git", "-C", str(resolved), "worktree", "list", "--porcelain"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                if line.startswith("worktree "):
                    wt = Path(line[len("worktree "):].strip())
                    roots.add(norm_path(wt))
                    if wt.exists():
                        roots.add(norm_path(wt.resolve()))
    except (OSError, subprocess.SubprocessError):
        pass
    return sorted(roots)


def matches_project(candidate, roots):
    if not isinstance(candidate, str) or not candidate.strip():
        return False
    path = Path(candidate.strip())
    if not path.is_absolute():
        return False
    variants = [norm_path(path)]
    try:
        variants.append(norm_path(path.resolve()))
    except OSError:
        pass
    sep = os.sep
    for cand in variants:
        for root in roots:
            if cand == root or cand.startswith(root + sep):
                return True
    return False


def uri_to_path(uri):
    if not isinstance(uri, str):
        return None
    if uri.startswith("file://"):
        parsed = urlparse(uri)
        path = unquote(parsed.path or "")
        if os.name == "nt" and re.match(r"^/[A-Za-z]:", path):
            path = path[1:]
        return path
    return uri if Path(uri).is_absolute() else None


def text_blocks(content):
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    parts = []
    for block in content:
        if isinstance(block, str):
            parts.append(block)
        elif isinstance(block, dict):
            text = block.get("text")
            btype = block.get("type")
            if isinstance(text, str) and (btype is None or btype in ("text", "input_text", "output_text")):
                parts.append(text)
    return "\n".join(parts)


def scrub(text):
    # Defense in depth only. Users should select histories safe for their agent.
    text = re.sub(
        r"-----BEGIN [^\n]*PRIVATE KEY-----.*?(?:-----END [^\n]*PRIVATE KEY-----|\Z)",
        "[key omitted]",
        text,
        flags=re.S,
    )
    text = re.sub(
        r"(?im)\b(?:authorization|token|password|api[_-]?key|secret)\s*[:=]\s*.+",
        "[credential omitted]",
        text,
    )
    return re.sub(r"\b(?:sk-|github_pat_|gh[pousr]_)[a-zA-Z0-9_-]{12,}", "[token omitted]", text)


def paginate_turns(turns_iter, start=None):
    count = size = turns = 0
    page = []
    for line_ref, role, raw_text in turns_iter:
        text = raw_text.strip()
        if not text or text.startswith(SKIP_PREFIXES):
            continue
        turns += 1
        if start is not None:
            text = scrub(text)
        for offset in range(0, len(text), PART):
            count += 1
            if start is None or count < start or size >= PAGE:
                continue
            fragment = text[offset:offset + PART]
            entry = dict(index=count, role=role, text=fragment)
            if line_ref is not None:
                entry["line"] = line_ref
            page.append(entry)
            size += len(fragment)
    if not count:
        return None
    result = dict(text_turns=turns)
    if start is not None:
        next_start = page[-1]["index"] + 1 if page and page[-1]["index"] < count else None
        result.update(page=page, next_start=next_start)
    return result


def session_key(source, identifier):
    return hashlib.sha256(f"{source}:{identifier}".encode("utf-8")).hexdigest()[:16]


def records(path):
    with path.open("r", encoding="utf-8-sig") as src:
        for line_num, line in enumerate(src, 1):
            if line.strip():
                row = json.loads(line)
                if not isinstance(row, dict):
                    raise ValueError("unsupported")
                yield line_num, row


def jsonl_message(row):
    if row.get("type") == "response_item":
        msg = row.get("payload")
        if not isinstance(msg, dict) or msg.get("type") != "message":
            return None
        source = "codex"
    elif row.get("type") in ("user", "assistant") and not row.get("isMeta"):
        msg = row.get("message")
        source = "claude"
    else:
        return None
    if not isinstance(msg, dict) or msg.get("role") not in ("user", "assistant"):
        return None
    text = text_blocks(msg.get("content")).strip()
    if not text or text.startswith(SKIP_PREFIXES):
        return None
    return source, msg["role"], text


def collect_jsonl(path, roots, start=None):
    """Buffer just one page. Discard immediately if a record contradicts scope."""
    matched = False
    detected_source = None
    count = size = turns = 0
    page = []
    for line, row in records(path):
        kind = row.get("type")
        payload = row.get("payload")
        codex = kind in ("session_meta", "turn_context") and isinstance(payload, dict)
        if codex:
            detected_source = "codex"
        cwd = payload.get("cwd") if codex else row.get("cwd")
        if cwd is not None:
            if not isinstance(cwd, str) or not Path(cwd).is_absolute():
                return "unknown_path", None, None
            if not matches_project(cwd, roots):
                return "other_or_mixed_root", None, None
            if codex or kind in ("user", "assistant"):
                matched = True
        item = jsonl_message(row)
        if not item:
            continue
        msg_source, role, text = item
        if detected_source is None:
            detected_source = msg_source
        turns += 1
        if start is not None:
            text = scrub(text)
        for offset in range(0, len(text), PART):
            count += 1
            if start is None or count < start or size >= PAGE:
                continue
            fragment = text[offset:offset + PART]
            page.append(dict(index=count, line=line, role=role, text=fragment))
            size += len(fragment)
    if not matched or not count:
        return "unsupported_or_empty", None, None
    result = dict(text_turns=turns)
    if start is not None:
        next_start = page[-1]["index"] + 1 if page and page[-1]["index"] < count else None
        result.update(page=page, next_start=next_start)
    return "matched", detected_source or "jsonl", result


def scan_jsonl_dir(base, roots, allowed_sources, target_session, start, results, skipped):
    if not base.is_dir() or base.is_symlink():
        return

    def denied(_):
        skipped["unreadable_directory"] += 1

    for folder, dirs, names in os.walk(base, onerror=denied, followlinks=False):
        root = Path(folder)
        dirs[:] = sorted(
            d for d in dirs
            if not (root / d).is_symlink()
            and d not in (".git", "node_modules", "subagents")
        )
        for name in sorted(names):
            path = root / name
            if path.suffix != ".jsonl" or path.is_symlink() or not path.is_file():
                continue
            if name in ("transcript.jsonl", "transcript_full.jsonl", "session_index.jsonl", "history.jsonl"):
                continue
            rel = str(path.relative_to(base))
            # Support both source-prefixed IDs and legacy relative-path IDs
            legacy_key = hashlib.sha256(rel.encode("utf-8")).hexdigest()[:16]
            prefixed_key = session_key("jsonl", f"{base}:{rel}")
            if target_session and target_session not in (prefixed_key, legacy_key):
                continue
            try:
                status, detected, result = collect_jsonl(
                    path, roots, start if target_session else None
                )
            except (OSError, ValueError, RecursionError):
                skipped["unreadable_or_invalid"] += 1
                continue
            if result is None:
                skipped[status] += 1
                continue
            if detected not in allowed_sources:
                continue
            key = legacy_key if target_session == legacy_key else prefixed_key
            results.append(dict(id=key, source=detected, **result))


def gemini_project_dirs(gemini_root, roots):
    matched = set()
    root_hashes = {hashlib.sha256(r.encode("utf-8")).hexdigest() for r in roots}
    projects_file = gemini_root / "projects.json"
    if projects_file.is_file() and not projects_file.is_symlink():
        try:
            data = json.loads(projects_file.read_text(encoding="utf-8-sig"))
            projects = data.get("projects") if isinstance(data, dict) else None
            if isinstance(projects, dict):
                for proj_path, slug in projects.items():
                    if isinstance(slug, str) and matches_project(proj_path, roots):
                        matched.add(slug)
        except (OSError, ValueError):
            pass

    for sub in ("tmp", "history"):
        container = gemini_root / sub
        if not container.is_dir() or container.is_symlink():
            continue
        try:
            entries = sorted(container.iterdir())
        except OSError:
            continue
        for entry in entries:
            if not entry.is_dir() or entry.is_symlink():
                continue
            if entry.name in root_hashes or entry.name in matched:
                matched.add(entry.name)
                continue
            marker = entry / ".project_root"
            if marker.is_file() and not marker.is_symlink():
                try:
                    if matches_project(marker.read_text(encoding="utf-8").strip(), roots):
                        matched.add(entry.name)
                except OSError:
                    pass
    return matched, root_hashes


def iter_gemini_turns(data):
    msgs = data.get("messages")
    if not isinstance(msgs, list):
        return
    for idx, msg in enumerate(msgs, 1):
        if not isinstance(msg, dict):
            continue
        raw_role = msg.get("type") or msg.get("role")
        if raw_role == "user":
            role = "user"
        elif raw_role in ("gemini", "model", "assistant"):
            role = "assistant"
        else:
            continue
        text = text_blocks(msg.get("content"))
        if text:
            yield idx, role, text


def scan_gemini(gemini_root, roots, target_session, start, results, skipped):
    if not gemini_root.is_dir() or gemini_root.is_symlink():
        return
    matched_names, root_hashes = gemini_project_dirs(gemini_root, roots)
    chat_files = []

    tmp_dir = gemini_root / "tmp"
    if tmp_dir.is_dir() and not tmp_dir.is_symlink():
        for name in sorted(matched_names):
            chats_dir = tmp_dir / name / "chats"
            if chats_dir.is_dir() and not chats_dir.is_symlink():
                chat_files.extend(sorted(chats_dir.glob("*.json")))

    # Also support direct --logs directory containing Gemini session JSON files
    direct_chats = gemini_root / "chats"
    if direct_chats.is_dir() and not direct_chats.is_symlink():
        marker = gemini_root / ".project_root"
        marker_ok = False
        if marker.is_file() and not marker.is_symlink():
            try:
                marker_ok = matches_project(marker.read_text(encoding="utf-8").strip(), roots)
            except OSError:
                pass
        for cf in sorted(direct_chats.glob("*.json")):
            chat_files.append((cf, marker_ok))

    seen_paths = set()
    for item in chat_files:
        if isinstance(item, tuple):
            path, pre_matched = item
        else:
            path, pre_matched = item, True
        if path in seen_paths or path.is_symlink() or not path.is_file():
            continue
        seen_paths.add(path)
        key = session_key("gemini", str(path))
        if target_session and target_session != key:
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            skipped["unreadable_or_invalid"] += 1
            continue
        if not isinstance(data, dict):
            skipped["unsupported_or_empty"] += 1
            continue
        if not pre_matched:
            phash = data.get("projectHash")
            if not (isinstance(phash, str) and phash in root_hashes):
                skipped["other_or_mixed_root"] += 1
                continue
        result = paginate_turns(iter_gemini_turns(data), start if target_session else None)
        if result is None:
            skipped["unsupported_or_empty"] += 1
            continue
        results.append(dict(id=key, source="gemini", **result))


def iter_antigravity_turns(transcript_path):
    for line_num, row in records(transcript_path):
        kind = row.get("type")
        content = row.get("content")
        if kind == "USER_INPUT" and isinstance(content, str):
            yield line_num, "user", content
        elif kind == "PLANNER_RESPONSE" and isinstance(content, str):
            yield line_num, "assistant", content


def scan_antigravity_dir(base_dir, roots, target_session, start, results, skipped):
    db_path = base_dir / "conversation_summaries.db"
    brain_dir = base_dir / "brain"
    if not db_path.is_file() or db_path.is_symlink() or not brain_dir.is_dir():
        return
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2.0)
    except sqlite3.Error:
        skipped["unreadable_or_invalid"] += 1
        return
    try:
        rows = con.execute(
            "SELECT conversation_id, title, workspace_uris FROM conversation_summaries"
        ).fetchall()
    except sqlite3.Error:
        skipped["unreadable_or_invalid"] += 1
        return
    finally:
        con.close()

    for conv_id, title, raw_uris in rows:
        if not isinstance(conv_id, str) or not conv_id:
            continue
        try:
            uris = json.loads(raw_uris) if isinstance(raw_uris, str) else []
        except ValueError:
            uris = []
        if not isinstance(uris, list):
            continue
        if not any(matches_project(uri_to_path(u), roots) for u in uris):
            continue
        transcript = brain_dir / conv_id / ".system_generated" / "logs" / "transcript.jsonl"
        if not transcript.is_file() or transcript.is_symlink():
            skipped["missing_transcript"] += 1
            continue
        key = session_key("antigravity", f"{base_dir}:{conv_id}")
        if target_session and target_session != key:
            continue
        try:
            result = paginate_turns(iter_antigravity_turns(transcript), start if target_session else None)
        except (OSError, ValueError, RecursionError):
            skipped["unreadable_or_invalid"] += 1
            continue
        if result is None:
            skipped["unsupported_or_empty"] += 1
            continue
        entry = dict(id=key, source="antigravity", **result)
        if isinstance(title, str) and title.strip():
            entry["title"] = title.strip()
        results.append(entry)


def iter_t3_v2_turns(con, thread_id):
    rows = con.execute(
        """
        SELECT role, payload_json, search_text
        FROM orchestration_v2_projection_messages
        WHERE thread_id = ?
        ORDER BY created_at ASC, rowid ASC
        """,
        (thread_id,),
    ).fetchall()
    for idx, (role, payload_json, search_text) in enumerate(rows, 1):
        if role not in ("user", "assistant"):
            continue
        text = ""
        if isinstance(payload_json, str):
            try:
                payload = json.loads(payload_json)
                if isinstance(payload, dict) and isinstance(payload.get("text"), str):
                    text = payload["text"]
            except ValueError:
                pass
        if not text and isinstance(search_text, str):
            text = search_text
        if text:
            yield idx, role, text


def iter_t3_v1_turns(con, thread_id):
    rows = con.execute(
        """
        SELECT role, text
        FROM projection_thread_messages
        WHERE thread_id = ?
        ORDER BY created_at ASC, rowid ASC
        """,
        (thread_id,),
    ).fetchall()
    for idx, (role, text) in enumerate(rows, 1):
        if role in ("user", "assistant") and isinstance(text, str) and text:
            yield idx, role, text


def scan_t3_db(db_path, roots, target_session, start, results, skipped):
    if not db_path.is_file() or db_path.is_symlink():
        return
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2.0)
    except sqlite3.Error:
        skipped["unreadable_or_invalid"] += 1
        return
    try:
        tables = {
            r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        if "projection_projects" not in tables:
            return
        cols = {
            r[1] for r in con.execute("PRAGMA table_info(projection_projects)")
        }
        has_tracked = "tracked_folders_json" in cols
        select_sql = (
            "SELECT project_id, workspace_root, tracked_folders_json FROM projection_projects WHERE deleted_at IS NULL"
            if has_tracked else
            "SELECT project_id, workspace_root, '[]' FROM projection_projects WHERE deleted_at IS NULL"
        )
        project_ids = []
        for pid, ws_root, tracked_json in con.execute(select_sql).fetchall():
            matched = matches_project(ws_root, roots)
            if not matched and isinstance(tracked_json, str):
                try:
                    for item in json.loads(tracked_json):
                        if isinstance(item, dict) and matches_project(item.get("path"), roots):
                            matched = True
                            break
                except ValueError:
                    pass
            if matched:
                project_ids.append(pid)
        if not project_ids:
            return

        placeholders = ",".join("?" for _ in project_ids)
        seen_threads = set()

        if {"orchestration_v2_projection_threads", "orchestration_v2_projection_messages"} <= tables:
            trows = con.execute(
                f"SELECT thread_id, title FROM orchestration_v2_projection_threads "
                f"WHERE deleted_at IS NULL AND project_id IN ({placeholders}) ORDER BY created_at ASC",
                project_ids,
            ).fetchall()
            for tid, title in trows:
                seen_threads.add(tid)
                key = session_key("t3", f"{db_path}:{tid}")
                if target_session and target_session != key:
                    continue
                result = paginate_turns(iter_t3_v2_turns(con, tid), start if target_session else None)
                if result is None:
                    skipped["unsupported_or_empty"] += 1
                    continue
                entry = dict(id=key, source="t3", **result)
                if isinstance(title, str) and title.strip():
                    entry["title"] = title.strip()
                results.append(entry)

        if {"projection_threads", "projection_thread_messages"} <= tables:
            trows = con.execute(
                f"SELECT thread_id, title FROM projection_threads "
                f"WHERE deleted_at IS NULL AND project_id IN ({placeholders}) ORDER BY created_at ASC",
                project_ids,
            ).fetchall()
            for tid, title in trows:
                if tid in seen_threads:
                    continue
                key = session_key("t3", f"{db_path}:{tid}")
                if target_session and target_session != key:
                    continue
                result = paginate_turns(iter_t3_v1_turns(con, tid), start if target_session else None)
                if result is None:
                    skipped["unsupported_or_empty"] += 1
                    continue
                entry = dict(id=key, source="t3", **result)
                if isinstance(title, str) and title.strip():
                    entry["title"] = title.strip()
                results.append(entry)
    except sqlite3.Error:
        skipped["unreadable_or_invalid"] += 1
    finally:
        con.close()


def default_antigravity_dirs(home):
    dirs = [home / ".gemini" / "antigravity", home / ".gemini" / "antigravity-cli"]
    t3_agy = home / ".t3" / "userdata" / "providers" / "antigravity"
    if t3_agy.is_dir() and not t3_agy.is_symlink():
        try:
            for child in sorted(t3_agy.iterdir()):
                acp = child / "antigravity-acp"
                if acp.is_dir() and not acp.is_symlink():
                    dirs.append(acp)
        except OSError:
            pass
    return dirs


def inspect(project, logs_list=None, sources=None, session=None, start=1):
    if not project.is_dir() or start < 1:
        raise ValueError("Use an existing project folder and a positive start.")
    resolved_project = project.resolve()
    home = Path.home().resolve()
    if resolved_project in (home, Path(resolved_project.anchor)):
        raise ValueError("Select a specific project folder, not home or filesystem root.")

    allowed = set(sources) if sources else set(SOURCES)
    roots = resolve_project_roots(resolved_project)
    results = []
    skipped = Counter()
    checked = []

    if logs_list:
        for raw_logs in logs_list:
            logs = raw_logs.resolve()
            if not logs.is_dir():
                raise ValueError(f"Logs folder does not exist: {logs}")
            if logs in (home, Path(logs.anchor)):
                raise ValueError("Select a specific session folder.")
            checked.append(str(logs))
            if allowed & {"codex", "claude"}:
                scan_jsonl_dir(logs, roots, allowed, session, start, results, skipped)
            if "gemini" in allowed:
                scan_gemini(logs, roots, session, start, results, skipped)
            if "antigravity" in allowed:
                scan_antigravity_dir(logs, roots, session, start, results, skipped)
            if "t3" in allowed:
                scan_t3_db(logs / "statev2.sqlite", roots, session, start, results, skipped)
    else:
        if "codex" in allowed:
            for d in (home / ".codex" / "sessions", home / ".codex" / "archived_sessions"):
                if d.is_dir():
                    checked.append("codex")
                    scan_jsonl_dir(d, roots, {"codex"}, session, start, results, skipped)
        if "claude" in allowed:
            d = home / ".claude" / "projects"
            if d.is_dir():
                checked.append("claude")
                scan_jsonl_dir(d, roots, {"claude"}, session, start, results, skipped)
        if "gemini" in allowed:
            d = home / ".gemini"
            if d.is_dir():
                checked.append("gemini")
                scan_gemini(d, roots, session, start, results, skipped)
        if "antigravity" in allowed:
            for d in default_antigravity_dirs(home):
                if d.is_dir():
                    checked.append("antigravity")
                    scan_antigravity_dir(d, roots, session, start, results, skipped)
        if "t3" in allowed:
            db = home / ".t3" / "userdata" / "statev2.sqlite"
            if db.is_file():
                checked.append("t3")
                scan_t3_db(db, roots, session, start, results, skipped)

    if session and len(results) != 1:
        raise ValueError("No unique matching session. Index this project again.")
    return dict(
        sources_checked=sorted(set(checked)),
        sessions=results,
        skipped=dict(skipped),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--logs", action="append", type=Path, help="Optional local session folder (repeatable)")
    parser.add_argument("--source", action="append", choices=SOURCES, help="Limit to specific agent source(s)")
    parser.add_argument("--session", help="Local ID from the index")
    parser.add_argument("--start", type=int, default=1, help="1-based text fragment index")
    args = parser.parse_args()
    try:
        report = inspect(
            args.project,
            logs_list=args.logs,
            sources=args.source,
            session=args.session,
            start=args.start,
        )
    except ValueError as exc:
        sys.exit(str(exc))
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()

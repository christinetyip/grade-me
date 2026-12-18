#!/usr/bin/env python3
"""Read only selected, project-attributed conversational turns from local JSONL."""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import sys

PAGE = 12000
PART = 3000


def text_blocks(content):
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "\n".join(b["text"] for b in content if isinstance(b, dict)
                     and b.get("type") in ("text", "input_text", "output_text")
                     and isinstance(b.get("text"), str))


def scrub(text):
    # Defense in depth only. Users should select histories safe for their agent.
    text = re.sub(r"-----BEGIN [^\n]*PRIVATE KEY-----.*?(?:-----END [^\n]*PRIVATE KEY-----|\Z)",
                  "[key omitted]", text, flags=re.S)
    text = re.sub(r"(?im)\b(?:authorization|token|password|api[_-]?key|secret)\s*[:=]\s*.+",
                  "[credential omitted]", text)
    return re.sub(r"\b(?:sk-|github_pat_|gh[pousr]_)[a-zA-Z0-9_-]{12,}", "[token omitted]", text)


def records(path):
    with path.open("r", encoding="utf-8-sig") as src:
        for line_num, line in enumerate(src, 1):
            if line.strip():
                row = json.loads(line)
                if not isinstance(row, dict):
                    raise ValueError("unsupported")
                yield line_num, row


def message(row):
    if row.get("type") == "response_item":
        msg = row.get("payload")
        if not isinstance(msg, dict) or msg.get("type") != "message":
            return None
    elif row.get("type") in ("user", "assistant") and not row.get("isMeta"):
        msg = row.get("message")
    else:
        return None
    if not isinstance(msg, dict) or msg.get("role") not in ("user", "assistant"):
        return None
    text = text_blocks(msg.get("content")).strip()
    if not text or text.startswith(("<environment_context>", "# AGENTS.md instructions for ",
                                    "<local-command-stdout>", "<system-reminder>")):
        return None
    return msg["role"], text


def collect(path, project, start=None):
    """Buffer just one page. Discard it if a later record contradicts scope."""
    matched = False
    count = size = turns = 0
    page = []
    for line, row in records(path):
        kind = row.get("type")
        payload = row.get("payload")
        codex = kind in ("session_meta", "turn_context") and isinstance(payload, dict)
        cwd = payload.get("cwd") if codex else row.get("cwd")
        if cwd is not None:
            if not isinstance(cwd, str) or not Path(cwd).is_absolute():
                return "unknown_path", None
            if os.path.normcase(os.path.normpath(cwd)) != os.path.normcase(str(project)):
                return "other_or_mixed_root", None
            if codex or kind in ("user", "assistant"):
                matched = True
        item = message(row)
        if not item:
            continue
        role, text = item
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
        return "unsupported_or_empty", None
    result = dict(text_turns=turns)
    if start is not None:
        result.update(page=page, next_start=count_next(page, count))
    return "matched", result


def count_next(page, count):
    if page and page[-1]["index"] < count:
        return page[-1]["index"] + 1
    return None


def inspect(project, logs, session=None, start=1):
    if not project.is_dir() or not logs.is_dir() or start < 1:
        raise ValueError("Use existing folders and a positive start.")
    if logs in (Path.home(), Path(logs.anchor)):
        raise ValueError("Select a specific session folder.")
    results = []
    skipped = Counter()

    def denied(_):
        skipped["unreadable_directory"] += 1

    for folder, dirs, names in os.walk(logs, onerror=denied, followlinks=False):
        root = Path(folder)
        dirs[:] = sorted(d for d in dirs if not (root / d).is_symlink()
                         and d not in (".git", "node_modules", "subagents"))
        for name in sorted(names):
            path = root / name
            if path.suffix != ".jsonl" or path.is_symlink() or not path.is_file():
                continue
            key = hashlib.sha256(str(path.relative_to(logs)).encode()).hexdigest()[:16]
            if session and session != key:
                continue
            try:
                status, result = collect(path, project, start if session else None)
            except (OSError, ValueError, RecursionError):
                skipped["unreadable_or_invalid"] += 1
                continue
            if result is None:
                skipped[status] += 1
            else:
                results.append(dict(id=key, **result))
    if session and len(results) != 1:
        raise ValueError("No unique matching session. Index this folder again.")
    return dict(sessions=results, skipped=dict(skipped))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--logs", required=True, type=Path)
    parser.add_argument("--session", help="Local ID from the index")
    parser.add_argument("--start", type=int, default=1, help="1-based text fragment index")
    args = parser.parse_args()
    try:
        report = inspect(args.project.resolve(), args.logs.resolve(), args.session, args.start)
    except ValueError as exc:
        sys.exit(str(exc))
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()

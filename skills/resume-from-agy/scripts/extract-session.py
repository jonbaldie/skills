#!/usr/bin/env python3
"""Extract a resume brief from an Antigravity (agy) session."""

from __future__ import annotations

import argparse
try:
    import fcntl
except ImportError:
    fcntl = None
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse


FILE_PATH_KEYS = (
    "Path",
    "path",
    "file_path",
    "filePath",
    "TargetFile",
    "AbsolutePath",
    "filename",
)
SEARCH_ONLY_TOOLS = {
    "run_command",
    "search_web",
    "grep_search",
    "find_by_name",
    "list_dir",
    "glob",
    "grep",
    "bash",
    "manage_task",
    "manage_subagents",
    "invoke_subagent",
    "define_subagent",
    "send_message",
    "schedule",
    "update_steps",
    "ask_question",
    "swarm",
}
LIMIT_SNIPPETS = (
    "rate limit",
    "usage limit",
    "session limit",
    "quota",
    "context length",
    "resource exhausted",
)
RECOVERABLE_TYPES = {"USER_INPUT", "PLANNER_RESPONSE", "CHECKPOINT"}


class _SnapshotConnection(sqlite3.Connection):
    def close(self) -> None:
        try:
            super().close()
        finally:
            self.snapshot_dir.cleanup()


class UnsafeSnapshotError(sqlite3.OperationalError):
    pass


def app_data_dirs(override: str | None = None) -> list[Path]:
    if override:
        return [Path(override).expanduser()]
    env = os.environ.get("ANTIGRAVITY_APP_DATA_DIR")
    if env:
        return [Path(env).expanduser()]
    home = Path.home()
    candidates = [
        home / ".gemini" / "antigravity-cli",
        home / ".gemini" / "antigravity",
    ]
    existing = [p for p in candidates if p.is_dir()]
    return existing or [candidates[0]]


def physical_path(path: str) -> str:
    try:
        return str(Path(path).expanduser().resolve())
    except OSError:
        return str(Path(path).expanduser())


def uri_to_path(uri: Any) -> str | None:
    if not isinstance(uri, str) or not uri.strip():
        return None
    raw = uri.strip()
    if raw.startswith("file://"):
        parsed = urlparse(raw)
        if parsed.scheme != "file":
            return None
        path = unquote(parsed.path)
        if parsed.netloc and parsed.netloc not in {"", "localhost"}:
            path = f"//{parsed.netloc}{path}"
        return path or None
    if raw.startswith("/"):
        return raw
    return None


def parse_workspace_uris(raw: Any) -> list[str]:
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, str) and raw.strip():
        try:
            decoded = json.loads(raw)
            items = decoded if isinstance(decoded, list) else [raw]
        except json.JSONDecodeError:
            items = [raw]
    else:
        return []
    out: list[str] = []
    for item in items:
        path = uri_to_path(item)
        if path and path not in out:
            out.append(path)
    return out


def _extract_protobuf_file_uris(blob: bytes) -> list[str]:
    """Extract file:// URIs from protobuf length-delimited fields, with regex fallback."""
    out: list[str] = []

    def add_uri(raw_bytes: bytes) -> None:
        decoded = uri_to_path(raw_bytes.decode("utf-8", errors="ignore"))
        if decoded and decoded not in out:
            out.append(decoded)

    def scan_proto(buf: bytes, depth: int = 0) -> bool:
        if depth > 6 or not buf:
            return False
        i = 0
        n = len(buf)
        parsed_any = False
        while i < n:
            # Read varint key
            shift = 0
            key = 0
            start = i
            while i < n and shift <= 63:
                b = buf[i]
                i += 1
                key |= (b & 0x7F) << shift
                if not (b & 0x80):
                    break
                shift += 7
            else:
                return False
            wire = key & 7
            field = key >> 3
            if field == 0:
                return False
            if wire == 0:  # varint
                shift = 0
                while i < n and shift <= 63:
                    b = buf[i]
                    i += 1
                    if not (b & 0x80):
                        break
                    shift += 7
                else:
                    return False
                parsed_any = True
            elif wire == 1:  # 64-bit
                if i + 8 > n:
                    return False
                i += 8
                parsed_any = True
            elif wire == 2:  # length-delimited
                shift = 0
                length = 0
                while i < n and shift <= 63:
                    b = buf[i]
                    i += 1
                    length |= (b & 0x7F) << shift
                    if not (b & 0x80):
                        break
                    shift += 7
                else:
                    return False
                if i + length > n:
                    return False
                chunk = buf[i : i + length]
                i += length
                parsed_any = True
                if chunk.startswith(b"file://"):
                    add_uri(chunk)
                elif b"file://" in chunk:
                    scan_proto(chunk, depth + 1)
            elif wire == 5:  # 32-bit
                if i + 4 > n:
                    return False
                i += 4
                parsed_any = True
            else:
                return False
            if i == start:
                return False
        return parsed_any and i == n

    scan_proto(blob)
    if not out:
        for match in re.finditer(
            rb"file://([^\x00-\x1f\"<>|]+?)(?=(?:[\x00-\x1f\"<>|]|file://|$))",
            blob,
        ):
            add_uri(b"file://" + match.group(1))
    return out


def open_sqlite_ro(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise FileNotFoundError(str(path))
    if fcntl is None:
        raise UnsafeSnapshotError(
            "Cannot safely lock SQLite database on this platform"
        )
    resolved = path.resolve()
    wal = Path(str(resolved) + "-wal")
    journal = Path(str(resolved) + "-journal")
    snapshot = tempfile.TemporaryDirectory(prefix="resume-agy-sqlite-")
    try:
        copy = Path(snapshot.name) / "snapshot.db"
        copy_wal = Path(str(copy) + "-wal")

        def state(file: Path) -> tuple | None:
            try:
                st = file.stat()
                return (
                    st.st_dev,
                    st.st_ino,
                    st.st_size,
                    st.st_mtime_ns,
                    st.st_ctime_ns,
                )
            except FileNotFoundError:
                return None

        for _ in range(3):
            with resolved.open("rb") as source:
                try:
                    fcntl.lockf(source, fcntl.LOCK_SH | fcntl.LOCK_NB, 1, 0x40000000)
                    fcntl.lockf(source, fcntl.LOCK_SH | fcntl.LOCK_NB, 510, 0x40000002)
                    fcntl.lockf(source, fcntl.LOCK_UN, 1, 0x40000000)
                except OSError as exc:
                    raise UnsafeSnapshotError(
                        f"Database is locked: {resolved}"
                    ) from exc
                before = (state(resolved), state(wal))
                st = os.fstat(source.fileno())
                if before[0] != (
                    st.st_dev,
                    st.st_ino,
                    st.st_size,
                    st.st_mtime_ns,
                    st.st_ctime_ns,
                ):
                    continue
                journal_before = state(journal)
                if journal_before is not None:
                    try:
                        with journal.open("rb") as journal_file:
                            header = journal_file.read(28)
                    except FileNotFoundError:
                        continue
                    if header != b"" and header != bytes(28):
                        raise UnsafeSnapshotError(
                            f"Rollback journal present; cannot safely copy: {resolved}"
                        )
                copy_wal.unlink(missing_ok=True)
                with copy.open("wb") as target:
                    shutil.copyfileobj(source, target)
                try:
                    if before[1] is not None:
                        shutil.copyfile(wal, copy_wal)
                except FileNotFoundError:
                    continue
                if journal_before != state(journal):
                    raise UnsafeSnapshotError(
                        f"Rollback journal changed while copying: {resolved}"
                    )
                if before == (state(resolved), state(wal)):
                    break
        else:
            raise sqlite3.OperationalError(f"Database changed while copying: {resolved}")

        conn = sqlite3.connect(
            copy.resolve().as_uri() + "?mode=ro",
            uri=True,
            timeout=15.0,
            factory=_SnapshotConnection,
        )
        try:
            conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
        except sqlite3.OperationalError:
            sqlite3.Connection.close(conn)
            if copy_wal.exists():
                raise
            conn = sqlite3.connect(
                copy.resolve().as_uri() + "?mode=ro&immutable=1",
                uri=True,
                timeout=15.0,
                factory=_SnapshotConnection,
            )
            conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
        conn.snapshot_dir = snapshot
    except BaseException:
        snapshot.cleanup()
        raise
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 15000")
    conn.execute("PRAGMA query_only = ON")
    return conn


def transcript_path_for(root: Path, sid: str) -> Path:
    return root / "brain" / sid / ".system_generated" / "logs" / "transcript.jsonl"


def conversation_db_for(root: Path, sid: str) -> Path:
    return root / "conversations" / f"{sid}.db"


def _merge_record(
    records: dict[str, dict[str, Any]],
    cid: str,
    *,
    title: str = "",
    workspaces: list[str] | None = None,
    status: str = "",
    is_subagent: bool = False,
    archived: bool = False,
) -> None:
    key = cid.lower()
    rec = records.setdefault(
        key,
        {
            "session_id": cid,
            "title": "",
            "workspaces": [],
            "status": "",
            "is_subagent": False,
            "archived": False,
        },
    )
    if title and not rec["title"]:
        rec["title"] = title
    if status and not rec["status"]:
        rec["status"] = status
    if is_subagent:
        rec["is_subagent"] = True
    if archived:
        rec["archived"] = True
    for ws in workspaces or []:
        if ws and ws not in rec["workspaces"]:
            rec["workspaces"].append(ws)


def load_summary_metadata(root: Path) -> dict[str, dict[str, Any]]:
    """Load and merge per-conversation metadata from summaries DB and caches."""
    records: dict[str, dict[str, Any]] = {}
    archived_ids: set[str] = set()

    db_path = root / "conversation_summaries.db"
    if db_path.is_file():
        try:
            conn = open_sqlite_ro(db_path)
        except (OSError, sqlite3.Error):
            conn = None
        if conn is not None:
            try:
                tables = {
                    row[0]
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')"
                    )
                }
                if "conversations_fts" in tables:
                    try:
                        for row in conn.execute(
                            "SELECT conversation_id FROM conversations_fts "
                            "WHERE chunk_index = -1 AND archived = 1"
                        ):
                            cid = row[0]
                            if isinstance(cid, str) and cid:
                                archived_ids.add(cid)
                    except sqlite3.Error:
                        pass

                if "conversation_summaries" in tables:
                    cols = {
                        row[1]
                        for row in conn.execute(
                            "PRAGMA table_info(conversation_summaries)"
                        )
                    }
                    wanted = [
                        c
                        for c in (
                            "conversation_id",
                            "title",
                            "workspace_uris",
                            "status",
                            "parent_conversation_id",
                            "nesting_depth",
                        )
                        if c in cols
                    ]
                    if "conversation_id" in wanted:
                        sql = f"SELECT {', '.join(wanted)} FROM conversation_summaries"
                        for row in conn.execute(sql):
                            cid = row["conversation_id"]
                            if not isinstance(cid, str) or not cid:
                                continue
                            keys = set(row.keys())
                            workspaces = (
                                parse_workspace_uris(row["workspace_uris"])
                                if "workspace_uris" in keys
                                else []
                            )
                            parent = (
                                str(row["parent_conversation_id"] or "").strip()
                                if "parent_conversation_id" in keys
                                else ""
                            )
                            depth = (
                                int(row["nesting_depth"] or 0)
                                if "nesting_depth" in keys
                                else 0
                            )
                            _merge_record(
                                records,
                                cid,
                                title=(row["title"] or "").strip() if "title" in keys else "",
                                workspaces=workspaces,
                                status=(row["status"] or "").strip() if "status" in keys else "",
                                is_subagent=bool(parent) or depth > 0,
                                archived=cid in archived_ids,
                            )
            except sqlite3.Error:
                pass
            finally:
                conn.close()

    # Always merge cache/conversation_metadata.json per conversation ID so
    # entries missing from a partially populated summaries DB keep title,
    # workspaces, and parent/subagent status.
    meta_json = root / "cache" / "conversation_metadata.json"
    if meta_json.is_file():
        try:
            data = json.loads(meta_json.read_text(errors="replace"))
        except (OSError, json.JSONDecodeError):
            data = None
        convs = data.get("conversations") if isinstance(data, dict) else None
        if isinstance(convs, dict):
            for cid, entry in convs.items():
                if not isinstance(cid, str) or not isinstance(entry, dict):
                    continue
                summary = entry.get("summary")
                if not isinstance(summary, dict):
                    summary = {}
                parent = str(
                    summary.get("ParentConversationID")
                    or summary.get("parentConversationId")
                    or ""
                ).strip()
                depth = 0
                try:
                    depth = int(
                        summary.get("NestingDepth")
                        or summary.get("nestingDepth")
                        or 0
                    )
                except (TypeError, ValueError):
                    depth = 0
                _merge_record(
                    records,
                    cid,
                    title=str(summary.get("Title") or "").strip(),
                    workspaces=parse_workspace_uris(summary.get("WorkspaceURIs")),
                    status=str(summary.get("Status") or "").strip(),
                    is_subagent=bool(parent) or depth > 0,
                    archived=bool(summary.get("Archived")),
                )

    for rel in (
        Path("cache") / "last_conversations.json",
        Path("cache") / "projects.json",
    ):
        cache_path = root / rel
        if not cache_path.is_file():
            continue
        try:
            data = json.loads(cache_path.read_text(errors="replace"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        for cwd_key, cid in data.items():
            if not isinstance(cwd_key, str) or not isinstance(cid, str) or not cid:
                continue
            _merge_record(records, cid, workspaces=[cwd_key])

    for cid in archived_ids:
        _merge_record(records, cid, archived=True)

    return records


def active_conversation_ids() -> set[str]:
    ids: set[str] = set()
    for var in ("ANTIGRAVITY_CONVERSATION_ID", "ANTIGRAVITY_ROOT_CONVERSATION_ID"):
        val = (os.environ.get(var) or "").strip()
        if val:
            ids.add(val.lower())
    return ids


def _as_bytes(val: Any) -> bytes:
    if isinstance(val, (bytes, bytearray)):
        return bytes(val)
    if isinstance(val, memoryview):
        return val.tobytes()
    if isinstance(val, str):
        return val.encode("utf-8", errors="ignore")
    return b""


def _has_valid_tool_call(calls: Any) -> bool:
    return isinstance(calls, list) and any(
        isinstance(tc, dict)
        and isinstance(tc.get("name"), str)
        and bool(tc["name"].strip())
        for tc in calls
    )


def _record_is_truncated(obj: dict[str, Any]) -> bool:
    trunc = obj.get("truncated_fields")
    return (
        isinstance(obj.get("step_index"), int)
        and isinstance(trunc, list)
        and any(isinstance(f, str) and f in {"content", "tool_calls"} for f in trunc)
    )


def _record_has_content(obj: dict[str, Any]) -> bool:
    kind = obj.get("type")
    if not isinstance(kind, str):
        return False
    if kind == "USER_INPUT":
        content = obj.get("content")
        return isinstance(content, str) and bool(clean_user_content(content))
    if kind == "CHECKPOINT":
        content = obj.get("content")
        return isinstance(content, str) and bool(content.strip())
    if kind == "PLANNER_RESPONSE":
        content = obj.get("content")
        if isinstance(content, str) and content.strip():
            return True
        return _has_valid_tool_call(obj.get("tool_calls"))
    return False


def _db_has_content(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        conn = open_sqlite_ro(path)
    except (OSError, sqlite3.Error):
        return False
    try:
        rows = conn.execute(
            "SELECT step_payload, task_details, render_info FROM steps ORDER BY idx"
        )
        for row in rows:
            for cell in row:
                blob = _as_bytes(cell)
                if not blob:
                    continue
                for match in re.findall(rb"[\x20-\x7e]{12,}", blob):
                    text = match.decode("ascii", errors="ignore").strip()
                    if text.startswith(("file://", "http")):
                        continue
                    if re.fullmatch(r"[A-Za-z0-9+/=_-]{20,}", text):
                        continue
                    if len(text) > 40 and " " in text:
                        return True
    except sqlite3.Error:
        return False
    finally:
        conn.close()
    return False


def _jsonl_has_content(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        if path.stat().st_size == 0:
            return False
        truncated_candidates: list[tuple[int, dict[str, Any]]] = []
        with path.open(errors="replace") as fh:
            for line_no, line in enumerate(fh):
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(obj, dict):
                    continue
                kind = obj.get("type")
                if not isinstance(kind, str) or kind not in RECOVERABLE_TYPES:
                    continue
                if _record_is_truncated(obj):
                    truncated_candidates.append((line_no, obj))
                    continue
                if _record_has_content(obj):
                    return True
        if truncated_candidates:
            needed_steps = {obj["step_index"] for _, obj in truncated_candidates}
            needed_lines = {line_no for line_no, _ in truncated_candidates}
            by_line, by_step = _load_full_overrides(path, needed_steps, needed_lines)
            for line_no, obj in truncated_candidates:
                resolved = _resolve_full_record(line_no, obj, by_line, by_step)
                if _record_has_content(resolved):
                    return True
    except OSError:
        return False
    return False


def _merge_summary_maps(roots: list[Path]) -> dict[str, dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for root in roots:
        if not root.is_dir():
            continue
        for rec in load_summary_metadata(root).values():
            _merge_record(
                merged,
                rec.get("session_id") or "",
                title=rec.get("title") or "",
                workspaces=list(rec.get("workspaces") or []),
                status=rec.get("status") or "",
                is_subagent=bool(rec.get("is_subagent")),
                archived=bool(rec.get("archived")),
            )
    return merged


def discover_candidates(roots: list[Path]) -> list[dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}
    meta_map = _merge_summary_maps(roots)

    for root in roots:
        if not root.is_dir():
            continue

        disk_by_key: dict[str, dict[str, Any]] = {}
        brain_dir = root / "brain"
        if brain_dir.is_dir():
            for tf in brain_dir.glob("*/.system_generated/logs/transcript.jsonl"):
                if tf.is_file():
                    sid = tf.parents[2].name
                    entry = disk_by_key.setdefault(
                        sid.lower(), {"sid": sid, "jsonl": [], "db": []}
                    )
                    entry["jsonl"].append((sid, tf))
        convs_dir = root / "conversations"
        if convs_dir.is_dir():
            for db in convs_dir.glob("*.db"):
                if db.is_file():
                    sid = db.stem
                    entry = disk_by_key.setdefault(
                        sid.lower(), {"sid": sid, "jsonl": [], "db": []}
                    )
                    entry["db"].append((sid, db))

        for sid_key in sorted(disk_by_key):
            entry = disk_by_key[sid_key]
            jsonl_hits = sorted(
                entry["jsonl"],
                key=lambda item: item[1].stat().st_mtime if item[1].is_file() else 0.0,
                reverse=True,
            )
            db_hits = sorted(
                entry["db"],
                key=lambda item: item[1].stat().st_mtime if item[1].is_file() else 0.0,
                reverse=True,
            )
            usable_jsonl = next(
                (item for item in jsonl_hits if _jsonl_has_content(item[1])), None
            )
            usable_db = next(
                (item for item in db_hits if _db_has_content(item[1])), None
            )
            if usable_jsonl is not None:
                sid, primary = usable_jsonl
                fmt = "jsonl"
                fallback_db = usable_db[1] if usable_db is not None else (db_hits[0][1] if db_hits else None)
                usable = True
            elif usable_db is not None:
                sid, primary = usable_db
                fmt = "db"
                fallback_db = None
                usable = True
            elif jsonl_hits:
                sid, primary = jsonl_hits[0]
                fmt = "jsonl"
                fallback_db = db_hits[0][1] if db_hits else None
                usable = False
            elif db_hits:
                sid, primary = db_hits[0]
                fmt = "db"
                fallback_db = None
                usable = False
            else:
                continue
            try:
                file_mtime = primary.stat().st_mtime
            except OSError:
                continue
            rank = (1 if usable else 0, 1 if fmt == "jsonl" else 0, file_mtime)
            prev = by_id.get(sid_key)
            if prev is not None:
                prev_rank = (
                    1 if prev["usable"] else 0,
                    1 if prev["format"] == "jsonl" else 0,
                    prev["mtime"],
                )
                if prev_rank >= rank:
                    continue
            rec = meta_map.get(sid_key) or {}
            by_id[sid_key] = {
                "session_id": sid,
                "path": primary,
                "format": fmt,
                "fallback_db": fallback_db,
                "usable": usable,
                "mtime": file_mtime,
                "title": rec.get("title") or None,
                "workspaces": list(rec.get("workspaces") or []),
                "status": rec.get("status") or None,
                "is_subagent": bool(rec.get("is_subagent")),
                "archived": bool(rec.get("archived")),
            }

    return list(by_id.values())


def match_query_tier(query: str, cand: dict[str, Any]) -> int | None:
    q = query.strip()
    if not q:
        return None
    q_low = q.lower()
    sid = cand["session_id"]
    sid_low = sid.lower()
    title = (cand.get("title") or "").strip()
    title_low = title.lower()

    if sid_low == q_low:
        return 0
    if sid_low.startswith(q_low):
        return 1
    if q_low in sid_low:
        return 2
    if title and title_low == q_low:
        return 3
    if title and q_low in title_low:
        return 4
    return None


def cwd_matches(cand: dict[str, Any], cwd: str, cwd_resolved: str) -> str | None:
    for ws in cand.get("workspaces") or []:
        if ws in {cwd, cwd_resolved} or physical_path(ws) == cwd_resolved:
            return ws
    return None


def pick_workspace(workspaces: list[str], preferred_cwd: str | None) -> str | None:
    if not workspaces:
        return None
    if preferred_cwd:
        pref_r = physical_path(preferred_cwd)
        for ws in workspaces:
            if ws in {preferred_cwd, pref_r} or physical_path(ws) == pref_r:
                return ws
    return workspaces[0]


def resolve_session(
    cwd: str,
    session_id: str | None,
    roots: list[Path],
) -> dict[str, Any]:
    existing_roots = [r for r in roots if r.is_dir()]
    if not existing_roots:
        raise SystemExit(
            f"No Antigravity data directory found (looked for {roots[0]})"
        )

    candidates = discover_candidates(existing_roots)
    if not candidates:
        listed = ", ".join(str(r) for r in existing_roots)
        raise SystemExit(f"No Antigravity sessions found under {listed}")

    if session_id is not None:
        sid_query = session_id.strip()
        if not sid_query:
            raise SystemExit("Session id cannot be blank")
        meta_map = _merge_summary_maps(existing_roots)
        exact_on_disk = any(
            c["session_id"].lower() == sid_query.lower() for c in candidates
        )
        if not exact_on_disk and sid_query.lower() in meta_map:
            raise SystemExit(
                f"Antigravity session {sid_query} is indexed but has no transcript or database on disk"
            )
        ranked: list[tuple[tuple[int, int, int, int, float], dict[str, Any]]] = []
        for cand in candidates:
            tier = match_query_tier(sid_query, cand)
            if tier is None:
                continue
            if tier > 0 and not cand["usable"]:
                continue
            key = (
                tier,
                0 if cand["usable"] else 1,
                1 if cand["is_subagent"] else 0,
                1 if cand["archived"] else 0,
                -cand["mtime"],
            )
            ranked.append((key, cand))
        if not ranked:
            raise SystemExit(
                f"No Antigravity session found for id/title: {sid_query}"
            )
        ranked.sort(key=lambda item: item[0])
        chosen = dict(ranked[0][1])
        chosen["cwd"] = pick_workspace(chosen["workspaces"], cwd)
        return chosen

    cwd_resolved = physical_path(cwd)
    active_ids = active_conversation_ids()
    matched: list[dict[str, Any]] = []
    skipped_active = False

    for cand in candidates:
        if cand["is_subagent"] or cand["archived"] or not cand["usable"]:
            continue
        ws_hit = cwd_matches(cand, cwd, cwd_resolved)
        if ws_hit is None:
            continue
        if cand["session_id"].lower() in active_ids:
            skipped_active = True
            continue
        item = dict(cand)
        item["cwd"] = ws_hit
        matched.append(item)

    if not matched:
        if skipped_active:
            raise SystemExit(
                f"No prior Antigravity session found for cwd {cwd!r} "
                "(only the active conversation matches; pass a session id explicitly)"
            )
        listed = ", ".join(str(r) for r in existing_roots)
        raise SystemExit(
            f"No Antigravity sessions found for cwd {cwd!r} under {listed}"
        )

    matched.sort(key=lambda c: -c["mtime"])
    return matched[0]


def truncate(text: str, limit: int) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def decode_arg(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    stripped = value.strip()
    if not stripped:
        return value
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        return value


def extract_skills_from_user_content(raw: str) -> list[str]:
    skills: list[str] = []
    for match in re.finditer(
        r"explicitly invoked the \(([^)]+)\) skill\b", raw
    ):
        name = match.group(1).strip()
        if name:
            skills.append(name)
    for match in re.finditer(
        r"(?:^|\n)/([A-Za-z0-9][A-Za-z0-9_.-]*)\s+is a \[Slash Command\]:", raw
    ):
        name = match.group(1).strip()
        if name:
            skills.append(name)
    return skills


def clean_user_content(raw: str) -> str:
    req_match = re.search(
        r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", raw, flags=re.S
    )
    if req_match:
        return req_match.group(1).strip()
    text = re.sub(
        r"<ADDITIONAL_METADATA>.*?</ADDITIONAL_METADATA>", "", raw, flags=re.S
    )
    text = re.sub(r"<SKILL>.*?</SKILL>", "", text, flags=re.S)
    text = re.sub(r"</?USER_REQUEST>", "", text)
    return text.strip()


def extract_file_from_tool(name: str, args: dict[str, Any]) -> str | None:
    keys = (
        ("file_path", "filePath", "TargetFile", "AbsolutePath")
        if name in SEARCH_ONLY_TOOLS
        else FILE_PATH_KEYS
    )
    for key in keys:
        val = decode_arg(args.get(key))
        if isinstance(val, str):
            cleaned = val.strip()
            if (
                cleaned
                and len(cleaned) < 512
                and "/.system_generated/steps/" not in cleaned
            ):
                return cleaned
    return None


def parse_update_steps(args: dict[str, Any]) -> list[dict[str, str]]:
    raw_steps = decode_arg(args.get("steps"))
    if not isinstance(raw_steps, list):
        return []
    parsed: list[dict[str, str]] = []
    for item in raw_steps:
        if not isinstance(item, dict):
            continue
        title = item.get("title")
        status = item.get("status")
        if isinstance(title, str) and title.strip():
            parsed.append(
                {
                    "status": str(status or "?").strip(),
                    "title": title.strip(),
                }
            )
    return parsed


def infer_session_id_from_jsonl(path: Path) -> str:
    parts = path.resolve().parts
    for idx in range(len(parts) - 1, -1, -1):
        if parts[idx] == "brain" and idx + 1 < len(parts):
            return parts[idx + 1]
    return path.stem


def infer_meta_from_jsonl_path(
    path: Path,
    preferred_cwd: str | None = None,
) -> dict[str, Any]:
    resolved = path.resolve()
    parts = resolved.parts
    for idx in range(len(parts) - 1, 0, -1):
        if parts[idx] == "brain" and idx + 1 < len(parts):
            sid = parts[idx + 1]
            root = Path(*parts[:idx])
            configured = app_data_dirs()
            try:
                root_r = root.resolve()
                configured_r = {r.resolve() for r in configured}
            except OSError:
                root_r = root
                configured_r = set()
            roots = configured if root_r in configured_r else [root]
            meta_map = _merge_summary_maps(roots)
            rec = meta_map.get(sid.lower())
            if rec:
                workspaces = rec.get("workspaces") or []
                return {
                    "session_id": sid,
                    "title": rec.get("title") or None,
                    "cwd": pick_workspace(workspaces, preferred_cwd),
                    "status": rec.get("status") or None,
                }
            return {"session_id": sid}
    return {}


def _load_full_overrides(
    path: Path,
    needed_steps: set[int],
    needed_lines: set[int] | None = None,
) -> tuple[dict[int, dict[str, Any]], dict[tuple[int, str], dict[str, Any]]]:
    if not needed_steps or path.name == "transcript_full.jsonl":
        return {}, {}
    full_path = path.with_name("transcript_full.jsonl")
    if not full_path.is_file():
        return {}, {}
    by_line: dict[int, dict[str, Any]] = {}
    by_step: dict[tuple[int, str], dict[str, Any]] = {}
    line_targets = set(needed_lines or set())
    try:
        with full_path.open(errors="replace") as fh:
            for line_no, line in enumerate(fh):
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(obj, dict):
                    continue
                step_idx = obj.get("step_index")
                obj_kind = obj.get("type")
                if not isinstance(step_idx, int) or step_idx not in needed_steps:
                    continue
                if line_no in line_targets:
                    by_line[line_no] = obj
                if isinstance(obj_kind, str) and (step_idx, obj_kind) not in by_step:
                    by_step[(step_idx, obj_kind)] = obj
    except OSError:
        return by_line, by_step
    return by_line, by_step


def _resolve_full_record(
    line_no: int,
    obj: dict[str, Any],
    by_line: dict[int, dict[str, Any]],
    by_step: dict[tuple[int, str], dict[str, Any]],
) -> dict[str, Any]:
    step_idx = obj.get("step_index")
    kind = obj.get("type")
    cand = by_line.get(line_no)
    if (
        cand is not None
        and cand.get("step_index") == step_idx
        and cand.get("type") == kind
    ):
        return cand
    if isinstance(step_idx, int) and isinstance(kind, str):
        cand = by_step.get((step_idx, kind))
        if cand is not None:
            return cand
    return obj


def _iter_transcript_records(path: Path) -> list[dict[str, Any]]:
    records: list[tuple[int, dict[str, Any]]] = []
    needed_steps: set[int] = set()
    needed_lines: set[int] = set()
    with path.open(errors="replace") as fh:
        for line_no, line in enumerate(fh):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(obj, dict):
                continue
            kind = obj.get("type")
            if not isinstance(kind, str):
                continue
            records.append((line_no, obj))
            if kind in RECOVERABLE_TYPES and _record_is_truncated(obj):
                needed_steps.add(obj["step_index"])
                needed_lines.add(line_no)

    by_line, by_step = _load_full_overrides(path, needed_steps, needed_lines)
    if not by_line and not by_step:
        return [obj for _, obj in records]

    merged: list[dict[str, Any]] = []
    for line_no, obj in records:
        if _record_is_truncated(obj):
            merged.append(_resolve_full_record(line_no, obj, by_line, by_step))
        else:
            merged.append(obj)
    return merged


def _brief_has_content(brief: dict[str, Any]) -> bool:
    return bool(
        brief.get("turns")
        or brief.get("tools")
        or brief.get("files")
        or brief.get("steps")
        or brief.get("checkpoint")
    )


def parse_transcript_jsonl(
    path: Path,
    meta_hint: dict[str, Any] | None = None,
) -> dict[str, Any]:
    hint = meta_hint or {}
    meta: dict[str, Any] = {
        "session_id": hint.get("session_id") or infer_session_id_from_jsonl(path),
        "title": hint.get("title"),
        "cwd": hint.get("cwd"),
        "model": None,
        "status": hint.get("status"),
        "source_format": "transcript.jsonl",
    }
    turns: list[dict[str, Any]] = []
    tools: Counter[str] = Counter()
    files: Counter[str] = Counter()
    skills: list[str] = []
    latest_steps: list[dict[str, str]] = []
    latest_checkpoint: str | None = None
    ending_signals: list[str] = []
    trailing_errors: list[str] = []
    last_record_status: str | None = None
    last_record_type: str | None = None
    last_record_error: str | None = None
    last_record_content: str = ""

    for obj in _iter_transcript_records(path):
        kind = obj["type"]
        status = obj.get("status")
        status_str = status if isinstance(status, str) else None
        err = obj.get("error")
        err_str = str(err).strip() if err is not None and str(err).strip() else None
        raw_content = obj.get("content")
        content_str = raw_content.strip() if isinstance(raw_content, str) else ""

        last_record_type = kind
        last_record_status = status_str
        last_record_error = err_str
        last_record_content = content_str

        if kind == "USER_INPUT":
            if not content_str:
                continue
            skills.extend(extract_skills_from_user_content(raw_content))
            cleaned = clean_user_content(raw_content)
            if cleaned:
                turns.append(
                    {
                        "role": "user",
                        "text": cleaned,
                        "timestamp": obj.get("created_at"),
                    }
                )
                trailing_errors.clear()
                ending_signals.clear()

        elif kind == "PLANNER_RESPONSE":
            model = obj.get("model")
            if isinstance(model, str) and model.strip():
                meta["model"] = model.strip()

            turn_tools: list[str] = []
            raw_calls = obj.get("tool_calls")
            if isinstance(raw_calls, list):
                for tc in raw_calls:
                    if not isinstance(tc, dict):
                        continue
                    tname = tc.get("name")
                    if not isinstance(tname, str) or not tname.strip():
                        continue
                    tname = tname.strip()
                    turn_tools.append(tname)
                    tools[tname] += 1
                    args = tc.get("args")
                    if isinstance(args, dict):
                        if tname == "update_steps":
                            steps = parse_update_steps(args)
                            if steps:
                                latest_steps = steps
                        fpath = extract_file_from_tool(tname, args)
                        if fpath:
                            files[fpath] += 1

            is_limit = bool(content_str) and any(
                s in content_str.lower() for s in LIMIT_SNIPPETS
            )
            if status_str in {"CANCELED", "CANCELLED", "ERROR"}:
                detail = err_str or content_str or status_str
                ending_signals.append(f"[{status_str}] {detail}")
            elif is_limit:
                ending_signals.append(content_str)
            elif content_str or turn_tools:
                # A subsequent successful planner step supersedes earlier transient failures.
                trailing_errors.clear()
                ending_signals.clear()

            if content_str or turn_tools:
                turns.append(
                    {
                        "role": "assistant",
                        "text": content_str,
                        "tools": turn_tools,
                        "timestamp": obj.get("created_at"),
                        "status": status_str,
                    }
                )

        elif kind == "CHECKPOINT":
            if content_str:
                latest_checkpoint = content_str

        elif kind == "GENERIC":
            if status_str in {"CANCELED", "CANCELLED"}:
                detail = err_str or truncate(content_str or "step canceled", 200)
                trailing_errors.append(f"[{status_str}] {detail}")
            elif status_str == "ERROR" or err_str:
                trailing_errors.append(
                    err_str or truncate(content_str or "tool error", 200)
                )

        elif kind == "SYSTEM_MESSAGE":
            if content_str and any(
                s in content_str.lower() for s in LIMIT_SNIPPETS
            ):
                ending_signals.append(content_str)

    if last_record_status == "RUNNING":
        ending_signals.append(f"mid-step ({last_record_type or 'unknown'} still RUNNING)")
    elif last_record_status in {"CANCELED", "CANCELLED"}:
        if last_record_type != "PLANNER_RESPONSE" or not ending_signals:
            detail = last_record_error or truncate(last_record_content or "canceled", 200)
            ending_signals.append(f"[{last_record_status}] {detail}")
    elif last_record_status == "ERROR":
        if last_record_type != "PLANNER_RESPONSE" or not ending_signals:
            detail = last_record_error or truncate(last_record_content or "error", 200)
            ending_signals.append(f"error: {detail}")
    elif trailing_errors and not ending_signals:
        ending_signals.append(f"trailing tool error: {trailing_errors[-1]}")

    return {
        "meta": meta,
        "turns": turns,
        "tools": tools,
        "files": files,
        "skills": skills,
        "steps": latest_steps,
        "checkpoint": latest_checkpoint,
        "ending_signals": ending_signals,
        "notes": [],
        "path": path,
    }


def parse_conversation_db(
    path: Path,
    meta_hint: dict[str, Any] | None = None,
    *,
    preferred_cwd: str | None = None,
) -> dict[str, Any]:
    hint = meta_hint or {}
    if not path.is_file():
        raise SystemExit(f"Antigravity conversation db not found: {path}")

    cwd = hint.get("cwd")
    printable: list[str] = []
    conn = open_sqlite_ro(path)
    try:
        try:
            blob_row = conn.execute(
                "SELECT data FROM trajectory_metadata_blob WHERE id = 'main' LIMIT 1"
            ).fetchone()
            if blob_row and blob_row[0] and not cwd:
                blob_workspaces = _extract_protobuf_file_uris(_as_bytes(blob_row[0]))
                cwd = pick_workspace(blob_workspaces, preferred_cwd)
        except sqlite3.Error:
            pass

        try:
            rows = conn.execute(
                "SELECT idx, step_payload, task_details, render_info FROM steps ORDER BY idx"
            ).fetchall()
        except sqlite3.Error:
            rows = []

        for row in rows:
            for cell in row[1:]:
                blob = _as_bytes(cell)
                if not blob:
                    continue
                for match in re.findall(rb"[\x20-\x7e]{12,}", blob):
                    text = match.decode("ascii", errors="ignore").strip()
                    if text.startswith(("file://", "http")):
                        continue
                    if re.fullmatch(r"[A-Za-z0-9+/=_-]{20,}", text):
                        continue
                    printable.append(text)
    finally:
        conn.close()

    seen: set[str] = set()
    uniq: list[str] = []
    for item in printable:
        if item not in seen:
            seen.add(item)
            uniq.append(item)

    interesting = [s for s in uniq if len(s) > 40 and " " in s][-12:]
    turns = [
        {"role": "user" if i == 0 else "assistant", "text": s}
        for i, s in enumerate(interesting)
    ]

    return {
        "meta": {
            "session_id": hint.get("session_id") or path.stem,
            "title": hint.get("title"),
            "cwd": cwd,
            "model": None,
            "status": hint.get("status"),
            "source_format": "protobuf-db-fallback",
        },
        "turns": turns,
        "tools": Counter(),
        "files": Counter(),
        "skills": [],
        "steps": [],
        "checkpoint": None,
        "ending_signals": [interesting[-1]] if interesting else [],
        "notes": [
            "No JSONL transcript was found for this session; fell back to best-effort "
            "string extraction from the protobuf SQLite database."
        ],
        "path": path,
    }


def render(brief: dict[str, Any]) -> str:
    meta = brief["meta"]
    path: Path = brief["path"]
    mtime = datetime.fromtimestamp(path.stat().st_mtime).isoformat(
        timespec="seconds"
    )
    lines: list[str] = []
    lines.append("# Antigravity session brief")
    lines.append(f"session_id: {meta['session_id']}")
    lines.append(f"path: {path}")
    lines.append(f"mtime: {mtime}")
    if meta.get("title"):
        lines.append(f"title: {meta['title']}")
    if meta.get("cwd"):
        lines.append(f"cwd: {meta['cwd']}")
    if meta.get("model"):
        lines.append(f"model: {meta['model']}")
    if meta.get("status"):
        lines.append(f"status: {meta['status']}")
    if meta.get("source_format"):
        lines.append(f"source_format: {meta['source_format']}")

    turns = brief["turns"]
    last_user = next(
        (t for t in reversed(turns) if t["role"] == "user"), None
    )
    if last_user:
        lines.append(f"last_prompt: {truncate(last_user['text'], 500)}")

    skills = list(dict.fromkeys(brief["skills"]))
    if skills:
        lines.append("")
        lines.append("## Skills invoked")
        for skill in skills:
            lines.append(f"- {skill}")

    steps = brief["steps"]
    if steps:
        lines.append("")
        lines.append("## Steps")
        for step in steps:
            lines.append(f"- [{step['status']}] {truncate(step['title'], 200)}")

    tools: Counter[str] = brief["tools"]
    if tools:
        lines.append("")
        lines.append("## Tools used")
        for name, count in tools.most_common(20):
            lines.append(f"- {name} ({count})")

    files: Counter[str] = brief["files"]
    if files:
        lines.append("")
        lines.append("## Files in play")
        for file_path, count in files.most_common(40):
            lines.append(f"- {file_path} ({count})")

    goal_turns = [t for t in turns if t["role"] == "user"][:3]
    if goal_turns:
        lines.append("")
        lines.append("## Opening goal")
        for turn in goal_turns:
            lines.append("")
            lines.append("### User")
            lines.append(truncate(turn["text"], 1200))

    checkpoint = brief.get("checkpoint")
    if checkpoint:
        lines.append("")
        lines.append("## Latest compaction checkpoint")
        lines.append(truncate(checkpoint, 1800))

    indexed = [
        (i, t)
        for i, t in enumerate(turns)
        if (t.get("text") or "").strip() or t.get("tools")
    ]
    last_users = [pair for pair in indexed if pair[1]["role"] == "user"][-4:]
    last_assts = [pair for pair in indexed if pair[1]["role"] == "assistant"][-8:]
    recent_map = {i: t for i, t in last_users + last_assts}
    recent = [recent_map[i] for i in sorted(recent_map)]
    if recent:
        lines.append("")
        lines.append("## Recent turns")
        for turn in recent:
            lines.append("")
            role = "User" if turn["role"] == "user" else "Assistant"
            turn_tools = turn.get("tools") or []
            tool_note = f" (tools: {', '.join(turn_tools)})" if turn_tools else ""
            lines.append(f"### {role}{tool_note}")
            text = turn.get("text") or ""
            limit = 1500 if turn["role"] == "user" else 2000
            if text.strip():
                lines.append(truncate(text, limit))
            elif turn_tools:
                lines.append(f"[{', '.join(turn_tools)}]")

    endings = brief["ending_signals"]
    lines.append("")
    lines.append("## Ending")
    if endings:
        lines.append(truncate(endings[-1], 800))
    else:
        last = next(
            (
                t
                for t in reversed(turns)
                if t["role"] == "assistant" and (t.get("text") or "").strip()
            ),
            None,
        )
        if last:
            lines.append(truncate(last["text"], 800))
        else:
            lines.append("(no clear ending text — session may have stopped mid-tool)")

    notes = brief.get("notes") or []
    if notes:
        lines.append("")
        lines.append("## Notes")
        for note in notes:
            lines.append(f"- {note}")

    lines.append("")
    lines.append("## Resume instruction")
    lines.append(
        "Continue the interrupted work from this brief. "
        "Do not summarise and wait. Ground against the live workspace, then act."
    )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Extract a resume brief from an Antigravity (agy) session."
    )
    parser.add_argument(
        "--cwd",
        default=None,
        help="Workspace cwd used to find the latest session when no id is given",
    )
    parser.add_argument(
        "session_id",
        nargs="?",
        default=None,
        help="Antigravity conversation UUID (full/partial) or title; omit for latest for --cwd",
    )
    parser.add_argument(
        "--jsonl",
        default=None,
        help="Explicit path to a transcript.jsonl file (skips resolution)",
    )
    parser.add_argument(
        "--db",
        default=None,
        help="Explicit path to a legacy conversations/<id>.db file (skips resolution)",
    )
    parser.add_argument(
        "--app-data-dir",
        default=None,
        help="Override Antigravity app data dir (default: $ANTIGRAVITY_APP_DATA_DIR or ~/.gemini/antigravity-cli)",
    )
    args = parser.parse_args(argv)

    if args.jsonl and args.db:
        raise SystemExit("Pass only one of --jsonl or --db")

    if args.jsonl:
        path = Path(args.jsonl).expanduser()
        if not path.is_file():
            raise SystemExit(f"JSONL not found: {path}")
        brief = parse_transcript_jsonl(
            path,
            meta_hint=infer_meta_from_jsonl_path(path, preferred_cwd=args.cwd),
        )
        if not _brief_has_content(brief):
            raise SystemExit(
                f"No recognizable Antigravity session content found in {path}"
            )
    elif args.db:
        path = Path(args.db).expanduser()
        if not path.is_file():
            raise SystemExit(f"Antigravity conversation db not found: {path}")
        brief = parse_conversation_db(path, preferred_cwd=args.cwd)
        if not _brief_has_content(brief):
            raise SystemExit(
                f"No recognizable Antigravity session content found in {path}"
            )
    else:
        effective_cwd = args.cwd if args.cwd is not None else str(Path.cwd())
        roots = app_data_dirs(args.app_data_dir)
        chosen = resolve_session(effective_cwd, args.session_id, roots)
        if chosen["format"] == "jsonl":
            brief = parse_transcript_jsonl(chosen["path"], meta_hint=chosen)
            if not _brief_has_content(brief) and chosen.get("fallback_db"):
                brief = parse_conversation_db(
                    chosen["fallback_db"], meta_hint=chosen
                )
        else:
            brief = parse_conversation_db(chosen["path"], meta_hint=chosen)
        if not _brief_has_content(brief):
            raise SystemExit(
                f"No recognizable Antigravity session content found in {chosen['path']}"
            )

    sys.stdout.write(render(brief))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

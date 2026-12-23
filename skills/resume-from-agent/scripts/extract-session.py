#!/usr/bin/env python3
"""Extract a resume brief from any known coding-agent session store.

Cross-agent discovery: with no agent filter, pick the latest session whose cwd
matches. With --list, print ranked candidates. Adapters cover hermes, dirac,
goose, cursor, gemini, agy/antigravity, and the four first-class harnesses
(claude, codex, opencode, pi) — reusing sibling extractors when present.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
try:
    import fcntl
except ImportError:
    fcntl = None
from collections import Counter, deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

from tool_text_paths import paths_from_tool_text


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def home() -> Path:
    return Path.home()


def codex_home() -> Path:
    env = os.environ.get("CODEX_HOME")
    if env:
        return Path(env)
    return home() / ".codex"


def claude_config_dir() -> Path:
    env = os.environ.get("CLAUDE_CONFIG_DIR")
    if env:
        return Path(env)
    return home() / ".claude"


def claude_roots() -> tuple[str, ...]:
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        return (f"{claude_config_dir()}/projects",)
    return ("~/.claude/projects",)


def codex_roots() -> tuple[str, ...]:
    if os.environ.get("CODEX_HOME"):
        return (f"{codex_home()}/sessions",)
    return ("~/.codex/sessions",)


def resolve_path(path: str | Path) -> str:
    try:
        return str(Path(path).expanduser().resolve())
    except OSError:
        return str(Path(path).expanduser())


def same_cwd(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return False
    return resolve_path(a) == resolve_path(b)


def truncate(text: str, limit: int) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def iso_mtime(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds")


def epoch_to_iso(value: float | int | None) -> str | None:
    if value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if v > 10_000_000_000:  # ms
        v = v / 1000.0
    try:
        return datetime.fromtimestamp(v).isoformat(timespec="seconds")
    except (OverflowError, OSError, ValueError):
        return None


def extract_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                if block.strip():
                    parts.append(block)
                continue
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text" or "text" in block:
                text = block.get("text") or ""
                if text:
                    parts.append(str(text))
            elif block.get("type") == "output_text":
                text = block.get("text") or ""
                if text:
                    parts.append(str(text))
        return "\n".join(parts)
    return ""


def strip_session_context(text: str) -> str:
    text = re.sub(
        r"<session_context>.*?</session_context>\s*",
        "",
        text,
        flags=re.S | re.I,
    )
    text = re.sub(
        r"<environment_details>.*?</environment_details>\s*",
        "",
        text,
        flags=re.S | re.I,
    )
    text = re.sub(r"<task>\s*(.*?)\s*</task>", r"\1", text, flags=re.S | re.I)
    return text.strip()


def clean_skill_injections(text: str) -> tuple[str, list[str]]:
    skills: list[str] = []
    skills += re.findall(r'<skill\s+name="([^"]+)"', text, flags=re.I)
    skills += re.findall(r"\[\$([^\]]+)\]", text)
    skills += re.findall(r"<command-name>\s*(.*?)\s*</command-name>", text, flags=re.S)
    skills += re.findall(
        r"Skill Name:\s*([^\n<]+)", text
    )
    stripped = re.sub(r"<skill\b[^>]*>.*?</skill>", "", text, flags=re.S | re.I)
    stripped = re.sub(
        r"<manually_attached_skills>.*?</manually_attached_skills>",
        "",
        stripped,
        flags=re.S | re.I,
    )
    stripped = re.sub(
        r"<command-message>.*?</command-message>\s*",
        "",
        stripped,
        flags=re.S,
    )
    stripped = re.sub(
        r"<command-name>\s*(.*?)\s*</command-name>",
        r"[skill] \1",
        stripped,
        flags=re.S,
    )
    stripped = re.sub(
        r"<command-args>\s*(.*?)\s*</command-args>",
        r"[args] \1",
        stripped,
        flags=re.S,
    )
    stripped = strip_session_context(stripped)
    if stripped.startswith("Base directory for this skill:"):
        stripped = ""
    skills = [s.strip() for s in skills if s and s.strip()]
    if skills:
        label = "[skill] " + ", ".join(dict.fromkeys(skills))
        stripped = f"{label}\n{stripped}".strip() if stripped else label
    return stripped.strip(), skills


def path_from_mapping(name: str, inp: dict) -> str | None:
    if not isinstance(inp, dict):
        return None
    # Skip pure search roots.
    if name.lower() in {
        "glob",
        "grep",
        "bash",
        "shell",
        "terminal",
        "run_terminal_cmd",
        "execute_bash",
    }:
        for key in ("file_path", "filePath", "target_file", "path"):
            value = inp.get(key)
            if isinstance(value, str) and value.strip() and len(value) < 512:
                # Only count if it looks like a file, not a shell command.
                if " " not in value.strip() or "/" in value:
                    if not value.strip().startswith("-"):
                        return value.strip()
        return None
    for key in (
        "file_path",
        "filePath",
        "path",
        "target_file",
        "target",
        "filename",
    ):
        value = inp.get(key)
        if isinstance(value, str) and value.strip() and len(value) < 512:
            return value.strip()
    return None


def parse_json_maybe(raw: Any) -> Any:
    if isinstance(raw, (dict, list)):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return raw
    return raw


class _SnapshotConnection(sqlite3.Connection):
    def close(self) -> None:
        try:
            super().close()
        finally:
            self.snapshot_dir.cleanup()


class UnsafeSnapshotError(sqlite3.OperationalError):
    pass


def open_sqlite_ro(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise FileNotFoundError(str(path))
    path = path.resolve()
    wal = Path(str(path) + "-wal")
    journal = Path(str(path) + "-journal")
    snapshot = tempfile.TemporaryDirectory(prefix="resume-sqlite-")
    try:
        copy = Path(snapshot.name) / "snapshot.db"
        copy_wal = Path(str(copy) + "-wal")

        def state(file: Path) -> tuple | None:
            try:
                st = file.stat()
                return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
            except FileNotFoundError:
                return None

        # SQLite may update shared memory on a read-only open. Copy both files
        # and rebuild the index privately. Retry if a writer changed either file
        # during the copy, including creation or removal of a WAL.
        if fcntl is None:
            raise UnsafeSnapshotError("Cannot safely lock SQLite database on this platform")
        for _ in range(3):
            # Match SQLite's Unix shared locking protocol. Keep the database
            # descriptor open throughout: closing another descriptor for this
            # inode would release process-associated POSIX locks.
            with path.open("rb") as source:
                try:
                    fcntl.lockf(source, fcntl.LOCK_SH | fcntl.LOCK_NB, 1, 0x40000000)
                    fcntl.lockf(source, fcntl.LOCK_SH | fcntl.LOCK_NB, 510, 0x40000002)
                    fcntl.lockf(source, fcntl.LOCK_UN, 1, 0x40000000)
                except OSError as exc:
                    raise UnsafeSnapshotError(f"Database is locked: {path}") from exc
                before = (state(path), state(wal))
                st = os.fstat(source.fileno())
                if before[0] != (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns):
                    continue
                journal_before = state(journal)
                if journal_before is not None:
                    try:
                        with journal.open("rb") as journal_file:
                            header = journal_file.read(28)
                    except FileNotFoundError:
                        continue
                    # TRUNCATE leaves an empty file; PERSIST invalidates the
                    # entire header. Anything else may require recovery.
                    if header != b"" and header != bytes(28):
                        raise UnsafeSnapshotError(f"Rollback journal present; cannot safely copy: {path}")
                copy_wal.unlink(missing_ok=True)
                with copy.open("wb") as target:
                    shutil.copyfileobj(source, target)
                try:
                    if before[1] is not None:
                        shutil.copyfile(wal, copy_wal)
                except FileNotFoundError:
                    continue
                if journal_before != state(journal):
                    raise UnsafeSnapshotError(f"Rollback journal changed while copying: {path}")
                if before == (state(path), state(wal)):
                    break
        else:
            raise sqlite3.OperationalError(f"Database changed while copying: {path}")
        conn = sqlite3.connect(copy.resolve().as_uri() + "?mode=ro", uri=True,
                               timeout=15.0, factory=_SnapshotConnection)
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


# ---------------------------------------------------------------------------
# Brief model
# ---------------------------------------------------------------------------


# How a session matched the user's query, best first. Discovery without a
# query leaves `Candidate.match` as None and ranks by recency alone.
MATCH_TIERS = ("exact", "id-prefix", "id-substring", "title")


def match_session_id(query: str, *ids: str | None) -> str | None:
    """Best id tier at which `query` matches any of `ids`, or None."""
    best: str | None = None
    for sid in ids:
        if not sid:
            continue
        if sid == query:
            return "exact"
        if sid.startswith(query) or sid.endswith(query):
            best = "id-prefix"
        elif query in sid and best is None:
            best = "id-substring"
    return best


def match_title(query: str, *titles: str | None) -> str | None:
    q = query.lower()
    return "title" if any(t and q in t.lower() for t in titles) else None


@dataclass
class Candidate:
    agent: str
    session_id: str
    cwd: str | None
    mtime: float
    title: str | None = None
    path: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)
    match: str | None = None

    def sort_key(self) -> tuple[int, float]:
        tier = MATCH_TIERS.index(self.match) if self.match else len(MATCH_TIERS)
        return (tier, -self.mtime)


@dataclass
class Brief:
    agent: str
    session_id: str
    path: str | None = None
    cwd: str | None = None
    title: str | None = None
    model: str | None = None
    git_branch: str | None = None
    mtime_label: str | None = None
    last_prompt: str | None = None
    skills: list[str] = field(default_factory=list)
    files: Counter[str] = field(default_factory=Counter)
    tools: Counter[str] = field(default_factory=Counter)
    todos: list[str] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)
    checkpoint: str | None = None
    opening_users: list[str] = field(default_factory=list)
    recent_turns: list[dict[str, Any]] = field(default_factory=list)
    ending: str | None = None
    notes: list[str] = field(default_factory=list)
    extras: dict[str, str] = field(default_factory=dict)


def render_brief(brief: Brief) -> str:
    lines: list[str] = []
    lines.append(f"# {brief.agent} session brief")
    lines.append(f"agent: {brief.agent}")
    lines.append(f"session_id: {brief.session_id}")
    if brief.path:
        lines.append(f"path: {brief.path}")
    if brief.mtime_label:
        lines.append(f"mtime: {brief.mtime_label}")
    if brief.title:
        lines.append(f"title: {brief.title}")
    if brief.cwd:
        lines.append(f"cwd: {brief.cwd}")
    if brief.git_branch:
        lines.append(f"git_branch: {brief.git_branch}")
    if brief.model:
        lines.append(f"model: {brief.model}")
    for key, value in brief.extras.items():
        lines.append(f"{key}: {value}")
    if brief.last_prompt:
        lines.append(f"last_prompt: {truncate(brief.last_prompt, 500)}")
    if brief.notes:
        lines.append("")
        lines.append("## Discovery notes")
        for note in brief.notes:
            lines.append(f"- {note}")
    if brief.skills:
        lines.append("")
        lines.append("## Skills invoked")
        for skill in dict.fromkeys(brief.skills):
            lines.append(f"- {skill}")
    if brief.steps:
        lines.append("")
        lines.append("## Steps")
        for step in brief.steps:
            lines.append(f"- {step}")
    if brief.todos:
        lines.append("")
        lines.append("## Todos")
        for todo in brief.todos:
            lines.append(f"- {todo}")
    if brief.tools:
        lines.append("")
        lines.append("## Tools used")
        for name, count in brief.tools.most_common(20):
            lines.append(f"- {name} ({count})")
    if brief.files:
        lines.append("")
        lines.append("## Files in play")
        for path, count in brief.files.most_common(40):
            lines.append(f"- {path} ({count})")
    if brief.opening_users:
        lines.append("")
        lines.append("## Opening goal")
        for text in brief.opening_users[:3]:
            lines.append("")
            lines.append("### User")
            lines.append(truncate(text, 1200))
    if brief.checkpoint:
        lines.append("")
        lines.append("## Latest compaction checkpoint")
        lines.append(truncate(brief.checkpoint, 1800))
    if brief.recent_turns:
        lines.append("")
        lines.append("## Recent turns")
        for turn in brief.recent_turns:
            lines.append("")
            role = turn.get("role") or "turn"
            tools = turn.get("tools") or []
            tool_note = f" (tools: {', '.join(tools)})" if tools else ""
            label = "User" if role == "user" else "Assistant"
            lines.append(f"### {label}{tool_note}")
            text = turn.get("text") or ""
            if text.strip():
                limit = 1500 if role == "user" else 2000
                lines.append(truncate(text, limit))
            elif tools:
                lines.append(f"[{', '.join(tools)}]")
    lines.append("")
    lines.append("## Ending")
    lines.append(
        truncate(brief.ending, 800)
        if brief.ending
        else "(no clear ending text — session may have stopped mid-tool)"
    )
    lines.append("")
    lines.append("## Resume instruction")
    lines.append(
        "Continue the interrupted work from this brief. "
        "Do not summarise and wait. Ground against the live workspace, then act."
    )
    return "\n".join(lines) + "\n"


def brief_from_turns(
    *,
    agent: str,
    session_id: str,
    path: str | None,
    cwd: str | None,
    title: str | None,
    model: str | None,
    git_branch: str | None,
    mtime_label: str | None,
    turns: list[dict[str, Any]],
    files: Counter[str],
    skills: list[str],
    tools: Counter[str] | None = None,
    ending_signals: list[str] | None = None,
    todos: list[str] | None = None,
    steps: list[str] | None = None,
    checkpoint: str | None = None,
    notes: list[str] | None = None,
    extras: dict[str, str] | None = None,
) -> Brief:
    user_texts = [
        t["text"]
        for t in turns
        if t.get("role") == "user" and (t.get("text") or "").strip()
    ]
    # Recent: last users + last assistants, order preserved.
    indexed = [
        (i, t)
        for i, t in enumerate(turns)
        if (t.get("text") or "").strip() or t.get("tools")
    ]
    last_users = [p for p in indexed if p[1].get("role") == "user"][-4:]
    last_assts = [p for p in indexed if p[1].get("role") != "user"][-8:]
    recent_map = {i: t for i, t in last_users + last_assts}
    recent = [recent_map[i] for i in sorted(recent_map)]

    ending = None
    if ending_signals:
        ending = str(ending_signals[-1])
    else:
        for t in reversed(turns):
            if t.get("role") != "user" and (t.get("text") or "").strip():
                ending = t["text"]
                break

    last_prompt = user_texts[-1] if user_texts else None
    tool_counter = tools or Counter()
    if not tool_counter:
        for t in turns:
            for name in t.get("tools") or []:
                tool_counter[name] += 1

    return Brief(
        agent=agent,
        session_id=session_id,
        path=path,
        cwd=cwd,
        title=title,
        model=model,
        git_branch=git_branch,
        mtime_label=mtime_label,
        last_prompt=last_prompt,
        skills=skills,
        files=files,
        tools=tool_counter,
        todos=todos or [],
        steps=steps or [],
        checkpoint=checkpoint,
        opening_users=user_texts[:3],
        recent_turns=recent,
        ending=ending,
        notes=notes or [],
        extras=extras or {},
    )


# ---------------------------------------------------------------------------
# Adapter protocol
# ---------------------------------------------------------------------------


DiscoverFn = Callable[[str, str | None], list[Candidate]]
ExtractFn = Callable[[Candidate], Brief]


@dataclass
class Adapter:
    name: str
    aliases: tuple[str, ...]
    discover: DiscoverFn
    extract: ExtractFn
    _roots: tuple[str, ...] | Callable[[], tuple[str, ...]] = ()

    def __init__(
        self,
        name: str,
        aliases: tuple[str, ...],
        discover: DiscoverFn,
        extract: ExtractFn,
        roots: tuple[str, ...] | Callable[[], tuple[str, ...]],
        identify: Callable[[Path], bool] = lambda path: False,
        candidate_from_path: Callable[[Path], Candidate] | None = None,
        identify_explicit: Callable[[Path], bool] = lambda path: False,
    ) -> None:
        self.name = name
        self.aliases = aliases
        self.discover = discover
        self.extract = extract
        self._roots = roots
        self.identify = identify
        self.identify_explicit = identify_explicit
        self._candidate_from_path = candidate_from_path

    def candidate_from_path(self, path: Path) -> Candidate:
        if self._candidate_from_path:
            return self._candidate_from_path(path)
        return Candidate(
            agent=self.name, session_id=path.stem, cwd=None,
            mtime=path.stat().st_mtime, path=str(path),
            extra={"explicit_path": True},
        )

    @property
    def roots(self) -> tuple[str, ...]:
        if callable(self._roots):
            return self._roots()
        return self._roots


@lru_cache(maxsize=1)
def _json_values(path: Path) -> list:
    # Bound both I/O and memory even when an input contains a huge JSONL line.
    # Gemini's JSON extractor already caps whole-document parsing at 50 MB.
    limit = 50_000_000 if path.suffix == ".json" else 2_000_000
    try:
        with path.open("rb") as fh:
            data = fh.read(limit + 1)
            partial_line = data.rsplit(b"\n", 1)[-1].lstrip()
            if (path.suffix != ".json" and len(data) > limit
                    and partial_line.startswith((b"{", b"["))):
                data += fh.read(50_000_001 - len(data))
                limit = 50_000_000
        complete = len(data) <= limit
        data = data[:limit].decode("utf-8", errors="strict" if complete else "ignore")
        try:
            value = json.loads(data) if complete else None
            if isinstance(value, list):
                return value
            if isinstance(value, dict):
                return [value]
        except json.JSONDecodeError:
            pass
        lines = data.splitlines()
        if not complete and not data.endswith("\n"):
            lines = lines[:-1]
        values = []
        for line in lines:
            try:
                values.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return values
    except (OSError, UnicodeError):
        return []


def _json_records(path: Path) -> list[dict]:
    return [value for value in _json_values(path) if isinstance(value, dict)]


@lru_cache(maxsize=1)
def _sqlite_tables(path: Path) -> set[str]:
    try:
        with path.open("rb") as source:
            if source.read(16) != b"SQLite format 3\x00":
                return set()
        conn = open_sqlite_ro(path)
        try:
            return {row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'")}
        finally:
            conn.close()
    except UnsafeSnapshotError:
        raise
    except (sqlite3.Error, OSError):
        return set()


def _sqlite_columns(path: Path, table: str) -> set[str]:
    try:
        conn = open_sqlite_ro(path)
        try:
            return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        finally:
            conn.close()
    except UnsafeSnapshotError:
        raise
    except (sqlite3.Error, OSError):
        return set()


def _require_database_columns(conn: sqlite3.Connection, agent: str, path: Path,
                              required: dict[str, set[str]]) -> None:
    for table, columns in required.items():
        actual = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        missing = sorted(columns - actual)
        if missing:
            raise SystemExit(
                f"Malformed {agent} database {path}: {table} is missing required "
                f"columns: {', '.join(missing)}. Check the database or use a supported schema."
            )


def _database_candidate(path: Path, agent: str, table: str, times: tuple[str, ...]) -> Candidate:
    try:
        conn = open_sqlite_ro(path)
        try:
            columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
            available = [name for name in times if name in columns]
            if "id" not in columns or not available:
                raise sqlite3.DatabaseError("missing session id or timestamp columns")
            order = available[0] if len(available) == 1 else f"COALESCE({', '.join(available)})"
            archive_order = "time_archived IS NOT NULL, " if agent == "opencode" and "time_archived" in columns else ""
            row = conn.execute(f"SELECT * FROM {table} ORDER BY {archive_order}{order} DESC LIMIT 1").fetchone()
            if not row or not row["id"]:
                raise SystemExit(f"{agent} database contains no sessions: {path}")
            data = dict(row)
            return Candidate(agent=agent, session_id=str(data["id"]),
                             cwd=data.get("cwd") or data.get("directory") or data.get("path"),
                             mtime=path.stat().st_mtime, path=str(path),
                             extra={"explicit_path": True})
        finally:
            conn.close()
    except sqlite3.Error as exc:
        raise SystemExit(f"Could not read {path} as a {agent} database: {exc}") from None


ADAPTERS: dict[str, Adapter] = {}


def register(adapter: Adapter) -> Adapter:
    ADAPTERS[adapter.name] = adapter
    return adapter


def agent_aliases() -> dict[str, str]:
    mapping: dict[str, str] = {}
    for name, adapter in ADAPTERS.items():
        mapping[name] = name
        for alias in adapter.aliases:
            mapping[alias.lower()] = name
    return mapping


# ---------------------------------------------------------------------------
# Hermes
# ---------------------------------------------------------------------------


def hermes_db() -> Path:
    return home() / ".hermes" / "state.db"


def discover_hermes(cwd: str, session_id: str | None) -> list[Candidate]:
    db = hermes_db()
    if not db.is_file():
        return []
    conn = open_sqlite_ro(db)
    try:
        if session_id:
            sid = session_id.strip()
            rows = conn.execute(
                """
                SELECT id, title, cwd, model, started_at, ended_at, message_count,
                       git_branch
                FROM sessions
                WHERE id = ? OR id LIKE ? OR ifnull(title,'') = ?
                   OR lower(ifnull(title,'')) LIKE lower(?)
                ORDER BY id = ? DESC, id LIKE ? DESC,
                         COALESCE(ended_at, started_at) DESC
                LIMIT 10
                """,
                (sid, f"%{sid}%", sid, f"%{sid}%", sid, f"%{sid}%"),
            ).fetchall()
        else:
            cwd_r = resolve_path(cwd)
            rows = conn.execute(
                """
                SELECT id, title, cwd, model, started_at, ended_at, message_count,
                       git_branch
                FROM sessions
                WHERE cwd = ? OR cwd = ?
                ORDER BY COALESCE(ended_at, started_at) DESC
                LIMIT 20
                """,
                (cwd, cwd_r),
            ).fetchall()
        out: list[Candidate] = []
        for row in rows:
            ts = row["ended_at"] or row["started_at"] or 0
            out.append(
                Candidate(
                    agent="hermes",
                    session_id=row["id"],
                    cwd=row["cwd"],
                    mtime=float(ts or 0),
                    title=row["title"],
                    path=str(db),
                    extra={
                        "model": row["model"],
                        "git_branch": row["git_branch"],
                        "message_count": row["message_count"],
                    },
                    match=(
                        match_session_id(session_id.strip(), row["id"])
                        or match_title(session_id.strip(), row["title"])
                    )
                    if session_id
                    else None,
                )
            )
        return out
    finally:
        conn.close()


def extract_hermes(cand: Candidate) -> Brief:
    db = Path(cand.path) if cand.path else hermes_db()
    conn = open_sqlite_ro(db)
    try:
        _require_database_columns(conn, "hermes", db, {
            "sessions": {"id", "cwd", "title", "model", "git_branch", "started_at",
                         "ended_at", "end_reason", "message_count"},
            "messages": {"id", "session_id", "role", "content", "tool_calls",
                         "tool_name", "timestamp", "finish_reason", "active"},
        })
        session = conn.execute(
            "SELECT * FROM sessions WHERE id = ?", (cand.session_id,)
        ).fetchone()
        if not session:
            raise SystemExit(f"Hermes session not found: {cand.session_id}")
        rows = conn.execute(
            """
            SELECT role, content, tool_calls, tool_name, timestamp, finish_reason
            FROM messages
            WHERE session_id = ? AND ifnull(active, 1) = 1
            ORDER BY timestamp ASC, id ASC
            """,
            (cand.session_id,),
        ).fetchall()
    finally:
        conn.close()

    turns: list[dict[str, Any]] = []
    files: Counter[str] = Counter()
    skills: list[str] = []
    tools: Counter[str] = Counter()
    endings: list[str] = []

    for row in rows:
        role = row["role"] or "unknown"
        content = row["content"] or ""
        tool_name = row["tool_name"]
        tool_calls_raw = row["tool_calls"]

        if role == "tool":
            if tool_name:
                tools[tool_name] += 1
            continue

        if role == "user":
            text, found = clean_skill_injections(str(content))
            skills.extend(found)
            if text:
                turns.append({"role": "user", "text": text})
            continue

        # assistant
        tool_names: list[str] = []
        if tool_calls_raw:
            parsed = parse_json_maybe(tool_calls_raw)
            if isinstance(parsed, list):
                for call in parsed:
                    if not isinstance(call, dict):
                        continue
                    fn = call.get("function") if isinstance(call.get("function"), dict) else call
                    name = (
                        (fn or {}).get("name")
                        or call.get("name")
                        or tool_name
                        or "tool"
                    )
                    tool_names.append(str(name))
                    tools[str(name)] += 1
                    args_raw = (fn or {}).get("arguments") or call.get("arguments") or {}
                    args = parse_json_maybe(args_raw)
                    if isinstance(args, dict):
                        path = path_from_mapping(str(name), args)
                        if path:
                            files[path] += 1
                    elif isinstance(args, str):
                        files.update(paths_from_tool_text(args))
        text = str(content or "").strip()
        if row["finish_reason"] and row["finish_reason"] not in {
            "stop",
            "end_turn",
            "tool_calls",
            None,
        }:
            endings.append(f"{row['finish_reason']}: {truncate(text, 200)}")
        if text or tool_names:
            turns.append(
                {"role": "assistant", "text": text, "tools": tool_names}
            )

    if session["end_reason"]:
        endings.append(f"end_reason: {session['end_reason']}")

    mtime = epoch_to_iso(session["ended_at"] or session["started_at"])
    return brief_from_turns(
        agent="hermes",
        session_id=session["id"],
        path=str(db),
        cwd=session["cwd"],
        title=session["title"],
        model=session["model"],
        git_branch=session["git_branch"],
        mtime_label=mtime,
        turns=turns,
        files=files,
        skills=skills,
        tools=tools,
        ending_signals=endings,
        extras={
            k: str(v)
            for k, v in {
                "source": session["source"] if "source" in session.keys() else None,
                "message_count": session["message_count"],
            }.items()
            if v is not None
        },
    )


register(
    Adapter(
        name="hermes",
        identify=lambda p: {"sessions", "messages"} <= _sqlite_tables(p),
        candidate_from_path=lambda p: _database_candidate(p, "hermes", "sessions", ("ended_at", "started_at")),
        aliases=("hermes-agent",),
        discover=discover_hermes,
        extract=extract_hermes,
        roots=("~/.hermes/state.db",),
    )
)


# ---------------------------------------------------------------------------
# Dirac
# ---------------------------------------------------------------------------


def dirac_root() -> Path:
    return home() / ".dirac" / "data"


def discover_dirac(cwd: str, session_id: str | None) -> list[Candidate]:
    history_path = dirac_root() / "state" / "taskHistory.json"
    if not history_path.is_file():
        return []
    try:
        history = json.loads(history_path.read_text())
    except json.JSONDecodeError:
        return []
    if not isinstance(history, list):
        return []

    cwd_r = resolve_path(cwd)
    out: list[Candidate] = []
    for item in history:
        if not isinstance(item, dict):
            continue
        tid = str(item.get("id") or "")
        if not tid:
            continue
        item_cwd = item.get("cwdOnTaskInitialization") or item.get(
            "workspaceRootPath"
        )
        match = None
        if session_id:
            sid = session_id.strip()
            match = match_session_id(
                sid, tid, str(item.get("ulid") or "")
            ) or match_title(sid, str(item.get("task") or ""))
            if not match:
                continue
        else:
            if not item_cwd or resolve_path(str(item_cwd)) not in {cwd_r, cwd}:
                # also accept exact string match without resolve failures
                if str(item_cwd) not in {cwd, cwd_r}:
                    continue
        task_dir = dirac_root() / "tasks" / tid
        mtime = float(item.get("ts") or 0) / (
            1000.0 if float(item.get("ts") or 0) > 10_000_000_000 else 1.0
        )
        if task_dir.is_dir():
            try:
                mtime = max(mtime, task_dir.stat().st_mtime)
            except OSError:
                pass
        out.append(
            Candidate(
                agent="dirac",
                session_id=tid,
                cwd=str(item_cwd) if item_cwd else None,
                mtime=mtime,
                title=str(item.get("task") or "")[:200] or None,
                path=str(task_dir) if task_dir.is_dir() else str(history_path),
                extra={"ulid": item.get("ulid"), "modelId": item.get("modelId")},
                match=match,
            )
        )
    return out


def extract_dirac(cand: Candidate) -> Brief:
    override = Path(cand.path) if cand.path else None
    if override and override.is_dir():
        task_dir = override
    else:
        task_dir = dirac_root() / "tasks" / cand.session_id
    if not task_dir.is_dir():
        raise SystemExit(f"Dirac task directory missing: {task_dir}")

    meta: dict = {}
    meta_path = task_dir / "task_metadata.json"
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text())
        except json.JSONDecodeError:
            meta = {}

    ui: list = []
    ui_path = task_dir / "ui_messages.json"
    if ui_path.is_file():
        try:
            loaded = json.loads(ui_path.read_text())
            if isinstance(loaded, list):
                ui = loaded
        except json.JSONDecodeError:
            ui = []

    api: list = []
    api_path = task_dir / "api_conversation_history.json"
    if api_path.is_file():
        try:
            loaded = json.loads(api_path.read_text())
            if isinstance(loaded, list):
                api = loaded
        except json.JSONDecodeError:
            api = []

    files: Counter[str] = Counter()
    for entry in meta.get("files_in_context") or []:
        if isinstance(entry, dict) and entry.get("path"):
            files[str(entry["path"])] += 1

    turns: list[dict[str, Any]] = []
    skills: list[str] = []
    endings: list[str] = []
    model = None
    title = cand.title

    for msg in ui:
        if not isinstance(msg, dict):
            continue
        if msg.get("say") == "task" and msg.get("text"):
            title = str(msg["text"])
            turns.append({"role": "user", "text": str(msg["text"])})
        if msg.get("ask") == "resume_task":
            endings.append("dirac ask: resume_task")
        if msg.get("type") == "say" and msg.get("say") in {
            "error",
            "api_req_started",
        }:
            if msg.get("text"):
                endings.append(str(msg["text"])[:400])
        mi = msg.get("modelInfo") or {}
        if isinstance(mi, dict) and mi.get("modelId"):
            model = (
                f"{mi.get('providerId') + '/' if mi.get('providerId') else ''}"
                f"{mi.get('modelId')}"
            )

    # Prefer API history for assistant text + tools when present.
    if api:
        turns = []
        for msg in api:
            if not isinstance(msg, dict):
                continue
            role = msg.get("role")
            text = strip_session_context(extract_text(msg.get("content")))
            text, found = clean_skill_injections(text)
            skills.extend(found)
            tool_names: list[str] = []
            content = msg.get("content")
            if isinstance(content, list):
                for block in content:
                    if not isinstance(block, dict):
                        continue
                    if block.get("type") in {"tool_use", "toolCall"}:
                        name = block.get("name") or "tool"
                        tool_names.append(str(name))
                        inp = block.get("input") or block.get("arguments") or {}
                        if isinstance(inp, dict):
                            path = path_from_mapping(str(name), inp)
                            if path:
                                files[path] += 1
            if role == "user" and text:
                # Skip pure tool-result user mirrors when huge and tagged
                if text.startswith("[") and "Result:" in text[:80]:
                    continue
                turns.append({"role": "user", "text": text})
            elif role == "assistant" and (text or tool_names):
                if "interrupted" in text.lower():
                    endings.append(text)
                turns.append(
                    {"role": "assistant", "text": text, "tools": tool_names}
                )

    mtime_label = iso_mtime(task_dir)
    return brief_from_turns(
        agent="dirac",
        session_id=cand.session_id,
        path=str(task_dir),
        cwd=cand.cwd,
        title=title,
        model=model or (str(cand.extra.get("modelId")) if cand.extra.get("modelId") else None),
        git_branch=None,
        mtime_label=mtime_label,
        turns=turns,
        files=files,
        skills=skills,
        ending_signals=endings,
        extras={"ulid": str(cand.extra["ulid"])} if cand.extra.get("ulid") else {},
    )


register(
    Adapter(
        name="dirac",
        identify=lambda p: p.is_dir() and any((p / name).is_file() for name in ("ui_messages.json", "api_conversation_history.json")),
        aliases=("dirac-cli",),
        discover=discover_dirac,
        extract=extract_dirac,
        roots=("~/.dirac/data/tasks", "~/.dirac/data/state/taskHistory.json"),
    )
)


# ---------------------------------------------------------------------------
# Goose
# ---------------------------------------------------------------------------


def goose_sessions_dir() -> Path:
    return home() / ".local" / "share" / "goose" / "sessions"


def _goose_read_meta(path: Path) -> dict:
    try:
        with path.open() as fh:
            line = fh.readline()
        if not line.strip():
            return {}
        obj = json.loads(line)
        if isinstance(obj, dict) and "working_dir" in obj:
            return obj
        if isinstance(obj, dict) and obj.get("role"):
            # older format without meta line
            return {"working_dir": None, "_no_meta": True}
    except (OSError, json.JSONDecodeError):
        return {}
    return {}


def discover_goose(cwd: str, session_id: str | None) -> list[Candidate]:
    root = goose_sessions_dir()
    if not root.is_dir():
        return []
    cwd_r = resolve_path(cwd)
    out: list[Candidate] = []
    for path in root.glob("*.jsonl"):
        if path.stat().st_size == 0:
            continue
        meta = _goose_read_meta(path)
        sid = path.stem
        match = None
        if session_id:
            sid_q = session_id.strip()
            match = match_session_id(sid_q, sid) or match_title(
                sid_q, str(meta.get("description") or "")
            )
            if not match:
                continue
        else:
            wd = meta.get("working_dir")
            if not wd or resolve_path(str(wd)) not in {cwd_r, cwd}:
                if str(wd) not in {cwd, cwd_r}:
                    continue
        out.append(
            Candidate(
                agent="goose",
                session_id=sid,
                cwd=str(meta.get("working_dir")) if meta.get("working_dir") else None,
                mtime=path.stat().st_mtime,
                title=str(meta.get("description") or "") or None,
                path=str(path),
                extra={"message_count": meta.get("message_count")},
                match=match,
            )
        )
    return out


def extract_goose(cand: Candidate) -> Brief:
    path = Path(cand.path or "")
    if not path.is_file():
        raise SystemExit(f"Goose session not found: {cand.path}")

    turns: list[dict[str, Any]] = []
    files: Counter[str] = Counter()
    skills: list[str] = []
    tools: Counter[str] = Counter()
    meta: dict = {}
    endings: list[str] = []

    with path.open() as fh:
        first = True
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if first and isinstance(obj, dict) and "working_dir" in obj and "role" not in obj:
                meta = obj
                first = False
                continue
            first = False
            if not isinstance(obj, dict):
                continue
            role = obj.get("role")
            content = obj.get("content")
            if role == "user":
                # toolResponse often arrives as user role
                if isinstance(content, list) and any(
                    isinstance(b, dict) and b.get("type") == "toolResponse"
                    for b in content
                ):
                    continue
                text = extract_text(content)
                text, found = clean_skill_injections(text)
                skills.extend(found)
                if text:
                    turns.append({"role": "user", "text": text})
            elif role == "assistant":
                text_parts: list[str] = []
                tool_names: list[str] = []
                if isinstance(content, list):
                    for block in content:
                        if not isinstance(block, dict):
                            continue
                        btype = block.get("type")
                        if btype == "text":
                            t = block.get("text") or ""
                            if t.strip():
                                text_parts.append(str(t))
                        elif btype == "toolRequest":
                            tc = block.get("toolCall") or {}
                            value = tc.get("value") if isinstance(tc, dict) else None
                            if not isinstance(value, dict):
                                value = block.get("toolCall") if isinstance(block.get("toolCall"), dict) else {}
                            name = (
                                (value or {}).get("name")
                                or block.get("name")
                                or "tool"
                            )
                            tool_names.append(str(name))
                            tools[str(name)] += 1
                            args = (value or {}).get("arguments") or {}
                            if isinstance(args, dict):
                                pth = path_from_mapping(str(name), args)
                                if pth:
                                    files[pth] += 1
                text = "\n".join(text_parts)
                if text or tool_names:
                    turns.append(
                        {"role": "assistant", "text": text, "tools": tool_names}
                    )

    return brief_from_turns(
        agent="goose",
        session_id=cand.session_id,
        path=str(path),
        cwd=str(meta.get("working_dir") or cand.cwd or ""),
        title=str(meta.get("description") or cand.title or "") or None,
        model=None,
        git_branch=None,
        mtime_label=iso_mtime(path),
        turns=turns,
        files=files,
        skills=skills,
        tools=tools,
        ending_signals=endings,
        extras={
            k: str(v)
            for k, v in {
                "message_count": meta.get("message_count"),
                "total_tokens": meta.get("total_tokens"),
            }.items()
            if v is not None
        },
    )


register(
    Adapter(
        name="goose",
        identify_explicit=lambda p: any(r.get("role") in ("user", "assistant") and isinstance(r.get("content"), (list, str)) for r in _json_records(p)),
        identify=lambda p: any(
            ("working_dir" in r and "role" not in r)
            or any(
                isinstance(c, dict) and c.get("type") in ("toolRequest", "toolResponse")
                for c in (r.get("content") if isinstance(r.get("content"), list) else [])
            )
            for r in _json_records(p)
        ),
        aliases=(),
        discover=discover_goose,
        extract=extract_goose,
        roots=("~/.local/share/goose/sessions",),
    )
)


# ---------------------------------------------------------------------------
# Cursor
# ---------------------------------------------------------------------------


def cursor_projects_root() -> Path:
    return home() / ".cursor" / "projects"


def encode_cursor_cwd(cwd: str) -> str:
    # /Users/foo/bar -> Users-foo-bar
    # Cursor strips the leading "/" and sanitizes [^A-Za-z0-9_-] (including
    # "." and "/") to "-" in project directory names.
    return re.sub(r"[^A-Za-z0-9_-]", "-", cwd.strip("/"))


def discover_cursor(cwd: str, session_id: str | None) -> list[Candidate]:
    root = cursor_projects_root()
    if not root.is_dir():
        return []
    out: list[Candidate] = []
    cwd_r = resolve_path(cwd)
    project_names = {encode_cursor_cwd(cwd), encode_cursor_cwd(cwd_r)}

    def consider(jsonl: Path, project_name: str) -> None:
        if "subagents" in jsonl.parts:
            return
        sid = jsonl.stem
        match = None
        if session_id:
            match = match_session_id(session_id.strip(), sid)
            if not match:
                return
        # recover cwd from project name best-effort
        recovered = "/" + project_name.replace("-", "/")
        # On macOS Users-... is correct enough for display; matching already done.
        out.append(
            Candidate(
                agent="cursor",
                session_id=sid,
                cwd=cwd_r if project_name in project_names else recovered,
                mtime=jsonl.stat().st_mtime,
                title=None,
                path=str(jsonl),
                match=match,
            )
        )

    if session_id:
        for jsonl in root.rglob("*.jsonl"):
            consider(jsonl, jsonl.parts[len(root.parts)] if len(jsonl.parts) > len(root.parts) else "")
        return out

    for name in project_names:
        project = root / name
        if not project.is_dir():
            continue
        for jsonl in project.glob("agent-transcripts/*/*.jsonl"):
            consider(jsonl, name)
        for jsonl in project.glob("agent-transcripts/*/*/*.jsonl"):
            # nested but skip handled in consider
            consider(jsonl, name)
    return out


def extract_cursor(cand: Candidate) -> Brief:
    path = Path(cand.path or "")
    if not path.is_file():
        raise SystemExit(f"Cursor transcript not found: {cand.path}")

    turns: list[dict[str, Any]] = []
    files: Counter[str] = Counter()
    skills: list[str] = []
    tools: Counter[str] = Counter()
    endings: list[str] = []

    with path.open() as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(obj, dict):
                continue
            if obj.get("type") == "turn_ended":
                endings.append(f"turn_ended: {obj.get('status') or 'unknown'}")
                continue
            role = obj.get("role")
            message = obj.get("message") or {}
            content = message.get("content") if isinstance(message, dict) else None
            if role == "user":
                text = extract_text(content)
                text, found = clean_skill_injections(text)
                skills.extend(found)
                if text:
                    turns.append({"role": "user", "text": text})
            elif role == "assistant":
                text = extract_text(content)
                tool_names: list[str] = []
                if isinstance(content, list):
                    for block in content:
                        if not isinstance(block, dict):
                            continue
                        if block.get("type") != "tool_use":
                            continue
                        name = block.get("name") or "tool"
                        tool_names.append(str(name))
                        tools[str(name)] += 1
                        inp = block.get("input") or {}
                        if isinstance(inp, dict):
                            pth = path_from_mapping(str(name), inp)
                            if pth:
                                files[pth] += 1
                if text or tool_names:
                    turns.append(
                        {"role": "assistant", "text": text, "tools": tool_names}
                    )

    return brief_from_turns(
        agent="cursor",
        session_id=cand.session_id,
        path=str(path),
        cwd=cand.cwd,
        title=cand.title,
        model=None,
        git_branch=None,
        mtime_label=iso_mtime(path),
        turns=turns,
        files=files,
        skills=skills,
        tools=tools,
        ending_signals=endings,
    )


register(
    Adapter(
        name="cursor",
        identify_explicit=lambda p: any(r.get("role") in ("user", "assistant") and isinstance(r.get("message"), dict) and "content" in r["message"] for r in _json_records(p)),
        identify=lambda p: (
            ("agent-transcripts" in p.parts and any(
                r.get("role") in ("user", "assistant") and isinstance(r.get("message"), dict)
                for r in _json_records(p)))
            or any(r.get("type") == "turn_ended" for r in _json_records(p))
        ),
        aliases=("cursor-agent", "cursor-cli"),
        discover=discover_cursor,
        extract=extract_cursor,
        roots=("~/.cursor/projects",),
    )
)


# ---------------------------------------------------------------------------
# Gemini CLI
# ---------------------------------------------------------------------------


def gemini_tmp_root() -> Path:
    return home() / ".gemini" / "tmp"


def _gemini_project_root(tmp_dir: Path) -> str | None:
    marker = tmp_dir / ".project_root"
    if marker.is_file():
        return marker.read_text().strip() or None
    # history mirror
    hist = home() / ".gemini" / "history" / tmp_dir.name / ".project_root"
    if hist.is_file():
        return hist.read_text().strip() or None
    return None


def discover_gemini(cwd: str, session_id: str | None) -> list[Candidate]:
    root = gemini_tmp_root()
    if not root.is_dir():
        return []
    cwd_r = resolve_path(cwd)
    out: list[Candidate] = []
    for tmp_dir in root.iterdir():
        if not tmp_dir.is_dir():
            continue
        chats = tmp_dir / "chats"
        if not chats.is_dir():
            continue
        project_cwd = _gemini_project_root(tmp_dir)
        if session_id is None:
            if not project_cwd or resolve_path(project_cwd) not in {cwd_r, cwd}:
                if project_cwd not in {cwd, cwd_r}:
                    continue
        for path in list(chats.glob("session-*.jsonl")) + list(
            chats.glob("session-*.json")
        ):
            sid = path.stem
            # session-2026-06-04T17-29-17fecec4 -> prefer trailing token
            short = sid.split("-")[-1] if "-" in sid else sid
            match = None
            if session_id:
                match = match_session_id(
                    session_id.strip(), short, sid, path.name
                )
                if not match:
                    continue
            out.append(
                Candidate(
                    agent="gemini",
                    session_id=short,
                    cwd=project_cwd,
                    mtime=path.stat().st_mtime,
                    title=None,
                    path=str(path),
                    extra={"tmp_dir": tmp_dir.name},
                    match=match,
                )
            )
    return out


def _iter_gemini_messages(path: Path) -> tuple[dict, list[dict]]:
    meta: dict = {}
    messages: list[dict] = []
    if path.suffix == ".json" and path.stat().st_size < 50_000_000:
        try:
            data = json.loads(path.read_text())
        except json.JSONDecodeError:
            data = None
        if isinstance(data, dict):
            meta = {
                k: data.get(k)
                for k in ("sessionId", "projectHash", "startTime", "lastUpdated")
                if k in data
            }
            if isinstance(data.get("messages"), list):
                return meta, list(data["messages"])
        if isinstance(data, list):
            return meta, [m for m in data if isinstance(m, dict)]

    with path.open() as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(obj, dict):
                continue
            if "sessionId" in obj and "type" not in obj:
                meta = obj
                continue
            if "$set" in obj and isinstance(obj["$set"], dict):
                s = obj["$set"]
                if isinstance(s.get("messages"), list):
                    messages = list(s["messages"])
                if "lastUpdated" in s:
                    meta["lastUpdated"] = s["lastUpdated"]
                continue
            if obj.get("type") in {
                "user",
                "gemini",
                "model",
                "assistant",
                "info",
                "error",
            }:
                messages.append(obj)
    return meta, messages


def extract_gemini(cand: Candidate) -> Brief:
    path = Path(cand.path or "")
    if not path.is_file():
        raise SystemExit(f"Gemini session not found: {cand.path}")
    meta, messages = _iter_gemini_messages(path)
    session_id = str(meta.get("sessionId") or cand.session_id)

    turns: list[dict[str, Any]] = []
    files: Counter[str] = Counter()
    skills: list[str] = []
    tools: Counter[str] = Counter()
    endings: list[str] = []
    model = None
    title = None

    for msg in messages:
        if not isinstance(msg, dict) or not isinstance(msg.get("type"), str):
            continue
        mtype = msg.get("type")
        if mtype == "info":
            continue
        if mtype == "error":
            endings.append(extract_text(msg.get("content")) or "error")
            continue
        if mtype == "user":
            text = extract_text(msg.get("content"))
            text, found = clean_skill_injections(text)
            skills.extend(found)
            if text:
                turns.append({"role": "user", "text": text})
            continue
        if mtype in {"gemini", "model", "assistant"}:
            if msg.get("model"):
                model = str(msg["model"])
            text = extract_text(msg.get("content"))
            # thoughts as weak signal if no text
            if not text.strip() and msg.get("thoughts"):
                thoughts = msg["thoughts"]
                if isinstance(thoughts, list) and thoughts:
                    last = thoughts[-1]
                    if isinstance(last, dict):
                        text = str(
                            last.get("description") or last.get("subject") or ""
                        )
            tool_names: list[str] = []
            for call in msg.get("toolCalls") or []:
                if not isinstance(call, dict):
                    continue
                name = call.get("name") or "tool"
                tool_names.append(str(name))
                tools[str(name)] += 1
                if name == "update_topic":
                    args = call.get("args") or {}
                    if isinstance(args, dict) and args.get("title"):
                        title = str(args["title"])
                args = call.get("args") or call.get("arguments") or {}
                if isinstance(args, dict):
                    pth = path_from_mapping(str(name), args)
                    if pth:
                        files[pth] += 1
            if text or tool_names:
                turns.append(
                    {"role": "assistant", "text": text, "tools": tool_names}
                )

    return brief_from_turns(
        agent="gemini",
        session_id=session_id,
        path=str(path),
        cwd=cand.cwd,
        title=title or cand.title,
        model=model,
        git_branch=None,
        mtime_label=iso_mtime(path),
        turns=turns,
        files=files,
        skills=skills,
        tools=tools,
        ending_signals=endings,
        extras={
            k: str(v)
            for k, v in {
                "projectHash": meta.get("projectHash"),
                "tmp_dir": cand.extra.get("tmp_dir"),
            }.items()
            if v
        },
    )


register(
    Adapter(
        name="gemini",
        identify=lambda p: any(isinstance(r.get("messages"), list) and ("sessionId" in r or "projectHash" in r) or ("sessionId" in r and "type" not in r) for r in _json_records(p)),
        identify_explicit=lambda p: any(r.get("type") in ("user", "gemini", "model", "assistant") and "content" in r for r in _json_records(p)),
        aliases=("gemini-cli",),
        discover=discover_gemini,
        extract=extract_gemini,
        roots=("~/.gemini/tmp", "~/.gemini/history"),
    )
)


# ---------------------------------------------------------------------------
# Antigravity / agy
# ---------------------------------------------------------------------------


def agy_app_data_dirs() -> list[Path]:
    env = os.environ.get("ANTIGRAVITY_APP_DATA_DIR")
    if env:
        return [Path(env).expanduser()]
    candidates = [
        home() / ".gemini" / "antigravity-cli",
        home() / ".gemini" / "antigravity",
    ]
    existing = [p for p in candidates if p.is_dir()]
    return existing or [candidates[0]]


def _agy_uri_to_path(uri: Any) -> str | None:
    if not isinstance(uri, str) or not uri.strip():
        return None
    raw = uri.strip()
    if raw.startswith("file://"):
        from urllib.parse import unquote, urlparse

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


def _agy_parse_workspace_uris(raw: Any) -> list[str]:
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, str) and raw.strip():
        decoded = parse_json_maybe(raw)
        items = decoded if isinstance(decoded, list) else [raw]
    else:
        return []
    out: list[str] = []
    for item in items:
        path = _agy_uri_to_path(item)
        if path:
            out.append(path)
    return out


def _agy_extract_protobuf_file_uris(blob: bytes) -> list[str]:
    out: list[str] = []

    def add_uri(raw_bytes: bytes) -> None:
        decoded = _agy_uri_to_path(raw_bytes.decode("utf-8", errors="ignore"))
        if decoded and decoded not in out:
            out.append(decoded)

    def scan_proto(buf: bytes, depth: int = 0) -> bool:
        if depth > 6 or not buf:
            return False
        i = 0
        n = len(buf)
        parsed_any = False
        while i < n:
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
            if wire == 0:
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
            elif wire == 1:
                if i + 8 > n:
                    return False
                i += 8
                parsed_any = True
            elif wire == 2:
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
            elif wire == 5:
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


def _agy_merge_record(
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


def _agy_load_metadata(root: Path) -> dict[str, dict[str, Any]]:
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
                    r[0]
                    for r in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')"
                    )
                }
                if "conversations_fts" in tables:
                    try:
                        for row in conn.execute(
                            "SELECT conversation_id FROM conversations_fts "
                            "WHERE chunk_index = -1 AND archived = 1"
                        ):
                            if isinstance(row[0], str) and row[0]:
                                archived_ids.add(row[0])
                    except sqlite3.Error:
                        pass
                if "conversation_summaries" in tables:
                    cols = {
                        r[1]
                        for r in conn.execute(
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
                        for row in conn.execute(
                            f"SELECT {', '.join(wanted)} FROM conversation_summaries"
                        ):
                            cid = row["conversation_id"]
                            if not isinstance(cid, str) or not cid:
                                continue
                            keys = set(row.keys())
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
                            _agy_merge_record(
                                records,
                                cid,
                                title=(row["title"] or "").strip() if "title" in keys else "",
                                workspaces=(
                                    _agy_parse_workspace_uris(row["workspace_uris"])
                                    if "workspace_uris" in keys
                                    else []
                                ),
                                status=(row["status"] or "").strip() if "status" in keys else "",
                                is_subagent=bool(parent) or depth > 0,
                            )
            except sqlite3.Error:
                pass
            finally:
                conn.close()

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
                try:
                    depth = int(
                        summary.get("NestingDepth")
                        or summary.get("nestingDepth")
                        or 0
                    )
                except (TypeError, ValueError):
                    depth = 0
                _agy_merge_record(
                    records,
                    cid,
                    title=str(summary.get("Title") or "").strip(),
                    workspaces=_agy_parse_workspace_uris(
                        summary.get("WorkspaceURIs")
                    ),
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
        if isinstance(data, dict):
            for k, v in data.items():
                if isinstance(k, str) and isinstance(v, str) and v:
                    _agy_merge_record(records, v, workspaces=[k])
    for cid in archived_ids:
        _agy_merge_record(records, cid, archived=True)
    return records


def _agy_active_ids() -> set[str]:
    ids: set[str] = set()
    for var in ("ANTIGRAVITY_CONVERSATION_ID", "ANTIGRAVITY_ROOT_CONVERSATION_ID"):
        val = (os.environ.get(var) or "").strip()
        if val:
            ids.add(val.lower())
    return ids


def _agy_decode_arg(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    stripped = value.strip()
    if not stripped:
        return value
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        return value


def _agy_infer_session_id(path: Path) -> str:
    parts = path.resolve().parts
    for idx in range(len(parts) - 1, -1, -1):
        if parts[idx] == "brain" and idx + 1 < len(parts):
            return parts[idx + 1]
    return path.stem


def _agy_pick_workspace(
    workspaces: list[str], preferred_cwd: str | None
) -> str | None:
    if not workspaces:
        return None
    if preferred_cwd:
        pref_r = resolve_path(preferred_cwd)
        for ws in workspaces:
            if ws in {preferred_cwd, pref_r} or resolve_path(ws) == pref_r:
                return ws
    return workspaces[0]


def _agy_infer_meta_from_jsonl_path(
    path: Path, preferred_cwd: str | None = None
) -> dict[str, Any]:
    resolved = path.resolve()
    parts = resolved.parts
    for idx in range(len(parts) - 1, 0, -1):
        if parts[idx] == "brain" and idx + 1 < len(parts):
            sid = parts[idx + 1]
            root = Path(*parts[:idx])
            configured = agy_app_data_dirs()
            try:
                root_r = root.resolve()
                configured_r = {r.resolve() for r in configured}
            except OSError:
                root_r = root
                configured_r = set()
            roots = configured if root_r in configured_r else [root]
            meta_map = _agy_merge_metadata_maps(roots)
            rec = meta_map.get(sid.lower())
            if rec:
                return {
                    "session_id": sid,
                    "title": rec.get("title") or None,
                    "cwd": _agy_pick_workspace(
                        list(rec.get("workspaces") or []), preferred_cwd
                    ),
                    "status": rec.get("status") or None,
                }
            return {"session_id": sid}
    return {}


def _agy_clean_user_content(raw: str) -> str:
    req = re.search(
        r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>",
        raw,
        flags=re.S,
    )
    if req:
        return req.group(1).strip()
    cleaned = re.sub(
        r"<ADDITIONAL_METADATA>.*?</ADDITIONAL_METADATA>",
        "",
        raw,
        flags=re.S,
    )
    cleaned = re.sub(r"<SKILL>.*?</SKILL>", "", cleaned, flags=re.S)
    return re.sub(r"</?USER_REQUEST>", "", cleaned).strip()


def _agy_as_bytes(val: Any) -> bytes:
    if isinstance(val, (bytes, bytearray)):
        return bytes(val)
    if isinstance(val, memoryview):
        return val.tobytes()
    if isinstance(val, str):
        return val.encode("utf-8", errors="ignore")
    return b""


def _agy_has_valid_tool_call(calls: Any) -> bool:
    return isinstance(calls, list) and any(
        isinstance(tc, dict)
        and isinstance(tc.get("name"), str)
        and bool(tc["name"].strip())
        for tc in calls
    )


def _agy_record_is_truncated(obj: dict[str, Any]) -> bool:
    trunc = obj.get("truncated_fields")
    return (
        isinstance(obj.get("step_index"), int)
        and isinstance(trunc, list)
        and any(isinstance(f, str) and f in {"content", "tool_calls"} for f in trunc)
    )


def _agy_record_has_content(obj: dict[str, Any]) -> bool:
    kind = obj.get("type")
    if not isinstance(kind, str):
        return False
    if kind == "USER_INPUT":
        content = obj.get("content")
        return isinstance(content, str) and bool(_agy_clean_user_content(content))
    if kind == "CHECKPOINT":
        content = obj.get("content")
        return isinstance(content, str) and bool(content.strip())
    if kind == "PLANNER_RESPONSE":
        content = obj.get("content")
        if isinstance(content, str) and content.strip():
            return True
        return _agy_has_valid_tool_call(obj.get("tool_calls"))
    return False


def _agy_db_has_content(path: Path) -> bool:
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
                blob = _agy_as_bytes(cell)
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


def _agy_jsonl_has_content(path: Path) -> bool:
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
                obj = parse_json_maybe(line)
                if not isinstance(obj, dict):
                    continue
                kind = obj.get("type")
                if not isinstance(kind, str) or kind not in {
                    "USER_INPUT",
                    "PLANNER_RESPONSE",
                    "CHECKPOINT",
                }:
                    continue
                if _agy_record_is_truncated(obj):
                    truncated_candidates.append((line_no, obj))
                    continue
                if _agy_record_has_content(obj):
                    return True
        if truncated_candidates:
            needed_steps = {obj["step_index"] for _, obj in truncated_candidates}
            needed_lines = {line_no for line_no, _ in truncated_candidates}
            by_line, by_step = _agy_load_full_overrides(
                path, needed_steps, needed_lines
            )
            for line_no, obj in truncated_candidates:
                resolved = _agy_resolve_full_record(line_no, obj, by_line, by_step)
                if _agy_record_has_content(resolved):
                    return True
    except OSError:
        return False
    return False


def _agy_merge_metadata_maps(roots: list[Path]) -> dict[str, dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for root in roots:
        if not root.is_dir():
            continue
        for rec in _agy_load_metadata(root).values():
            _agy_merge_record(
                merged,
                rec.get("session_id") or "",
                title=rec.get("title") or "",
                workspaces=list(rec.get("workspaces") or []),
                status=rec.get("status") or "",
                is_subagent=bool(rec.get("is_subagent")),
                archived=bool(rec.get("archived")),
            )
    return merged


def discover_agy(cwd: str, session_id: str | None) -> list[Candidate]:
    roots = [r for r in agy_app_data_dirs() if r.is_dir()]
    if not roots:
        return []
    query: str | None = None
    if session_id is not None:
        query = session_id.strip()
        if not query:
            return []
    cwd_r = resolve_path(cwd)
    active_ids = _agy_active_ids() if query is None else set()
    by_id: dict[str, tuple[tuple[int, int, float], Candidate]] = {}
    meta_map = _agy_merge_metadata_maps(roots)

    for root in roots:
        disk_by_key: dict[str, dict[str, Any]] = {}
        brain_dir = root / "brain"
        if brain_dir.is_dir():
            for tf in brain_dir.glob("*/.system_generated/logs/transcript.jsonl"):
                if tf.is_file():
                    sid = tf.parents[2].name
                    entry = disk_by_key.setdefault(
                        sid.lower(), {"jsonl": [], "db": []}
                    )
                    entry["jsonl"].append((sid, tf))
        convs_dir = root / "conversations"
        if convs_dir.is_dir():
            for db in convs_dir.glob("*.db"):
                if db.is_file():
                    sid = db.stem
                    entry = disk_by_key.setdefault(
                        sid.lower(), {"jsonl": [], "db": []}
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
                (item for item in jsonl_hits if _agy_jsonl_has_content(item[1])), None
            )
            usable_db = next(
                (item for item in db_hits if _agy_db_has_content(item[1])), None
            )
            if usable_jsonl is not None:
                sid, primary = usable_jsonl
                fmt = "jsonl"
                fallback_db = str(usable_db[1]) if usable_db is not None else (str(db_hits[0][1]) if db_hits else "")
                usable = True
            elif usable_db is not None:
                sid, primary = usable_db
                fmt = "db"
                fallback_db = ""
                usable = True
            elif jsonl_hits:
                sid, primary = jsonl_hits[0]
                fmt = "jsonl"
                fallback_db = str(db_hits[0][1]) if db_hits else ""
                usable = False
            elif db_hits:
                sid, primary = db_hits[0]
                fmt = "db"
                fallback_db = ""
                usable = False
            else:
                continue
            try:
                file_mtime = primary.stat().st_mtime
            except OSError:
                continue
            rank = (1 if usable else 0, 1 if fmt == "jsonl" else 0, file_mtime)
            prev = by_id.get(sid_key)
            if prev is not None and prev[0] >= rank:
                continue
            rec = meta_map.get(sid_key) or {}
            title = rec.get("title") or None
            workspaces = list(rec.get("workspaces") or [])
            match = None
            matched_cwd: str | None = _agy_pick_workspace(workspaces, cwd)
            if query is not None:
                match = match_session_id(query.lower(), sid_key) or match_title(
                    query, title
                )
                if not match:
                    continue
                if match != "exact" and not usable:
                    continue
            else:
                if (
                    not usable
                    or rec.get("is_subagent")
                    or rec.get("archived")
                    or sid_key in active_ids
                ):
                    continue
                ws_hit = next(
                    (
                        ws
                        for ws in workspaces
                        if ws in {cwd, cwd_r} or resolve_path(ws) == cwd_r
                    ),
                    None,
                )
                if ws_hit is None:
                    continue
                matched_cwd = ws_hit
            by_id[sid_key] = (
                rank,
                Candidate(
                    agent="agy",
                    session_id=sid,
                    cwd=matched_cwd,
                    mtime=file_mtime,
                    title=title,
                    path=str(primary),
                    extra={
                        "status": rec.get("status") or "",
                        "fallback_db": fallback_db,
                    },
                    match=match,
                ),
            )
    out = [cand for _, cand in by_id.values()]
    if query is not None and not any(c.match == "exact" for c in out):
        rec = meta_map.get(query.lower())
        if rec is not None:
            indexed_exact = rec.get("session_id") or query
            out.append(
                Candidate(
                    agent="agy",
                    session_id=indexed_exact,
                    cwd=_agy_pick_workspace(
                        list(rec.get("workspaces") or []), cwd
                    ),
                    mtime=0.0,
                    title=rec.get("title") or None,
                    path=str(
                        roots[0]
                        / "brain"
                        / indexed_exact
                        / ".system_generated"
                        / "logs"
                        / "transcript.jsonl"
                    ),
                    extra={
                        "status": rec.get("status") or "",
                        "fallback_db": "",
                        "missing_files": True,
                    },
                    match="exact",
                )
            )
    return out


def _agy_is_sqlite_db(path: Path) -> bool:
    return "steps" in _sqlite_tables(path) and {
        "idx",
        "step_payload",
        "task_details",
        "render_info",
    } <= _sqlite_columns(path, "steps")


def _agy_load_full_overrides(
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
                obj = parse_json_maybe(line)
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


def _agy_resolve_full_record(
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


def _agy_iter_records(path: Path) -> list[dict[str, Any]]:
    records: list[tuple[int, dict[str, Any]]] = []
    needed_steps: set[int] = set()
    needed_lines: set[int] = set()
    with path.open(errors="replace") as fh:
        for line_no, line in enumerate(fh):
            line = line.strip()
            if not line:
                continue
            obj = parse_json_maybe(line)
            if not isinstance(obj, dict):
                continue
            kind = obj.get("type")
            if not isinstance(kind, str):
                continue
            records.append((line_no, obj))
            if (
                kind in {"USER_INPUT", "PLANNER_RESPONSE", "CHECKPOINT"}
                and _agy_record_is_truncated(obj)
            ):
                needed_steps.add(obj["step_index"])
                needed_lines.add(line_no)

    by_line, by_step = _agy_load_full_overrides(path, needed_steps, needed_lines)
    if not by_line and not by_step:
        return [obj for _, obj in records]
    return [
        _agy_resolve_full_record(line_no, obj, by_line, by_step)
        if _agy_record_is_truncated(obj)
        else obj
        for line_no, obj in records
    ]


def _agy_jsonl_brief(path: Path, cand: Candidate) -> Brief:
    turns: list[dict[str, Any]] = []
    tools: Counter[str] = Counter()
    files: Counter[str] = Counter()
    skills: list[str] = []
    todos: list[str] = []
    ending_signals: list[str] = []
    trailing_errors: list[str] = []
    model: str | None = None
    last_status: str | None = None
    last_type: str | None = None
    last_err: str | None = None
    last_content = ""
    latest_checkpoint: str | None = None
    limit_snippets = (
        "rate limit",
        "usage limit",
        "session limit",
        "quota",
        "context length",
        "resource exhausted",
    )
    skip_tools = {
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
    file_keys = (
        "Path",
        "path",
        "file_path",
        "filePath",
        "TargetFile",
        "AbsolutePath",
        "filename",
    )

    for obj in _agy_iter_records(path):
        kind = obj["type"]
        status = obj.get("status") if isinstance(obj.get("status"), str) else None
        err_raw = obj.get("error")
        err = (
            str(err_raw).strip()
            if err_raw is not None and str(err_raw).strip()
            else None
        )
        raw_content = obj.get("content")
        content_str = raw_content.strip() if isinstance(raw_content, str) else ""
        last_type = kind
        last_status = status
        last_err = err
        last_content = content_str

        if kind == "USER_INPUT":
            if not content_str:
                continue
            for m in re.finditer(
                r"explicitly invoked the \(([^)]+)\) skill\b", raw_content
            ):
                if m.group(1).strip():
                    skills.append(m.group(1).strip())
            for m in re.finditer(
                r"(?:^|\n)/([A-Za-z0-9][A-Za-z0-9_.-]*)\s+is a \[Slash Command\]:",
                raw_content,
            ):
                if m.group(1).strip():
                    skills.append(m.group(1).strip())
            cleaned = _agy_clean_user_content(raw_content)
            if cleaned:
                turns.append({"role": "user", "text": cleaned})
                trailing_errors.clear()
                ending_signals.clear()

        elif kind == "PLANNER_RESPONSE":
            mval = obj.get("model")
            if isinstance(mval, str) and mval.strip():
                model = mval.strip()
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
                            raw_steps = _agy_decode_arg(args.get("steps"))
                            if isinstance(raw_steps, list):
                                latest = [
                                    f"[{str(s.get('status') or '?').strip()}] {truncate(s['title'], 200)}"
                                    for s in raw_steps
                                    if isinstance(s, dict)
                                    and isinstance(s.get("title"), str)
                                    and s["title"].strip()
                                ]
                                if latest:
                                    todos = latest
                        keys = (
                            ("file_path", "filePath", "TargetFile", "AbsolutePath")
                            if tname in skip_tools
                            else file_keys
                        )
                        for key in keys:
                            val = _agy_decode_arg(args.get(key))
                            if (
                                isinstance(val, str)
                                and val.strip()
                                and len(val.strip()) < 512
                                and "/.system_generated/steps/" not in val
                            ):
                                files[val.strip()] += 1
                                break

            is_limit = bool(content_str) and any(
                s in content_str.lower() for s in limit_snippets
            )
            if status in {"CANCELED", "CANCELLED", "ERROR"}:
                ending_signals.append(f"[{status}] {err or content_str or status}")
            elif is_limit:
                ending_signals.append(content_str)
            elif content_str or turn_tools:
                trailing_errors.clear()
                ending_signals.clear()

            if content_str or turn_tools:
                turns.append(
                    {"role": "assistant", "text": content_str, "tools": turn_tools}
                )

        elif kind == "CHECKPOINT":
            if content_str:
                latest_checkpoint = content_str

        elif kind == "GENERIC":
            if status in {"CANCELED", "CANCELLED"}:
                detail = err or truncate(content_str or "step canceled", 200)
                trailing_errors.append(f"[{status}] {detail}")
            elif status == "ERROR" or err:
                trailing_errors.append(
                    err or truncate(content_str or "tool error", 200)
                )

        elif kind == "SYSTEM_MESSAGE":
            if content_str and any(s in content_str.lower() for s in limit_snippets):
                ending_signals.append(content_str)

    if last_status == "RUNNING":
        ending_signals.append(f"mid-step ({last_type or 'unknown'} still RUNNING)")
    elif last_status in {"CANCELED", "CANCELLED"}:
        if last_type != "PLANNER_RESPONSE" or not ending_signals:
            detail = last_err or truncate(last_content or "canceled", 200)
            ending_signals.append(f"[{last_status}] {detail}")
    elif last_status == "ERROR":
        if last_type != "PLANNER_RESPONSE" or not ending_signals:
            detail = last_err or truncate(last_content or "error", 200)
            ending_signals.append(f"error: {detail}")
    elif trailing_errors and not ending_signals:
        ending_signals.append(f"trailing tool error: {trailing_errors[-1]}")

    if not (turns or tools or files or todos or latest_checkpoint):
        raise SystemExit(
            f"No recognizable Antigravity session content found in {path}"
        )

    preferred_cwd = cand.cwd or cand.extra.get("preferred_cwd")
    inferred = (
        _agy_infer_meta_from_jsonl_path(path, preferred_cwd=preferred_cwd)
        if cand.extra.get("explicit_path")
        else {}
    )
    sid = inferred.get("session_id") or (
        _agy_infer_session_id(path)
        if cand.extra.get("explicit_path")
        else cand.session_id
    )
    return brief_from_turns(
        agent="agy",
        session_id=sid,
        path=str(path),
        cwd=cand.cwd or inferred.get("cwd"),
        title=cand.title or inferred.get("title"),
        model=model,
        git_branch=None,
        mtime_label=iso_mtime(path),
        turns=turns,
        files=files,
        skills=skills,
        tools=tools,
        steps=todos,
        checkpoint=latest_checkpoint,
        ending_signals=ending_signals,
    )


def extract_agy(cand: Candidate) -> Brief:
    path = Path(cand.path or "")
    if not path.is_file():
        raise SystemExit(f"Antigravity session file not found: {cand.path}")

    if not _agy_is_sqlite_db(path):
        sib_args = ["--jsonl", str(path)]
        preferred_cwd = cand.cwd or cand.extra.get("preferred_cwd")
        if preferred_cwd:
            sib_args = ["--cwd", preferred_cwd, *sib_args]
        text = run_sibling_extractor("agy", sib_args)
        if text:
            return _brief_from_preformatted(text, agent="agy", cand=cand)
        try:
            return _agy_jsonl_brief(path, cand)
        except SystemExit:
            fallback_db = cand.extra.get("fallback_db")
            if fallback_db and Path(fallback_db).is_file():
                path = Path(fallback_db)
            else:
                raise

    conn = open_sqlite_ro(path)
    try:
        cwd = cand.cwd
        preferred_cwd = cand.cwd or cand.extra.get("preferred_cwd")
        try:
            blob_row = conn.execute(
                "SELECT data FROM trajectory_metadata_blob WHERE id = 'main' LIMIT 1"
            ).fetchone()
            if blob_row and blob_row[0] and not cwd:
                blob_workspaces = _agy_extract_protobuf_file_uris(
                    _agy_as_bytes(blob_row[0])
                )
                cwd = _agy_pick_workspace(blob_workspaces, preferred_cwd)
        except sqlite3.Error:
            pass

        printable: list[str] = []
        try:
            rows = conn.execute(
                "SELECT idx, step_payload, task_details, render_info FROM steps ORDER BY idx"
            ).fetchall()
        except sqlite3.Error:
            rows = []
        for row in rows:
            for cell in row[1:]:
                blob = _agy_as_bytes(cell)
                if not blob:
                    continue
                for match in re.findall(rb"[\x20-\x7e]{12,}", blob):
                    s = match.decode("ascii", errors="ignore").strip()
                    if s.startswith("file://"):
                        continue
                    if s.startswith("http"):
                        continue
                    if re.fullmatch(r"[A-Za-z0-9+/=_-]{20,}", s):
                        continue
                    printable.append(s)
    finally:
        conn.close()

    seen: set[str] = set()
    uniq: list[str] = []
    for s in printable:
        if s in seen:
            continue
        seen.add(s)
        uniq.append(s)

    turns: list[dict[str, Any]] = []
    interesting = [s for s in uniq if len(s) > 40 and " " in s][-12:]
    if not interesting:
        raise SystemExit(
            f"No recognizable Antigravity session content found in {path}"
        )
    for i, s in enumerate(interesting):
        role = "user" if i == 0 else "assistant"
        turns.append({"role": role, "text": s})

    notes = [
        "No JSONL transcript was found for this session; fell back to best-effort "
        "string extraction from the protobuf SQLite database."
    ]
    return brief_from_turns(
        agent="agy",
        session_id=cand.session_id,
        path=str(path),
        cwd=cwd,
        title=cand.title,
        model=None,
        git_branch=None,
        mtime_label=iso_mtime(path),
        turns=turns,
        files=Counter(),
        skills=[],
        ending_signals=[interesting[-1]] if interesting else [],
        notes=notes,
    )


def _identify_agy_path(path: Path) -> bool:
    if _agy_is_sqlite_db(path):
        return True
    return any(
        r.get("type") in ("USER_INPUT", "PLANNER_RESPONSE", "CHECKPOINT")
        and "step_index" in r
        for r in _json_records(path)
    )


register(
    Adapter(
        name="agy",
        identify=_identify_agy_path,
        aliases=("antigravity", "antigravity-cli", "jetski"),
        discover=discover_agy,
        extract=extract_agy,
        roots=lambda: tuple(str(r) for r in agy_app_data_dirs()),
    )
)


# ---------------------------------------------------------------------------
# First-class harnesses via sibling extractors or light adapters
# ---------------------------------------------------------------------------


def _skill_search_roots() -> list[Path]:
    # __file__ = .../<collection>/resume-from-agent/scripts/extract-session.py
    here = Path(__file__).resolve()
    roots: list[Path] = [
        here.parents[2],  # skills collection (repo or install tree)
        home() / ".agents" / "skills",
        home() / ".pi" / "agent" / "skills",
        codex_home() / "skills",
        home() / ".codex" / "skills",
        claude_config_dir() / "skills",
        home() / ".claude" / "skills",
        home() / ".cursor" / "skills",
    ]
    out: list[Path] = []
    seen: set[Path] = set()
    for r in roots:
        try:
            r = r.resolve()
        except OSError:
            continue
        if r in seen or not r.is_dir():
            continue
        seen.add(r)
        out.append(r)
    return out


def find_sibling_extractor(agent: str) -> Path | None:
    name = f"resume-from-{agent}"
    for root in _skill_search_roots():
        candidate = root / name / "scripts" / "extract-session.py"
        if candidate.is_file():
            return candidate
        # root may already be the skills collection
        for path in root.glob(f"**/resume-from-{agent}/scripts/extract-session.py"):
            if path.is_file():
                return path
    return None


def stamp_harness(text: str, harness: str) -> str:
    """Ensure top-matter `agent:` is the harness name.

    Sibling briefs (esp. OpenCode) may already have `agent:` for an in-session
    role; rename those to `session_agent:` so discovery stays unambiguous.
    Idempotent: safe to call more than once.
    """
    lines = text.splitlines()
    out: list[str] = []
    known = set(agent_aliases()) | set(ADAPTERS)
    in_header = True
    for i, line in enumerate(lines):
        if in_header and (not line.strip() or line.startswith("## ")):
            in_header = False
        if in_header and i < 30 and line.startswith("agent:"):
            val = line.split(":", 1)[1].strip()
            if val.lower() == harness.lower() or val.lower() in known:
                # Drop — single canonical harness line is inserted below.
                continue
            out.append(f"session_agent: {val}")
            continue
        if in_header and i < 30 and line.startswith("session_agent:"):
            out.append(line)
            continue
        out.append(line)
    if out and out[0].startswith("#"):
        out.insert(1, f"agent: {harness}")
    else:
        out.insert(0, f"agent: {harness}")
    body = "\n".join(out)
    if not body.endswith("\n"):
        body += "\n"
    return body


def run_sibling_extractor(agent: str, args: list[str]) -> str | None:
    script = find_sibling_extractor(agent)
    if not script:
        return None
    try:
        proc = subprocess.run(
            [sys.executable, str(script), *args],
            check=False,
            capture_output=True,
            text=True,
            timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    text = proc.stdout or ""
    if not text.strip():
        return None
    return stamp_harness(text, agent)


def run_sibling_path_extractor(agent: str, path: Path) -> str | None:
    """Use the harness-specific parser's explicit-path mode.

    Discovery has already chosen this file, so the sibling must render it
    rather than resolve the user's query again under its own rules.
    """
    return run_sibling_extractor(agent, ["--jsonl", str(path)])


def encode_claude_cwd(cwd: str) -> str:
    # Claude Code sanitizes [^A-Za-z0-9_-] (including "." and "/") to "-" in
    # project directory names; repeated hyphens are preserved.
    return re.sub(r"[^A-Za-z0-9_-]", "-", cwd)


def discover_claude(cwd: str, session_id: str | None) -> list[Candidate]:
    root = claude_config_dir() / "projects"
    if not root.is_dir():
        return []
    out: list[Candidate] = []
    if session_id:
        sid = session_id.strip()
        hits = list(
            dict.fromkeys(
                list(root.glob(f"*/{sid}.jsonl"))
                + list(root.rglob(f"{sid}.jsonl"))
            )
        )
        for path in hits:
            out.append(
                Candidate(
                    agent="claude",
                    session_id=path.stem,
                    cwd=None,
                    mtime=path.stat().st_mtime,
                    path=str(path),
                    match="exact",
                )
            )
        return out
    project = root / encode_claude_cwd(cwd)
    # also try resolved
    project2 = root / encode_claude_cwd(resolve_path(cwd))
    for proj in {project, project2}:
        if not proj.is_dir():
            continue
        for path in proj.glob("*.jsonl"):
            out.append(
                Candidate(
                    agent="claude",
                    session_id=path.stem,
                    cwd=cwd,
                    mtime=path.stat().st_mtime,
                    path=str(path),
                )
            )
    return out


def extract_claude_or_sibling(cand: Candidate) -> Brief:
    path = Path(cand.path or "")
    if cand.extra.get("explicit_path"):
        if not path.is_file():
            raise SystemExit(f"Claude transcript not found: {cand.path}")
        return _generic_jsonl_brief(
            path, agent="claude", session_id=cand.session_id, cwd=cand.cwd
        )
    if not path.is_file():
        raise SystemExit(f"Claude session found but transcript missing: {path}")
    text = run_sibling_path_extractor("claude", path)
    if text:
        return _brief_from_preformatted(text, agent="claude", cand=cand)
    # Minimal fallback parse
    return _generic_jsonl_brief(path, agent="claude", session_id=cand.session_id, cwd=cand.cwd)


def encode_pi_cwd(cwd: str) -> str:
    return "--" + cwd.strip("/").replace("/", "-") + "--"


def pi_session_id(path: Path) -> str:
    # Pi names transcripts <timestamp>_<session id>.jsonl.
    stem = path.stem
    return stem.split("_", 1)[1] if "_" in stem else stem


def pi_header_cwd(path: Path) -> str | None:
    """Return the cwd recorded in a Pi session's header line, if any."""
    try:
        with path.open() as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                obj = parse_json_maybe(line)
                if isinstance(obj, dict) and obj.get("type") == "session":
                    cwd = obj.get("cwd")
                    return cwd if isinstance(cwd, str) and cwd else None
                return None
    except (OSError, UnicodeDecodeError):
        return None
    return None


def discover_pi(cwd: str, session_id: str | None) -> list[Candidate]:
    root = home() / ".pi" / "agent" / "sessions"
    if not root.is_dir():
        return []
    out: list[Candidate] = []
    if session_id:
        sid = session_id.strip()
        for path in root.rglob(f"*{sid}*.jsonl"):
            real_id = pi_session_id(path)
            out.append(
                Candidate(
                    agent="pi",
                    session_id=real_id,
                    cwd=pi_header_cwd(path),
                    mtime=path.stat().st_mtime,
                    path=str(path),
                    match=match_session_id(sid, real_id, path.stem),
                )
            )
        return out
    for key in {encode_pi_cwd(cwd), encode_pi_cwd(resolve_path(cwd))}:
        project = root / key
        if not project.is_dir():
            continue
        for path in project.glob("*.jsonl"):
            # Distinct cwds can encode to one directory (a/b-c and a-b/c), so
            # the directory only narrows the search; the header decides.
            recorded = pi_header_cwd(path)
            if recorded is not None and not same_cwd(recorded, cwd):
                continue
            out.append(
                Candidate(
                    agent="pi",
                    session_id=pi_session_id(path),
                    cwd=recorded or cwd,
                    mtime=path.stat().st_mtime,
                    path=str(path),
                )
            )
    return out


def extract_pi_or_sibling(cand: Candidate) -> Brief:
    path = Path(cand.path or "")
    if cand.extra.get("explicit_path"):
        if not path.is_file():
            raise SystemExit(f"Pi session transcript not found: {cand.path}")
        text = run_sibling_path_extractor("pi", path)
        if text:
            return _brief_from_preformatted(text, agent="pi", cand=cand)
        return _generic_jsonl_brief(
            path, agent="pi", session_id=cand.session_id, cwd=cand.cwd
        )
    if not path.is_file():
        raise SystemExit(f"Pi session found but transcript missing: {path}")
    text = run_sibling_path_extractor("pi", path)
    if text:
        return _brief_from_preformatted(text, agent="pi", cand=cand)
    return _generic_jsonl_brief(path, agent="pi", session_id=cand.session_id, cwd=cand.cwd)


def load_codex_thread_names() -> dict[str, str]:
    path = codex_home() / "session_index.jsonl"
    if not path.is_file():
        return {}

    names: dict[str, str] = {}
    try:
        with path.open() as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(obj, dict):
                    continue
                session_id = obj.get("id")
                thread_name = obj.get("thread_name")
                if session_id and thread_name:
                    names[str(session_id)] = str(thread_name)
    except OSError:
        return {}
    return names


def codex_session_id(path: Path) -> str:
    """Session id from a rollout's session_meta, else its filename uuid."""
    try:
        with path.open() as fh:
            obj = json.loads(fh.readline() or "{}")
        payload = obj.get("payload") if isinstance(obj, dict) else None
        if isinstance(payload, dict):
            sid = payload.get("session_id") or payload.get("id")
            if sid:
                return str(sid)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        pass
    m = re.search(
        r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
        path.stem,
    )
    return m.group(0) if m else path.stem


def discover_codex(cwd: str, session_id: str | None) -> list[Candidate]:
    root = codex_home() / "sessions"
    if not root.is_dir():
        return []
    out: list[Candidate] = []
    cwd_r = resolve_path(cwd)
    if session_id:
        sid = session_id.strip()
        hits: list[tuple[Path, str, str | None]] = []
        for path in root.rglob(f"*{sid}*.jsonl"):
            real_id = codex_session_id(path)
            hits.append(
                (path, real_id, match_session_id(sid, real_id, path.stem))
            )
        if not hits:
            names = load_codex_thread_names()
            matched_ids = [
                candidate_id
                for candidate_id, name in names.items()
                if match_title(sid, name)
            ]
            for candidate_id in matched_ids:
                hits.extend(
                    (path, candidate_id, "title")
                    for path in root.rglob(f"*{candidate_id}*.jsonl")
                )
        for path, candidate_id, match in hits:
            out.append(
                Candidate(
                    agent="codex",
                    session_id=candidate_id,
                    cwd=None,
                    mtime=path.stat().st_mtime,
                    path=str(path),
                    match=match,
                )
            )
        return out
    for path in root.rglob("rollout-*.jsonl"):
        try:
            with path.open() as fh:
                line = fh.readline()
            obj = json.loads(line) if line.strip() else {}
        except (OSError, json.JSONDecodeError):
            continue
        payload = obj.get("payload") or {}
        meta_cwd = payload.get("cwd")
        if not meta_cwd or resolve_path(str(meta_cwd)) not in {cwd_r, cwd}:
            continue
        sid = payload.get("session_id") or payload.get("id") or path.stem
        out.append(
            Candidate(
                agent="codex",
                session_id=str(sid),
                cwd=str(meta_cwd),
                mtime=path.stat().st_mtime,
                path=str(path),
            )
        )
    return out


def extract_codex_or_sibling(cand: Candidate) -> Brief:
    path = Path(cand.path or "")
    if cand.extra.get("explicit_path"):
        if not path.is_file():
            raise SystemExit(f"Codex rollout not found: {cand.path}")
        text = run_sibling_path_extractor("codex", path)
        if text:
            return _brief_from_preformatted(text, agent="codex", cand=cand)
        return _codex_rollout_brief(path, session_id=cand.session_id)
    if not path.is_file():
        raise SystemExit(f"Codex session found but rollout missing: {path}")
    text = run_sibling_path_extractor("codex", path)
    if text:
        return _brief_from_preformatted(text, agent="codex", cand=cand)
    return _codex_rollout_brief(path, session_id=cand.session_id)


def discover_opencode(cwd: str, session_id: str | None) -> list[Candidate]:
    db = Path(
        os.environ.get("OPENCODE_DB")
        or (home() / ".local" / "share" / "opencode" / "opencode.db")
    )
    if not db.is_file():
        return []
    conn = open_sqlite_ro(db)
    try:
        # Detect columns defensively
        cols = {
            r[1]
            for r in conn.execute("PRAGMA table_info(session)").fetchall()
        }
        if "id" not in cols:
            return []
        cwd_r = resolve_path(cwd)
        if session_id:
            sid = session_id.strip()
            clauses = ["id = ? OR id LIKE ?"]
            params: list[str] = [sid, f"%{sid}%"]
            order_cases = ["WHEN id = ? THEN 0", "WHEN id LIKE ? THEN 1"]
            order_params: list[str] = [sid, f"{sid}%"]
            if "slug" in cols:
                clauses.append("slug = ? OR slug LIKE ?")
                params.extend([sid, f"%{sid}%"])
                order_cases.append("WHEN slug = ? THEN 2")
                order_cases.append("WHEN slug LIKE ? THEN 3")
                order_params.extend([sid, f"{sid}%"])
            if "title" in cols:
                clauses.append(
                    "ifnull(title, '') = ? OR lower(ifnull(title, '')) LIKE lower(?)"
                )
                params.extend([sid, f"%{sid}%"])
                order_cases.append("WHEN title = ? THEN 4")
                order_cases.append("WHEN lower(ifnull(title, '')) LIKE lower(?) THEN 5")
                order_params.extend([sid, f"{sid}%"])
            time_parts = [c for c in ("time_updated", "time_created") if c in cols]
            if len(time_parts) > 1:
                time_expr = f"COALESCE({', '.join(time_parts)})"
            elif time_parts:
                time_expr = time_parts[0]
            else:
                time_expr = "rowid"
            sql = f"""
                SELECT * FROM session
                WHERE {' OR '.join(clauses)}
                ORDER BY
                  CASE
                    {' '.join(order_cases)}
                    ELSE 6
                  END,
                  {time_expr} DESC
                LIMIT 10
            """
            rows = conn.execute(sql, params + order_params).fetchall()
        else:
            clauses = []
            params = []
            for col in ("directory", "path"):
                if col in cols:
                    clauses.append(f"{col} = ? OR {col} = ?")
                    params.extend([cwd, cwd_r])
            if not clauses:
                return []
            sql = f"SELECT * FROM session WHERE {' OR '.join(clauses)} ORDER BY rowid DESC LIMIT 20"
            rows = conn.execute(sql, params).fetchall()
        out: list[Candidate] = []
        for row in rows:
            data = dict(row)
            sid = str(data.get("id"))
            directory = data.get("directory") or data.get("path")
            # time fields may be ms
            ts = data.get("time_updated") or data.get("time_created") or 0
            try:
                mtime = float(ts)
                if mtime > 10_000_000_000:
                    mtime = mtime / 1000.0
            except (TypeError, ValueError):
                mtime = db.stat().st_mtime
            extra = {}
            if data.get("slug"):
                extra["slug"] = str(data["slug"])
            match = None
            if session_id:
                # A slug is a human label like a title, not an id.
                match = match_session_id(session_id.strip(), sid) or match_title(
                    session_id.strip(), data.get("slug"), data.get("title")
                )
            out.append(
                Candidate(
                    agent="opencode",
                    session_id=sid,
                    cwd=str(directory) if directory else None,
                    mtime=mtime,
                    title=str(data["title"]) if data.get("title") else None,
                    path=str(db),
                    extra=extra,
                    match=match,
                )
            )
        return out
    except sqlite3.Error:
        return []
    finally:
        conn.close()


def extract_opencode_or_sibling(cand: Candidate) -> Brief:
    # Pass the selected store and real id so the sibling cannot re-resolve
    # the user's query to a different session. Give it a private database so
    # its SQLite connection cannot alter the source WAL or shared-memory file.
    with tempfile.TemporaryDirectory(prefix="resume-opencode-") as tmp:
        copy = Path(tmp) / "snapshot.db"
        source = open_sqlite_ro(Path(cand.path or ""))
        try:
            _require_database_columns(source, "opencode", Path(cand.path or ""), {
                "message": {"id", "session_id", "time_created", "data"},
                "part": {"id", "session_id", "message_id", "time_created", "data"},
                "todo": {"session_id", "content", "status", "priority", "position"},
                "session": {"id", "model", "slug", "title", "directory", "path", "agent",
                            "version", "time_updated", "time_created", "time_archived"},
            })
            if not source.execute("SELECT 1 FROM part WHERE session_id = ? LIMIT 1", (cand.session_id,)).fetchone():
                _require_database_columns(source, "opencode", Path(cand.path or ""), {
                    "session_message": {"session_id", "type", "data", "time_created", "seq"},
                })
            target = sqlite3.connect(copy)
            try:
                source.backup(target)
            finally:
                target.close()
        finally:
            source.close()
        text = run_sibling_extractor(
            "opencode",
            ["--cwd", cand.cwd or os.getcwd(), "--db", str(copy), cand.session_id],
        )
        if text:
            text = text.replace(f"db: {copy}\n", f"db: {cand.path}\n")
    if text:
        return _brief_from_preformatted(text, agent="opencode", cand=cand)
    raise SystemExit(
        "OpenCode session found but sibling extractor unavailable; "
        "install resume-from-opencode or pass a different agent"
    )


def _brief_from_preformatted(text: str, agent: str, cand: Candidate) -> Brief:
    """Wrap sibling extractor stdout as a Brief for unified note injection."""
    # Parse a few fields for Candidate consistency; keep body as ending/raw.
    session_id = cand.session_id
    cwd = cand.cwd
    title = cand.title
    path = cand.path
    mtime_label = None
    for line in text.splitlines()[:40]:
        if line.startswith("session_id:"):
            session_id = line.split(":", 1)[1].strip()
        elif line.startswith("cwd:"):
            cwd = line.split(":", 1)[1].strip()
        elif line.startswith("title:") or line.startswith("name:"):
            title = line.split(":", 1)[1].strip()
        elif line.startswith("path:"):
            path = line.split(":", 1)[1].strip()
        elif line.startswith("mtime:") or line.startswith("updated:"):
            mtime_label = line.split(":", 1)[1].strip()
    brief = Brief(
        agent=agent,
        session_id=session_id,
        path=path,
        cwd=cwd,
        title=title,
        mtime_label=mtime_label,
    )
    # Stash full text in extras for main() to print directly.
    brief.extras["__raw__"] = text
    return brief


def _codex_rollout_payloads(path: Path) -> list[dict]:
    """Parse a Codex rollout JSONL; raise SystemExit if it isn't codex format."""
    payloads: list[dict] = []
    identified = False
    with path.open() as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(obj, dict):
                continue
            payload = obj.get("payload")
            if not isinstance(payload, dict):
                continue
            if obj.get("type") in {
                "session_meta",
                "response_item",
                "event_msg",
                "turn_context",
            } or payload.get("type"):
                identified = True
                entry = dict(payload)
                if obj.get("type") and "_event_type" not in entry:
                    entry["_event_type"] = obj.get("type")
                payloads.append(entry)
    if not identified:
        raise SystemExit(
            f"Could not identify {path} as a codex rollout: no payload records found"
        )
    return payloads


def _codex_rollout_brief(path: Path, session_id: str | None = None) -> Brief:
    payloads = _codex_rollout_payloads(path)

    sid = session_id or path.stem
    cwd: str | None = None
    git_branch: str | None = None
    model: str | None = None
    turns: list[dict[str, Any]] = []
    files: Counter[str] = Counter()
    tools: Counter[str] = Counter()
    skills: list[str] = []
    endings: list[str] = []

    for payload in payloads:
        ptype = payload.get("type")
        event_type = payload.get("_event_type") or ptype
        if event_type == "session_meta" or ptype == "session_meta":
            sid = str(payload.get("id") or sid)
            cwd = str(payload.get("cwd")) if payload.get("cwd") else cwd
            git = payload.get("git")
            if isinstance(git, dict) and git.get("branch"):
                git_branch = str(git["branch"])
        elif event_type == "turn_context" or ptype == "turn_context":
            if payload.get("model"):
                model = str(payload["model"])
        elif event_type == "event_msg" or ptype in {
            "turn_aborted",
            "task_complete",
            "turn_complete",
            "error",
            "stream_error",
        }:
            et = payload.get("type") if event_type == "event_msg" else ptype
            if et == "turn_aborted":
                reason = payload.get("reason")
                endings.append(
                    f"turn_aborted: {reason}" if reason else "turn_aborted"
                )
            elif et in {"task_complete", "turn_complete"}:
                endings.append(f"event: {et}")
            elif et in {"error", "stream_error"}:
                msg = payload.get("message") or payload.get("error") or et
                endings.append(f"{et}: {msg}")
            continue
        elif ptype == "function_call":
            name = str(payload.get("name") or "tool")
            tools[name] += 1
            args = parse_json_maybe(payload.get("arguments"))
            if isinstance(args, dict):
                file_path = path_from_mapping(name, args)
                if file_path:
                    files[file_path] += 1
            continue
        elif ptype == "custom_tool_call":
            name = str(payload.get("name") or "tool")
            tools[name] += 1
            blob = payload.get("input")
            if isinstance(blob, (dict, list)):
                blob = json.dumps(blob)
            elif blob is None:
                blob = ""
            files.update(paths_from_tool_text(str(blob)))
            continue
        elif ptype in ("function_call_output", "custom_tool_call_output"):
            continue

        role = payload.get("role")
        if role not in ("user", "assistant"):
            continue
        text = extract_text(payload.get("content"))
        if role == "user":
            text, found = clean_skill_injections(text)
            skills.extend(found)
            if text:
                turns.append({"role": "user", "text": text})
        elif text:
            turns.append({"role": "assistant", "text": text})

    return brief_from_turns(
        agent="codex",
        session_id=sid,
        path=str(path),
        cwd=cwd,
        title=None,
        model=model,
        git_branch=git_branch,
        mtime_label=iso_mtime(path),
        turns=turns,
        files=files,
        skills=skills,
        tools=tools,
        ending_signals=endings or None,
        notes=None,
    )


def _generic_jsonl_brief(
    path: Path, agent: str, session_id: str, cwd: str | None
) -> Brief:
    turns: list[dict[str, Any]] = []
    files: Counter[str] = Counter()
    skills: list[str] = []
    with path.open() as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(obj, dict):
                continue
            if agent == "pi" and obj.get("type") == "session":
                # Recorded identity takes precedence over explicit-path defaults.
                recorded_id = obj.get("id")
                recorded_cwd = obj.get("cwd")
                if isinstance(recorded_id, str) and recorded_id:
                    session_id = recorded_id
                if isinstance(recorded_cwd, str) and recorded_cwd:
                    cwd = recorded_cwd
            message = obj.get("message") if isinstance(obj.get("message"), dict) else obj
            # Pi wraps turns as {"type": "message", "message": {"role": ...}} (#177).
            role = message.get("role") or obj.get("role") or obj.get("type")
            content = message.get("content") if isinstance(message, dict) else None
            text = extract_text(content) if content is not None else extract_text(
                obj.get("text") or obj.get("content")
            )
            text, found = clean_skill_injections(text or "")
            skills.extend(found)
            tool_names: list[str] = []
            if isinstance(content, list):
                for block in content:
                    if not isinstance(block, dict):
                        continue
                    if block.get("type") in ("tool_use", "toolCall"):
                        name = block.get("name") or "tool"
                        tool_names.append(str(name))
                        inp = block.get("input") or parse_json_maybe(
                            block.get("arguments")
                        )
                        if isinstance(inp, dict):
                            pth = path_from_mapping(str(name), inp)
                            if pth:
                                files[pth] += 1
            if role in ("user", "human") and text:
                turns.append({"role": "user", "text": text})
            elif role in ("assistant", "ai", "model", "gemini") and (
                text or tool_names
            ):
                turns.append(
                    {"role": "assistant", "text": text, "tools": tool_names}
                )
    return brief_from_turns(
        agent=agent,
        session_id=session_id,
        path=str(path),
        cwd=cwd,
        title=None,
        model=None,
        git_branch=None,
        mtime_label=iso_mtime(path),
        turns=turns,
        files=files,
        skills=skills,
        notes=["Parsed with generic JSONL fallback."],
    )


register(
    Adapter(
        name="claude",
        identify=lambda p: any(
            r.get("type") in ("ai-title", "last-prompt")
            or (r.get("type") in ("user", "assistant") and isinstance(r.get("message"), dict))
            for r in _json_records(p)
        ),
        aliases=("claude-code", "anthropic"),
        discover=discover_claude,
        extract=extract_claude_or_sibling,
        roots=claude_roots,
    )
)
register(
    Adapter(
        name="pi",
        identify=lambda p: any(
            (r.get("type") == "session" and (r.get("id") or r.get("cwd")))
            or (r.get("type") == "message" and isinstance(r.get("message"), dict)
                and r["message"].get("role") in ("user", "assistant"))
            for r in _json_records(p)
        ),
        aliases=("pi-coding-agent",),
        discover=discover_pi,
        extract=extract_pi_or_sibling,
        roots=("~/.pi/agent/sessions",),
    )
)
register(
    Adapter(
        name="codex",
        identify=lambda p: any(
            r.get("type") in ("session_meta", "response_item", "event_msg", "turn_context")
            and isinstance(r.get("payload"), dict) for r in _json_records(p)
        ),
        aliases=("codex-cli",),
        discover=discover_codex,
        extract=extract_codex_or_sibling,
        roots=codex_roots,
    )
)
register(
    Adapter(
        name="opencode",
        identify=lambda p: {"session", "message", "part"} <= _sqlite_tables(p),
        candidate_from_path=lambda p: _database_candidate(p, "opencode", "session", ("time_updated", "time_created")),
        aliases=("open-code",),
        discover=discover_opencode,
        extract=extract_opencode_or_sibling,
        roots=("~/.local/share/opencode/opencode.db",),
    )
)


# Auggie placeholder — discover always empty until store is known.
def discover_auggie(cwd: str, session_id: str | None) -> list[Candidate]:
    return []


def extract_auggie(cand: Candidate) -> Brief:
    raise SystemExit("Auggie/Augment session store is not configured on this machine")


register(
    Adapter(
        name="auggie",
        aliases=("augment", "augment-cli"),
        discover=discover_auggie,
        extract=extract_auggie,
        roots=("(unknown — auggie not observed on this machine)",),
    )
)


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------


def rank_candidates(candidates: list[Candidate]) -> list[Candidate]:
    """Best match tier first, newest first within a tier."""
    return sorted(candidates, key=Candidate.sort_key)


def discover_all(
    cwd: str,
    session_id: str | None,
    agent_filter: str | None,
) -> list[Candidate]:
    aliases = agent_aliases()
    if agent_filter:
        key = aliases.get(agent_filter.lower())
        if not key:
            known = ", ".join(sorted(ADAPTERS))
            raise SystemExit(
                f"Unknown agent {agent_filter!r}. Known: {known}"
            )
        adapters = [ADAPTERS[key]]
    else:
        adapters = list(ADAPTERS.values())

    found: list[Candidate] = []
    errors: list[str] = []
    for adapter in adapters:
        try:
            found.extend(adapter.discover(cwd, session_id))
        except Exception as exc:  # noqa: BLE001 — keep discovery resilient
            errors.append(f"{adapter.name}: {exc}")
    # de-dupe by (agent, session_id, path)
    uniq: dict[tuple[str, str, str | None], Candidate] = {}
    for c in found:
        uniq[(c.agent, c.session_id, c.path)] = c
    ranked = rank_candidates(list(uniq.values()))
    if not ranked and errors and agent_filter:
        raise SystemExit(
            "Discovery failed for "
            + agent_filter
            + ":\n"
            + "\n".join(errors)
        )
    return ranked


def format_list(candidates: list[Candidate]) -> str:
    if not candidates:
        return "No matching sessions.\n"
    lines = ["# Session candidates (best match first, then newest)", ""]
    for i, c in enumerate(candidates[:30], 1):
        ts = datetime.fromtimestamp(c.mtime).isoformat(timespec="seconds") if c.mtime else "?"
        title = f" — {c.title}" if c.title else ""
        cwd = f" cwd={c.cwd}" if c.cwd else ""
        path = f" path={c.path}" if c.path else ""
        match = f"  match={c.match}" if c.match else ""
        lines.append(
            f"{i}. {c.agent}  id={c.session_id}{match}  mtime={ts}{title}{cwd}{path}"
        )
    if len(candidates) > 30:
        lines.append(f"… and {len(candidates) - 30} more")
    return "\n".join(lines) + "\n"


def pick_candidate(
    candidates: list[Candidate],
) -> tuple[Candidate, list[str]]:
    if not candidates:
        raise SystemExit("No matching sessions.")
    winner = candidates[0]
    notes: list[str] = []
    if len(candidates) > 1:
        runner = candidates[1]
        delta = abs(winner.mtime - runner.mtime)
        if runner.agent != winner.agent and delta <= 300:
            notes.append(
                f"Close runner-up: {runner.agent} id={runner.session_id} "
                f"({int(delta)}s apart). Pass the agent name to force it."
            )
        notes.append(
            f"Selected {winner.agent} over {len(candidates) - 1} other match(es)."
        )
        newer = [c for c in candidates[1:] if c.mtime > winner.mtime]
        if newer:
            tiers = ", ".join(sorted({c.match or "unranked" for c in newer}))
            notes.append(
                f"Preferred {winner.match} match over {len(newer)} newer "
                f"{tiers} match(es)."
            )
    return winner, notes


def extract_path_with_adapter(
    adapter: Adapter,
    path: Path,
    *,
    identified: bool = False,
    preferred_cwd: str | None = None,
) -> Brief:
    if not identified and not adapter.identify(path) and not (
        adapter.identify_explicit(path)
        and not any(other.identify(path) for other in ADAPTERS.values() if other is not adapter)
    ):
        raise SystemExit(f"Could not identify {path} as {adapter.name} content.")
    try:
        cand = adapter.candidate_from_path(path)
        if preferred_cwd:
            cand.extra["preferred_cwd"] = preferred_cwd
        brief = adapter.extract(cand)
    except (sqlite3.DatabaseError, UnicodeDecodeError, OSError) as exc:
        raise SystemExit(f"Could not parse {path} as {adapter.name} content: {exc}") from None
    _require_identified_content(adapter, path, brief)
    return brief


def _require_identified_content(adapter: Adapter, path: Path, brief: Brief) -> None:
    raw = brief.extras.get("__raw__")
    if raw:
        has_messages = any(
            section in {
                "## Opening goal",
                "## Recent turns",
                "## Latest compaction checkpoint",
            }
            for section in raw.splitlines()
        )
    else:
        has_messages = bool(
            brief.opening_users
            or brief.recent_turns
            or brief.ending
            or brief.checkpoint
        )
    if not has_messages:
        raise SystemExit(
            f"Could not identify {path} as a {adapter.name} session "
            "(no recognizable messages); refusing to emit a brief."
        )


def extract_path_generic(
    path: Path,
    agent_label: str = "unknown",
    *,
    preferred_cwd: str | None = None,
) -> Brief:
    _json_values.cache_clear()
    _sqlite_tables.cache_clear()
    try:
        if agent_label and agent_label != "unknown":
            key = agent_aliases().get(agent_label.lower())
            if not key:
                known = ", ".join(sorted(ADAPTERS))
                raise SystemExit(f"Unknown agent {agent_label!r} for path {path}. Known: {known}")
            return extract_path_with_adapter(
                ADAPTERS[key], path, preferred_cwd=preferred_cwd
            )
        matches = [adapter for adapter in ADAPTERS.values() if adapter.identify(path)]
        if len(matches) > 1:
            names = ", ".join(adapter.name for adapter in matches)
            raise SystemExit(f"Ambiguous transcript format for {path}: {names}; pass --agent to select a parser.")
        if not matches:
            raise SystemExit(f"Could not identify {path} as a supported transcript format; pass --agent to select a parser.")
        return extract_path_with_adapter(
            matches[0], path, identified=True, preferred_cwd=preferred_cwd
        )
    except UnsafeSnapshotError as exc:
        raise SystemExit(f"Could not safely read {path}: {exc}") from None
    except (TypeError, AttributeError, ValueError) as exc:
        raise SystemExit(f"Could not parse malformed content in {path}: {exc}") from None
    finally:
        _json_values.cache_clear()
        _sqlite_tables.cache_clear()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Extract a resume brief from the latest (or specified) coding-agent "
            "session across known stores."
        )
    )
    parser.add_argument(
        "--cwd",
        default=None,
        help="Workspace cwd used to find sessions (default: process cwd)",
    )
    parser.add_argument(
        "--agent",
        default=None,
        help="Restrict to one agent (hermes, dirac, goose, cursor, gemini, agy, claude, …)",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="List matching candidates instead of extracting a brief",
    )
    parser.add_argument(
        "--path",
        default=None,
        help="Explicit transcript/db path (skips discovery)",
    )
    parser.add_argument(
        "ref",
        nargs="*",
        help=(
            "Optional agent name and/or session id. "
            "Examples: hermes | 20260701_134450_4ae33b | goose 20251016_150658"
        ),
    )
    args = parser.parse_args(argv)

    agent_filter = args.agent
    session_id = None
    aliases = agent_aliases()

    for token in args.ref:
        if agent_filter is None and token.lower() in aliases:
            agent_filter = aliases[token.lower()]
        elif session_id is None:
            session_id = token
        else:
            # allow multi-word title search joined
            session_id = f"{session_id} {token}"

    if session_id is not None and not session_id.strip():
        raise SystemExit("Session id cannot be blank")

    effective_cwd = args.cwd if args.cwd is not None else str(Path.cwd())

    if args.path:
        path = Path(args.path).expanduser()
        if not path.exists():
            raise SystemExit(f"Path not found: {path}")
        label = agent_filter or "unknown"
        brief = extract_path_generic(
            path, agent_label=label, preferred_cwd=args.cwd
        )
        raw = brief.extras.pop("__raw__", None)
        if raw:
            sys.stdout.write(raw)
            if not raw.endswith(chr(10)):
                sys.stdout.write(chr(10))
        else:
            sys.stdout.write(render_brief(brief))
        return 0

    candidates = discover_all(effective_cwd, session_id, agent_filter)
    canonical_filter = (
        agent_aliases().get(agent_filter.lower(), agent_filter)
        if agent_filter
        else None
    )
    if args.list:
        listed_candidates = [
            c for c in candidates if not c.extra.get("missing_files")
        ]
        sys.stdout.write(format_list(listed_candidates))
        if not listed_candidates:
            roots = []
            for a in ADAPTERS.values():
                if canonical_filter and a.name != canonical_filter:
                    continue
                roots.extend(a.roots)
            sys.stdout.write(
                "Probed: " + ", ".join(roots) + "\n"
            )
        return 0 if listed_candidates else 1

    if not candidates:
        roots: list[str] = []
        for a in ADAPTERS.values():
            if canonical_filter and a.name != canonical_filter:
                continue
            roots.extend(a.roots)
        msg = f"No sessions found for cwd {effective_cwd!r}"
        if agent_filter:
            msg += f" agent={agent_filter}"
        if session_id:
            msg += f" id={session_id!r}"
        msg += "\nProbed: " + ", ".join(roots)
        raise SystemExit(msg)

    winner, notes = pick_candidate(candidates)
    adapter = ADAPTERS[winner.agent]
    brief = adapter.extract(winner)
    brief.notes = notes + list(brief.notes)

    raw = brief.extras.pop("__raw__", None)
    if raw:
        # Sibling extractor already rendered a full brief; inject discovery notes.
        raw = stamp_harness(raw, winner.agent)
        if notes:
            lines = raw.splitlines()
            insert_at = 1
            for i, line in enumerate(lines[:30]):
                if line.startswith("## "):
                    insert_at = i
                    break
            block = ["## Discovery notes", *[f"- {n}" for n in notes], ""]
            lines = lines[:insert_at] + block + lines[insert_at:]
            sys.stdout.write("\n".join(lines) + "\n")
        else:
            sys.stdout.write(raw if raw.endswith("\n") else raw + "\n")
        return 0

    sys.stdout.write(render_brief(brief))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Unit tests for resume-from-agy extract-session.py (isolated temp dirs only)."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from harness import isolated_env, load_skill_script, make_workspace_symlink_pair, run_cli


def create_summaries_db(
    root: Path,
    rows: list[dict],
    *,
    archived_ids: set[str] | None = None,
    wal_mode: bool = False,
) -> Path:
    db_path = root / "conversation_summaries.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    try:
        if wal_mode:
            conn.execute("PRAGMA journal_mode=WAL")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS conversation_summaries (
                conversation_id TEXT PRIMARY KEY,
                title TEXT NOT NULL DEFAULT '',
                preview TEXT NOT NULL DEFAULT '',
                step_count INTEGER NOT NULL DEFAULT 0,
                last_modified_time DATETIME NOT NULL DEFAULT '0001-01-01 00:00:00+00:00',
                workspace_uris TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT '',
                parent_conversation_id TEXT NOT NULL DEFAULT '',
                nesting_depth INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS conversations_fts (
                conversation_id TEXT,
                chunk_index INTEGER,
                archived INTEGER
            )
            """
        )
        for row in rows:
            uris = row.get("workspace_uris", [])
            if isinstance(uris, list):
                uris_json = json.dumps(
                    [
                        u if u.startswith("file://") else "file://" + quote(u, safe="/:")
                        for u in uris
                    ]
                )
            else:
                uris_json = uris
            conn.execute(
                """
                INSERT INTO conversation_summaries (
                    conversation_id, title, step_count, last_modified_time,
                    workspace_uris, status, parent_conversation_id, nesting_depth
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row["conversation_id"],
                    row.get("title", ""),
                    row.get("step_count", 1),
                    row.get("last_modified_time", "2026-12-22 12:00:00+00:00"),
                    uris_json,
                    row.get("status", "CASCADE_RUN_STATUS_IDLE"),
                    row.get("parent_conversation_id", ""),
                    row.get("nesting_depth", 0),
                ),
            )
        for cid in archived_ids or set():
            conn.execute(
                "INSERT INTO conversations_fts VALUES (?, -1, 1)",
                (cid,),
            )
        conn.commit()
    finally:
        conn.close()
    return db_path


def write_transcript(root: Path, sid: str, records: list[dict], mtime: float | None = None) -> Path:
    path = root / "brain" / sid / ".system_generated" / "logs" / "transcript.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in records))
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


def create_legacy_conv_db(
    root: Path,
    sid: str,
    cwd: str,
    blobs: list[bytes],
    mtime: float | None = None,
) -> Path:
    path = root / "conversations" / f"{sid}.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            "CREATE TABLE trajectory_metadata_blob (id TEXT PRIMARY KEY, data BLOB)"
        )
        conn.execute(
            "INSERT INTO trajectory_metadata_blob VALUES ('main', ?)",
            (f"\x0afile://{quote(cwd, safe='/:')}\x00".encode("utf-8"),),
        )
        conn.execute(
            "CREATE TABLE steps (idx INTEGER, step_payload BLOB, task_details BLOB, render_info BLOB)"
        )
        for idx, blob in enumerate(blobs):
            conn.execute("INSERT INTO steps VALUES (?, ?, NULL, NULL)", (idx, blob))
        conn.commit()
    finally:
        conn.close()
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


class ResumeFromAgyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_skill_script("resume-from-agy", "extract-session.py")

    def _clean_home(self, tmp: str) -> tuple[Path, Path]:
        home = Path(tmp) / "home"
        root = home / ".gemini" / "antigravity-cli"
        root.mkdir(parents=True)
        self.enterContext(
            isolated_env(
                HOME=str(home),
                ANTIGRAVITY_APP_DATA_DIR=None,
                ANTIGRAVITY_CONVERSATION_ID=None,
                ANTIGRAVITY_ROOT_CONVERSATION_ID=None,
            )
        )
        return home, root

    def test_cwd_discovery_picks_newest_top_level_and_skips_subagents_and_archived(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, root = self._clean_home(tmp)
            project = Path(tmp) / "my project"
            project.mkdir()

            create_summaries_db(
                root,
                [
                    {
                        "conversation_id": "11111111-older",
                        "title": "Older Work",
                        "workspace_uris": [str(project)],
                    },
                    {
                        "conversation_id": "22222222-winner",
                        "title": "Latest Main Work",
                        "workspace_uris": [str(project)],
                    },
                    {
                        "conversation_id": "33333333-subagent",
                        "title": "Child Worker",
                        "workspace_uris": [str(project)],
                        "parent_conversation_id": "22222222-winner",
                        "nesting_depth": 1,
                    },
                    {
                        "conversation_id": "44444444-archived",
                        "title": "Archived Newer",
                        "workspace_uris": [str(project)],
                    },
                ],
                archived_ids={"44444444-archived"},
            )
            write_transcript(
                root,
                "11111111-older",
                [{"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\nolder goal\n</USER_REQUEST>"}],
                mtime=1_700_000_100,
            )
            write_transcript(
                root,
                "22222222-winner",
                [{"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\nwinner goal\n</USER_REQUEST>"}],
                mtime=1_700_000_200,
            )
            write_transcript(
                root,
                "33333333-subagent",
                [{"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\nsubagent goal\n</USER_REQUEST>"}],
                mtime=1_700_000_300,
            )
            write_transcript(
                root,
                "44444444-archived",
                [{"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\narchived goal\n</USER_REQUEST>"}],
                mtime=1_700_000_400,
            )

            output = run_cli(self.mod.main, ["--cwd", str(project)])
            self.assertIn("session_id: 22222222-winner", output)
            self.assertIn("title: Latest Main Work", output)
            self.assertIn("winner goal", output)
            self.assertNotIn("subagent goal", output)
            self.assertNotIn("archived goal", output)

    def test_skips_active_conversation_on_cwd_discovery_but_honors_explicit_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, root = self._clean_home(tmp)
            project = Path(tmp) / "proj"
            project.mkdir()

            create_summaries_db(
                root,
                [
                    {
                        "conversation_id": "aaaa-prior",
                        "title": "Prior Interrupted",
                        "workspace_uris": [str(project)],
                    },
                    {
                        "conversation_id": "bbbb-active",
                        "title": "Current Live",
                        "workspace_uris": [str(project)],
                    },
                ],
            )
            write_transcript(
                root,
                "aaaa-prior",
                [{"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\nprior task\n</USER_REQUEST>"}],
                mtime=1_700_000_100,
            )
            write_transcript(
                root,
                "bbbb-active",
                [{"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\n/resume-from-agy\n</USER_REQUEST>"}],
                mtime=1_700_000_500,
            )

            with isolated_env(ANTIGRAVITY_CONVERSATION_ID="bbbb-active"):
                auto_out = run_cli(self.mod.main, ["--cwd", str(project)])
                self.assertIn("session_id: aaaa-prior", auto_out)
                self.assertIn("prior task", auto_out)

                explicit_out = run_cli(
                    self.mod.main, ["--cwd", str(project), "bbbb-active"]
                )
                self.assertIn("session_id: bbbb-active", explicit_out)

            # When only the active session exists, report a clear error.
            (root / "brain" / "aaaa-prior" / ".system_generated" / "logs" / "transcript.jsonl").unlink()
            with isolated_env(ANTIGRAVITY_CONVERSATION_ID="bbbb-active"):
                with self.assertRaises(SystemExit) as caught:
                    run_cli(self.mod.main, ["--cwd", str(project)])
                self.assertIn("active conversation", str(caught.exception))

    def test_symlinked_cwd_matches_physical_workspace_uri(self):
        with tempfile.TemporaryDirectory() as tmp:
            home, root = self._clean_home(tmp)
            physical, link = make_workspace_symlink_pair(home)
            create_summaries_db(
                root,
                [
                    {
                        "conversation_id": "sym-1",
                        "title": "Symlink Session",
                        "workspace_uris": [str(physical.resolve())],
                    }
                ],
            )
            write_transcript(
                root,
                "sym-1",
                [{"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\nsymlink goal\n</USER_REQUEST>"}],
            )
            output = run_cli(self.mod.main, ["--cwd", str(link)])
            self.assertIn("session_id: sym-1", output)
            self.assertIn("symlink goal", output)

    def test_wal_summaries_db_without_shm_opens_read_only_without_mutating_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, root = self._clean_home(tmp)
            project = Path(tmp) / "proj"
            project.mkdir()
            db_path = create_summaries_db(
                root,
                [
                    {
                        "conversation_id": "wal-1",
                        "title": "WAL Session",
                        "workspace_uris": [str(project)],
                    }
                ],
                wal_mode=True,
            )
            for suffix in ("-wal", "-shm"):
                sidecar = Path(str(db_path) + suffix)
                if sidecar.exists():
                    sidecar.unlink()
            write_transcript(
                root,
                "wal-1",
                [{"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\nwal goal\n</USER_REQUEST>"}],
            )
            before = sorted(p.relative_to(root) for p in root.rglob("*"))
            output = run_cli(self.mod.main, ["--cwd", str(project)])
            after = sorted(p.relative_to(root) for p in root.rglob("*"))
            self.assertIn("session_id: wal-1", output)
            self.assertEqual(before, after)

    def test_query_ranking_exact_prefix_substring_and_title(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, root = self._clean_home(tmp)
            create_summaries_db(
                root,
                [
                    {"conversation_id": "abc12345-0000", "title": "Alpha Fix"},
                    {"conversation_id": "zzz-abc12345", "title": "Beta Feature"},
                    {"conversation_id": "99999999-1111", "title": "Sweep Bugs Bookbeam"},
                ],
            )
            write_transcript(
                root,
                "abc12345-0000",
                [{"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\nprefix hit\n</USER_REQUEST>"}],
                mtime=1_700_000_100,
            )
            write_transcript(
                root,
                "zzz-abc12345",
                [{"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\nsubstring hit\n</USER_REQUEST>"}],
                mtime=1_700_000_500,
            )
            write_transcript(
                root,
                "99999999-1111",
                [{"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\ntitle hit\n</USER_REQUEST>"}],
                mtime=1_700_000_200,
            )

            # Prefix beats newer substring match
            out_prefix = run_cli(self.mod.main, ["--cwd", tmp, "abc12345"])
            self.assertIn("session_id: abc12345-0000", out_prefix)

            # Case-insensitive title substring match
            out_title = run_cli(self.mod.main, ["--cwd", tmp, "sweep bugs"])
            self.assertIn("session_id: 99999999-1111", out_title)
            self.assertIn("title hit", out_title)

    def test_fallback_metadata_json_and_last_conversations_and_desktop_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            home, cli_root = self._clean_home(tmp)
            project = Path(tmp) / "proj"
            project.mkdir()

            # 1. cache/last_conversations.json without conversation_summaries.db
            cache = cli_root / "cache"
            cache.mkdir()
            (cache / "last_conversations.json").write_text(
                json.dumps({str(project): "cache-only-1"})
            )
            write_transcript(
                cli_root,
                "cache-only-1",
                [{"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\ncache goal\n</USER_REQUEST>"}],
            )
            out = run_cli(self.mod.main, ["--cwd", str(project)])
            self.assertIn("session_id: cache-only-1", out)
            self.assertIn("cache goal", out)

            # 2. Desktop ~/.gemini/antigravity root fallback when cli root removed
            import shutil

            shutil.rmtree(cli_root)
            desktop_root = home / ".gemini" / "antigravity"
            (desktop_root / "cache").mkdir(parents=True)
            (desktop_root / "cache" / "conversation_metadata.json").write_text(
                json.dumps(
                    {
                        "conversations": {
                            "desk-1": {
                                "summary": {
                                    "ID": "desk-1",
                                    "Title": "Desktop Task",
                                    "WorkspaceURIs": [f"file://{project}"],
                                    "Status": "CASCADE_RUN_STATUS_IDLE",
                                }
                            }
                        }
                    }
                )
            )
            write_transcript(
                desktop_root,
                "desk-1",
                [{"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\ndesktop goal\n</USER_REQUEST>"}],
            )
            out_desk = run_cli(self.mod.main, ["--cwd", str(project)])
            self.assertIn("session_id: desk-1", out_desk)
            self.assertIn("title: Desktop Task", out_desk)
            self.assertIn("desktop goal", out_desk)

    def test_parses_skills_steps_tools_files_checkpoint_and_endings(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, root = self._clean_home(tmp)
            project = Path(tmp) / "proj"
            project.mkdir()
            sid = "rich-session-1234"
            create_summaries_db(
                root,
                [
                    {
                        "conversation_id": sid,
                        "title": "Rich Session",
                        "workspace_uris": [str(project)],
                        "status": "CASCADE_RUN_STATUS_IDLE",
                    }
                ],
            )
            records = [
                {
                    "step_index": 0,
                    "type": "USER_INPUT",
                    "status": "DONE",
                    "content": (
                        "<USER_REQUEST>\n"
                        "/writing-for-agents Build resume-from-agy\n"
                        "</USER_REQUEST>\n"
                        "<ADDITIONAL_METADATA>\n"
                        "/writing-for-agents is a [Slash Command]:\n"
                        "<SKILL>The user has explicitly invoked the (writing-for-agents) skill. Giant body...</SKILL>\n"
                        "</ADDITIONAL_METADATA>"
                    ),
                },
                {
                    "step_index": 1,
                    "type": "PLANNER_RESPONSE",
                    "status": "DONE",
                    "model": "gemini-4-neon-high",
                    "content": "Inspecting existing skills.",
                    "tool_calls": [
                        {
                            "name": "read_file",
                            "args": {"Path": json.dumps("/repo/skills/a.py")},
                        },
                        {
                            "name": "read_file",
                            "args": {
                                "Path": json.dumps(
                                    "/home/.gemini/antigravity-cli/brain/rich/.system_generated/steps/2/output.txt"
                                )
                            },
                        },
                        {
                            "name": "edit_file",
                            "args": {"Path": json.dumps("/repo/skills/a.py")},
                        },
                        {
                            "name": "run_command",
                            "args": {"CommandLine": json.dumps("pytest")},
                        },
                        {
                            "name": "update_steps",
                            "args": {
                                "steps": json.dumps(
                                    [
                                        {"status": "done", "title": "Inspect layout"},
                                        {"status": "in_progress", "title": "Write extractor"},
                                        {"status": "pending", "title": "Run tests"},
                                    ]
                                )
                            },
                        },
                    ],
                },
                {
                    "step_index": 2,
                    "type": "GENERIC",
                    "status": "ERROR",
                    "error": "transient historical error that recovered",
                    "content": "file does not exist",
                },
                {
                    "step_index": 3,
                    "type": "CHECKPOINT",
                    "status": "DONE",
                    "content": "# Resuming from a compaction\nSummary of earlier progress.",
                },
                {
                    "step_index": 4,
                    "type": "PLANNER_RESPONSE",
                    "status": "CANCELED",
                    "model": "gemini-4-neon-high",
                    "content": "Halfway through running verification when interrupted.",
                },
            ]
            tpath = write_transcript(root, sid, records)

            output = run_cli(self.mod.main, ["--jsonl", str(tpath)])
            self.assertIn(f"session_id: {sid}", output)
            self.assertIn("title: Rich Session", output)
            self.assertIn(f"cwd: {project}", output)
            self.assertIn("model: gemini-4-neon-high", output)
            self.assertIn("source_format: transcript.jsonl", output)
            self.assertIn("## Skills invoked\n- writing-for-agents", output)
            self.assertIn("- [done] Inspect layout", output)
            self.assertIn("- [in_progress] Write extractor", output)
            self.assertIn("- [pending] Run tests", output)
            self.assertIn("- /repo/skills/a.py (2)", output)
            self.assertNotIn(".system_generated/steps/2/output.txt", output)
            self.assertNotIn("Giant body...", output)
            self.assertIn("## Latest compaction checkpoint", output)
            self.assertIn("Summary of earlier progress.", output)
            self.assertIn("[CANCELED] Halfway through running verification when interrupted.", output)
            self.assertNotIn("transient historical error", output)

    def test_legacy_protobuf_db_fallback_and_explicit_db_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, root = self._clean_home(tmp)
            project = Path(tmp) / "legacy proj"
            project.mkdir()
            sid = "legacy-db-9999"
            create_summaries_db(
                root,
                [
                    {
                        "conversation_id": sid,
                        "title": "Legacy Protobuf Session",
                        "workspace_uris": [str(project)],
                    }
                ],
            )
            db_path = create_legacy_conv_db(
                root,
                sid,
                str(project),
                [
                    b"\x12@Investigate the flaky retry timeout in the payment client module.",
                    b"\x12?Found missing jitter in backoff.py and will add a unit test next.",
                ],
            )

            discovered = run_cli(self.mod.main, ["--cwd", str(project)])
            self.assertIn(f"session_id: {sid}", discovered)
            self.assertIn("source_format: protobuf-db-fallback", discovered)
            self.assertIn("Investigate the flaky retry timeout", discovered)
            self.assertIn("Found missing jitter in backoff.py", discovered)
            self.assertIn("## Notes", discovered)

            explicit = run_cli(self.mod.main, ["--db", str(db_path)])
            self.assertIn(f"cwd: {project}", explicit)
            self.assertIn("source_format: protobuf-db-fallback", explicit)

    def test_live_wal_writer_reads_committed_wal_without_mutating_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, root = self._clean_home(tmp)
            project = Path(tmp) / "proj"
            project.mkdir()
            db_path = create_summaries_db(
                root,
                [
                    {
                        "conversation_id": "wal-old",
                        "title": "Old Row",
                        "workspace_uris": [str(project)],
                    }
                ],
                wal_mode=True,
            )
            write_transcript(
                root,
                "wal-old",
                [{"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\nold goal\n</USER_REQUEST>"}],
                mtime=1_700_000_100,
            )
            write_transcript(
                root,
                "wal-live",
                [{"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\nlive wal goal\n</USER_REQUEST>"}],
                mtime=1_700_000_500,
            )

            # Hold a live WAL reader open so a committed write stays in -wal only.
            reader = sqlite3.connect(db_path)
            writer = sqlite3.connect(db_path)
            try:
                reader.execute("BEGIN")
                reader.execute("SELECT count(*) FROM conversation_summaries").fetchone()
                writer.execute(
                    """
                    INSERT INTO conversation_summaries (
                        conversation_id, title, step_count, last_modified_time,
                        workspace_uris, status, parent_conversation_id, nesting_depth
                    ) VALUES (?, ?, 1, '2026-12-22 12:00:00+00:00', ?, 'CASCADE_RUN_STATUS_IDLE', '', 0)
                    """,
                    (
                        "wal-live",
                        "Live WAL Session",
                        json.dumps(["file://" + quote(str(project), safe="/:")]),
                    ),
                )
                writer.commit()
                wal_path = Path(str(db_path) + "-wal")
                self.assertTrue(wal_path.is_file() and wal_path.stat().st_size > 0)

                db_before = db_path.read_bytes()
                wal_before = wal_path.read_bytes()
                files_before = sorted(p.relative_to(root) for p in root.rglob("*"))

                output = run_cli(self.mod.main, ["--cwd", str(project)])

                self.assertIn("session_id: wal-live", output)
                self.assertIn("title: Live WAL Session", output)
                self.assertIn("live wal goal", output)
                self.assertEqual(db_path.read_bytes(), db_before)
                self.assertEqual(wal_path.read_bytes(), wal_before)
                self.assertEqual(
                    sorted(p.relative_to(root) for p in root.rglob("*")), files_before
                )
            finally:
                writer.close()
                reader.close()

    def test_restores_truncated_fields_from_transcript_full_jsonl(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, root = self._clean_home(tmp)
            sid = "trunc-1234"
            tpath = write_transcript(
                root,
                sid,
                [
                    {
                        "step_index": 0,
                        "type": "USER_INPUT",
                        "status": "DONE",
                        "truncated_fields": ["content"],
                        "content": "<USER_REQUEST>\nLong prompt cut off before closing tag...",
                    },
                    {
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "status": "DONE",
                        "model": "gemini-4-neon-high",
                        "content": "Continuing from restored prompt.",
                    },
                ],
            )
            full_path = tpath.with_name("transcript_full.jsonl")
            full_path.write_text(
                json.dumps(
                    {
                        "step_index": 0,
                        "type": "USER_INPUT",
                        "status": "DONE",
                        "content": (
                            "<USER_REQUEST>\n"
                            "Full restored prompt with complete ending.\n"
                            "</USER_REQUEST>\n"
                            "<ADDITIONAL_METADATA>\n"
                            "/writing-for-agents is a [Slash Command]:\n"
                            "<SKILL>The user has explicitly invoked the (writing-for-agents) skill.</SKILL>\n"
                            "</ADDITIONAL_METADATA>"
                        ),
                    }
                )
                + "\n"
            )

            output = run_cli(self.mod.main, ["--jsonl", str(tpath)])
            self.assertIn("Full restored prompt with complete ending.", output)
            self.assertIn("## Skills invoked\n- writing-for-agents", output)

    def test_partial_summaries_db_still_merges_cache_metadata_subagent_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, root = self._clean_home(tmp)
            project = Path(tmp) / "proj"
            project.mkdir()
            create_summaries_db(
                root,
                [
                    {
                        "conversation_id": "parent-1",
                        "title": "Main Session",
                        "workspace_uris": [str(project)],
                    }
                ],
            )
            cache = root / "cache"
            cache.mkdir(parents=True, exist_ok=True)
            (cache / "conversation_metadata.json").write_text(
                json.dumps(
                    {
                        "conversations": {
                            "cache-child": {
                                "summary": {
                                    "ID": "cache-child",
                                    "Title": "Cache Only Subagent",
                                    "WorkspaceURIs": [f"file://{project}"],
                                    "ParentConversationID": "parent-1",
                                    "NestingDepth": 1,
                                }
                            }
                        }
                    }
                )
            )
            (cache / "last_conversations.json").write_text(
                json.dumps({str(project): "cache-child"})
            )
            write_transcript(
                root,
                "parent-1",
                [{"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\nmain task\n</USER_REQUEST>"}],
                mtime=1_700_000_100,
            )
            write_transcript(
                root,
                "cache-child",
                [{"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\nchild task\n</USER_REQUEST>"}],
                mtime=1_700_000_900,
            )

            output = run_cli(self.mod.main, ["--cwd", str(project)])
            self.assertIn("session_id: parent-1", output)
            self.assertIn("main task", output)
            self.assertNotIn("child task", output)

    def test_multi_workspace_preserves_requested_cwd_and_empty_jsonl_falls_back_to_db(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, root = self._clean_home(tmp)
            ws_a = Path(tmp) / "repo-a"
            ws_b = Path(tmp) / "repo-b"
            ws_a.mkdir()
            ws_b.mkdir()
            sid = "multi-ws-1"
            create_summaries_db(
                root,
                [
                    {
                        "conversation_id": sid,
                        "title": "Multi Workspace",
                        "workspace_uris": [str(ws_a), str(ws_b)],
                    }
                ],
            )
            tpath = write_transcript(
                root,
                sid,
                [{"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\nmulti ws goal\n</USER_REQUEST>"}],
            )
            out = run_cli(self.mod.main, ["--cwd", str(ws_b), "--jsonl", str(tpath)])
            self.assertIn(f"cwd: {ws_b}", out)

            # Empty transcript.jsonl should fall back to usable legacy DB.
            sid_empty = "empty-jsonl-with-db"
            create_summaries_db(
                root,
                [
                    {
                        "conversation_id": sid_empty,
                        "title": "Fallback DB",
                        "workspace_uris": [str(ws_a)],
                    }
                ],
            )
            empty_t = root / "brain" / sid_empty / ".system_generated" / "logs" / "transcript.jsonl"
            empty_t.parent.mkdir(parents=True, exist_ok=True)
            empty_t.write_text("")
            create_legacy_conv_db(
                root,
                sid_empty,
                str(ws_a),
                [b"\x12@Recovered protobuf prompt when transcript jsonl is empty."],
                mtime=1_700_000_999,
            )
            out_fb = run_cli(self.mod.main, ["--cwd", str(ws_a), sid_empty])
            self.assertIn("source_format: protobuf-db-fallback", out_fb)
            self.assertIn("Recovered protobuf prompt", out_fb)

            # Zero-step DB with no content must fail instead of emitting an empty brief.
            sid_zero = "zero-steps-db"
            zero_db = create_legacy_conv_db(root, sid_zero, str(ws_a), [])
            with self.assertRaises(SystemExit) as caught:
                run_cli(self.mod.main, ["--db", str(zero_db)])
            self.assertIn("No recognizable Antigravity session content", str(caught.exception))

    def test_historical_planner_error_cleared_and_terminal_generic_canceled_captured(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, root = self._clean_home(tmp)
            # Case 1: historical planner error superseded by later successful response
            t1 = write_transcript(
                root,
                "recovered-1",
                [
                    {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "content": "<USER_REQUEST>\nfix bug\n</USER_REQUEST>"},
                    {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "ERROR", "error": "transient 503"},
                    {"step_index": 2, "type": "PLANNER_RESPONSE", "status": "DONE", "content": "All tests now pass."},
                ],
            )
            out1 = run_cli(self.mod.main, ["--jsonl", str(t1)])
            ending1 = out1.split("## Ending\n", 1)[1].split("## Resume instruction", 1)[0]
            self.assertIn("All tests now pass.", ending1)
            self.assertNotIn("transient 503", ending1)

            # Case 2: terminal GENERIC CANCELED captured even after an earlier planner ERROR
            t2 = write_transcript(
                root,
                "canceled-generic",
                [
                    {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "content": "<USER_REQUEST>\nrun suite\n</USER_REQUEST>"},
                    {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "ERROR", "error": "stale timeout"},
                    {"step_index": 2, "type": "GENERIC", "status": "CANCELED", "content": "Command canceled by user"},
                ],
            )
            out2 = run_cli(self.mod.main, ["--jsonl", str(t2)])
            ending2 = out2.split("## Ending\n", 1)[1].split("## Resume instruction", 1)[0]
            self.assertIn("[CANCELED]", ending2)
            self.assertIn("Command canceled by user", ending2)

            # Case 3: terminal GENERIC ERROR with content only (no error field) overrides earlier planner ERROR
            t3 = write_transcript(
                root,
                "error-generic-content-only",
                [
                    {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "content": "<USER_REQUEST>\nrun build\n</USER_REQUEST>"},
                    {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "ERROR", "error": "stale planner timeout", "tool_calls": 1},
                    {"step_index": 2, "type": "GENERIC", "status": "ERROR", "content": "Compilation failed with exit code 2"},
                ],
            )
            out3 = run_cli(self.mod.main, ["--jsonl", str(t3)])
            ending3 = out3.split("## Ending\n", 1)[1].split("## Resume instruction", 1)[0]
            self.assertIn("Compilation failed with exit code 2", ending3)
            self.assertNotIn("stale planner timeout", ending3)

    def test_archived_only_workspace_excluded_from_auto_discovery_and_cross_root_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            home, cli_root = self._clean_home(tmp)
            project = Path(tmp) / "proj"
            project.mkdir()

            # Archived-only workspace must not auto-resume archived session
            create_summaries_db(
                cli_root,
                [{"conversation_id": "arch-only", "title": "Archived", "workspace_uris": [str(project)]}],
                archived_ids={"arch-only"},
            )
            write_transcript(
                cli_root,
                "arch-only",
                [{"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\nold archived\n</USER_REQUEST>"}],
            )
            with self.assertRaises(SystemExit):
                run_cli(self.mod.main, ["--cwd", str(project)])
            # Explicit id still resolves archived session
            explicit = run_cli(self.mod.main, ["--cwd", str(project), "arch-only"])
            self.assertIn("session_id: arch-only", explicit)

            # Archived cache-only session marked in FTS must also be excluded
            create_summaries_db(cli_root, [], archived_ids={"arch-cache-only"})
            cache = cli_root / "cache"
            cache.mkdir(parents=True, exist_ok=True)
            (cache / "last_conversations.json").write_text(
                json.dumps({str(project): "arch-cache-only"})
            )
            write_transcript(
                cli_root,
                "arch-cache-only",
                [{"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\ncache archived\n</USER_REQUEST>"}],
            )
            with self.assertRaises(SystemExit):
                run_cli(self.mod.main, ["--cwd", str(project)])

            # Empty PLANNER_RESPONSE + 0-step CLI DB must not mask a usable desktop copy
            sid_cross = "cross-root-1"
            write_transcript(
                cli_root,
                sid_cross,
                [
                    {"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>   </USER_REQUEST>"},
                    {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE"},
                ],
            )
            create_legacy_conv_db(cli_root, sid_cross, str(project), [])
            desktop_root = home / ".gemini" / "antigravity"
            create_summaries_db(
                desktop_root,
                [{"conversation_id": sid_cross, "title": "Desktop Copy", "workspace_uris": [str(project)]}],
            )
            create_legacy_conv_db(
                desktop_root,
                sid_cross,
                str(project),
                [b"\x12@Recovered desktop database content across roots cleanly."],
                mtime=1_700_000_050,
            )
            cross_out = run_cli(self.mod.main, ["--cwd", str(project), sid_cross])
            self.assertIn("Recovered desktop database content", cross_out)

            # Newer unusable session for same cwd must not beat older usable session
            create_summaries_db(
                cli_root,
                [
                    {"conversation_id": "older-good", "title": "Older Good", "workspace_uris": [str(project)]},
                    {"conversation_id": "newer-empty", "title": "Newer Empty", "workspace_uris": [str(project)]},
                ],
            )
            write_transcript(
                cli_root,
                "older-good",
                [
                    {
                        "step_index": 0,
                        "type": "USER_INPUT",
                        "truncated_fields": [{}],
                        "content": "<USER_REQUEST>\nolder valid work\n</USER_REQUEST>",
                    }
                ],
                mtime=1_700_000_100,
            )
            write_transcript(
                cli_root,
                "newer-empty",
                [{"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>  </USER_REQUEST>"}],
                mtime=1_700_000_999,
            )
            auto_good = run_cli(self.mod.main, ["--cwd", str(project)])
            self.assertIn("session_id: older-good", auto_good)
            self.assertIn("older valid work", auto_good)

            # Truncated compact empty prompt recoverable from transcript_full.jsonl wins discovery;
            # truncated compact with empty full override & empty tool_calls: [{}] are rejected
            create_summaries_db(
                cli_root,
                [
                    {"conversation_id": "trunc-empty-override", "title": "Empty Override", "workspace_uris": [str(project)]},
                    {"conversation_id": "empty-tool-call", "title": "Empty Tool", "workspace_uris": [str(project)]},
                    {"conversation_id": "trunc-recoverable", "title": "Recoverable", "workspace_uris": [str(project)]},
                ],
            )
            t_eo = write_transcript(
                cli_root,
                "trunc-empty-override",
                [{"step_index": 0, "type": "USER_INPUT", "truncated_fields": ["content"], "content": "<USER_REQUEST>  </USER_REQ"}],
                mtime=1_700_002_000,
            )
            t_eo.with_name("transcript_full.jsonl").write_text(
                json.dumps({"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>   </USER_REQUEST>"}) + "\n"
            )
            write_transcript(
                cli_root,
                "empty-tool-call",
                [{"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE", "tool_calls": [{}]}],
                mtime=1_700_002_100,
            )
            t_rec = write_transcript(
                cli_root,
                "trunc-recoverable",
                [{"step_index": 0, "type": "USER_INPUT", "truncated_fields": ["content"], "content": ""}],
                mtime=1_700_001_500,
            )
            t_rec.with_name("transcript_full.jsonl").write_text(
                json.dumps({"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\nrecovered from full\n</USER_REQUEST>"}) + "\n"
            )
            auto_rec = run_cli(self.mod.main, ["--cwd", str(project)])
            self.assertIn("session_id: trunc-recoverable", auto_rec)
            self.assertIn("recovered from full", auto_rec)

            # TEXT value inside legacy steps BLOB column must not raise TypeError
            text_db = cli_root / "conversations" / "text-cell.db"
            tconn = sqlite3.connect(text_db)
            tconn.execute("CREATE TABLE steps (idx INTEGER, step_payload TEXT, task_details BLOB, render_info BLOB)")
            tconn.execute("INSERT INTO steps VALUES (0, 'A sufficiently long plain text cell stored inside SQLite steps.', NULL, NULL)")
            tconn.commit()
            tconn.close()
            self.assertTrue(self.mod._db_has_content(text_db))
            text_out = run_cli(self.mod.main, ["--db", str(text_db)])
            self.assertIn("plain text cell stored inside SQLite steps", text_out)

            # Partial-ID / title query prefers usable match over newer unusable match
            create_summaries_db(
                cli_root,
                [
                    {"conversation_id": "dup-prefix-old", "title": "Shared Title", "workspace_uris": [str(project)]},
                    {"conversation_id": "dup-prefix-new", "title": "Shared Title", "workspace_uris": [str(project)]},
                ],
            )
            write_transcript(
                cli_root,
                "dup-prefix-old",
                [{"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\nvalid shared match\n</USER_REQUEST>"}],
                mtime=1_700_003_000,
            )
            write_transcript(
                cli_root,
                "dup-prefix-new",
                [{"step_index": 0, "type": "PLANNER_RESPONSE", "tool_calls": [{}]}],
                mtime=1_700_003_500,
            )
            self.assertIn("session_id: dup-prefix-old", run_cli(self.mod.main, ["--cwd", str(project), "dup-prefix"]))
            self.assertIn("session_id: dup-prefix-old", run_cli(self.mod.main, ["--cwd", str(project), "Shared Title"]))

            # Exact ID for an unusable session must fail honestly, never resume a different title-matched session
            create_summaries_db(
                cli_root,
                [
                    {"conversation_id": "exact-empty-id", "title": "Empty", "workspace_uris": [str(project)]},
                    {"conversation_id": "other-session", "title": "Mentions exact-empty-id", "workspace_uris": [str(project)]},
                ],
            )
            write_transcript(
                cli_root,
                "exact-empty-id",
                [{"step_index": 0, "type": "PLANNER_RESPONSE", "tool_calls": [{}]}],
            )
            write_transcript(
                cli_root,
                "other-session",
                [{"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\nwrong session\n</USER_REQUEST>"}],
                mtime=1_700_003_600,
            )
            with self.assertRaises(SystemExit) as caught:
                run_cli(self.mod.main, ["--cwd", str(project), "exact-empty-id"])
            self.assertIn("No recognizable Antigravity session content", str(caught.exception))

            # Newer desktop copy with metadata only in CLI root inherits CLI metadata cleanly
            create_summaries_db(
                cli_root,
                [{"conversation_id": "sync-id", "title": "Synced Title", "workspace_uris": [str(project)]}],
            )
            write_transcript(
                cli_root,
                "sync-id",
                [{"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\nstale cli copy\n</USER_REQUEST>"}],
                mtime=1_700_004_000,
            )
            write_transcript(
                desktop_root,
                "sync-id",
                [{"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\nfresh desktop copy\n</USER_REQUEST>"}],
                mtime=1_700_004_500,
            )
            sync_out = run_cli(self.mod.main, ["--cwd", str(project)])
            self.assertIn("session_id: sync-id", sync_out)
            self.assertIn("title: Synced Title", sync_out)
            self.assertIn("fresh desktop copy", sync_out)

            # Indexed exact ID with no transcript/DB on disk must fail honestly, not resume a title match
            create_summaries_db(
                cli_root,
                [{"conversation_id": "cleaned-only-id", "title": "Cleaned", "workspace_uris": [str(project)]}],
            )
            create_summaries_db(
                cli_root,
                [{"conversation_id": "title-decoy", "title": "Refers to cleaned-only-id", "workspace_uris": [str(project)]}],
            )
            write_transcript(
                cli_root,
                "title-decoy",
                [{"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\ndecoy\n</USER_REQUEST>"}],
                mtime=1_700_003_550,
            )
            with self.assertRaises(SystemExit) as caught:
                run_cli(self.mod.main, ["--cwd", str(project), "cleaned-only-id"])
            self.assertIn("no transcript or database", str(caught.exception))

            # Archive-only FTS row in CLI root archives desktop-only session across roots
            create_summaries_db(cli_root, [], archived_ids={"desk-archived-by-cli-fts"})
            create_summaries_db(
                desktop_root,
                [{"conversation_id": "desk-archived-by-cli-fts", "title": "Desk Arch", "workspace_uris": [str(project)]}],
            )
            write_transcript(
                desktop_root,
                "desk-archived-by-cli-fts",
                [{"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\ndesk archived\n</USER_REQUEST>"}],
                mtime=1_700_005_000,
            )
            sync_out2 = run_cli(self.mod.main, ["--cwd", str(project)])
            self.assertIn("session_id: sync-id", sync_out2)
            self.assertNotIn("desk-archived-by-cli-fts", sync_out2)

            # Mixed-case metadata / archive / active ID normalization
            create_summaries_db(
                cli_root,
                [{"conversation_id": "MIXED-CASE-1234", "title": "Mixed Case", "workspace_uris": [str(project)]}],
                archived_ids={"MIXED-CASE-1234"},
            )
            t_mc = write_transcript(
                cli_root,
                "mixed-case-1234",
                [{"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\nmixed case body\n</USER_REQUEST>"}],
                mtime=1_700_005_500,
            )
            # Archived via uppercase ID -> still skipped on auto-discovery
            self.assertIn("session_id: sync-id", run_cli(self.mod.main, ["--cwd", str(project)]))
            # --jsonl still recovers title from uppercase DB key
            self.assertIn("title: Mixed Case", run_cli(self.mod.main, ["--jsonl", str(t_mc)]))
            # Active ID compared case-insensitively
            with isolated_env(ANTIGRAVITY_CONVERSATION_ID="SYNC-ID"):
                self.assertNotIn("session_id: sync-id", run_cli(self.mod.main, ["--cwd", str(project)]))

            # Duplicate step_index with different event types in non-line-aligned transcript_full.jsonl
            t_mixed = write_transcript(
                cli_root,
                "mixed-step",
                [{"step_index": 0, "type": "USER_INPUT", "truncated_fields": ["content"], "content": ""}],
            )
            t_mixed.with_name("transcript_full.jsonl").write_text(
                json.dumps({"step_index": 0, "type": "GENERIC", "content": "wrong type"})
                + "\n"
                + json.dumps({"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\nmatched by type\n</USER_REQUEST>"})
                + "\n"
            )
            self.assertIn("matched by type", run_cli(self.mod.main, ["--jsonl", str(t_mixed)]))

            # Duplicate step_index in line-aligned transcript_full.jsonl restores exact line
            t_dup = write_transcript(
                cli_root,
                "dup-step",
                [
                    {"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\nkeep untruncated\n</USER_REQUEST>"},
                    {"step_index": 0, "type": "USER_INPUT", "truncated_fields": ["content"], "content": "<USER_REQUEST>cut"},
                ],
            )
            t_dup.with_name("transcript_full.jsonl").write_text(
                json.dumps({"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\nkeep untruncated\n</USER_REQUEST>"})
                + "\n"
                + json.dumps({"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\nrestored line two\n</USER_REQUEST>"})
                + "\n"
            )
            dup_out = run_cli(self.mod.main, ["--jsonl", str(t_dup)])
            self.assertIn("keep untruncated", dup_out)
            self.assertIn("restored line two", dup_out)

            # Protobuf length-delimited URIs with printable tag/length bytes (e.g. '"' and ')')
            u1 = b"file:///else"
            u2 = b"file:///x"
            proto_blob = bytes([0x22, len(u1)]) + u1 + bytes([0x22, len(u2)]) + u2
            self.assertEqual(
                self.mod._extract_protobuf_file_uris(proto_blob),
                ["/else", "/x"],
            )

            # Tool-only transcript still renders Recent turns with tool marker
            tool_only = write_transcript(
                cli_root,
                "tool-only-1",
                [
                    {
                        "step_index": 0,
                        "type": "PLANNER_RESPONSE",
                        "status": "DONE",
                        "tool_calls": [
                            {"name": "read_file", "args": {"Path": json.dumps("/repo/main.py")}}
                        ],
                    }
                ],
            )
            tool_out = run_cli(self.mod.main, ["--jsonl", str(tool_only)])
            self.assertIn("## Recent turns", tool_out)
            self.assertIn("[read_file]", tool_out)

    def test_refuses_snapshot_without_fcntl_and_rejects_blank_query(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, root = self._clean_home(tmp)
            db_path = create_summaries_db(root, [])
            with patch.object(self.mod, "fcntl", None):
                with self.assertRaises(self.mod.UnsafeSnapshotError):
                    self.mod.open_sqlite_ro(db_path)

            write_transcript(
                root,
                "any-session",
                [{"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\nhi\n</USER_REQUEST>"}],
            )
            with self.assertRaises(SystemExit) as caught:
                run_cli(self.mod.main, ["--cwd", tmp, "   "])
            self.assertIn("blank", str(caught.exception).lower())

    def test_errors_on_conflicting_flags_and_missing_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, root = self._clean_home(tmp)
            with self.assertRaises(SystemExit):
                run_cli(self.mod.main, ["--jsonl", "a", "--db", "b"])
            with self.assertRaises(SystemExit):
                run_cli(self.mod.main, ["--jsonl", str(Path(tmp) / "nope.jsonl")])
            with self.assertRaises(SystemExit):
                run_cli(self.mod.main, ["--cwd", str(Path(tmp) / "empty"), "--app-data-dir", str(root)])


if __name__ == "__main__":
    unittest.main()

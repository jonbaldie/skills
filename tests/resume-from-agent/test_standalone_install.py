"""Regression coverage through a real selectively installed router CLI."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]


class StandaloneInstallTests(unittest.TestCase):
    def test_pi_explicit_path_preserves_header_with_and_without_sibling(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            caller = Path(tmp) / "caller"
            requested = Path(tmp) / "requested"
            recorded = Path(tmp) / "recorded"
            for directory in (home, caller, requested, recorded):
                directory.mkdir()
            env = dict(os.environ, HOME=str(home), PYTHONDONTWRITEBYTECODE="1")

            def run(*args, expected=0):
                result = subprocess.run(
                    [str(arg) for arg in args], cwd=caller, env=env,
                    capture_output=True, text=True, timeout=30,
                )
                self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
                return result.stdout

            def install(skill):
                run(ROOT / "install.sh", "--agent", "pi", "--without-prereqs",
                    "--skill", skill)

            install("resume-from-agent")
            skills = caller / ".agents" / "skills"
            self.assertFalse((skills / "resume-from-pi").exists())
            self.assertFalse((home / ".agents" / "skills").exists())
            router = skills / "resume-from-agent" / "scripts" / "extract-session.py"
            sid = "22222222-2222-4222-8222-222222222222"
            transcript = Path(tmp) / f"2026-10-24T00-00-00_{sid}.jsonl"
            goal = "Fix invoice rounding at the boundary."
            reply = "I will add the boundary regression next."
            rows = [
                {"type": "session", "version": 3, "id": sid, "cwd": str(recorded)},
                {"type": "message", "message": {"role": "user", "content": goal}},
                {"type": "message", "message": {"role": "assistant",
                    "content": [{"type": "text", "text": reply}]}},
            ]
            transcript.write_text("".join(json.dumps(row) + "\n" for row in rows))

            for sibling in (False, True):
                if sibling:
                    install("resume-from-pi")
                for agent_args in ([], ["--agent", "pi"]):
                    with self.subTest(sibling=sibling, agent_args=agent_args):
                        text = run(sys.executable, router, "--cwd", requested,
                                   *agent_args, "--path", transcript)
                        self.assertIn(f"session_id: {sid}\n", text)
                        self.assertIn(f"cwd: {recorded}\n", text)
                        self.assertIn("agent: pi\n", text)
                        self.assertIn(goal, text)
                        self.assertIn(reply, text)
                        run(sys.executable, router, *agent_args, "--path",
                            Path(tmp) / "missing.jsonl", expected=1)

    def test_codex_discovery_preserves_rollout_without_sibling(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            project = Path(tmp) / "project"
            home.mkdir()
            project.mkdir()
            env = dict(os.environ, HOME=str(home), PYTHONDONTWRITEBYTECODE="1")
            for key in ("CODEX_HOME", "CLAUDE_CONFIG_DIR"):
                env.pop(key, None)

            def run(*args):
                result = subprocess.run(
                    [str(arg) for arg in args], cwd=project, env=env,
                    capture_output=True, text=True, timeout=30,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                return result.stdout

            def install(skill):
                run(ROOT / "install.sh", "--agent", "pi", "--without-prereqs",
                    "--skill", skill)

            install("resume-from-agent")
            skills = project / ".agents" / "skills"
            self.assertFalse((skills / "resume-from-codex").exists())
            router = skills / "resume-from-agent" / "scripts" / "extract-session.py"
            sid = "11111111-1111-4111-8111-111111111111"
            rollout = home / ".codex" / "sessions" / "2026" / "10" / "24" / (
                f"rollout-2026-10-24T00-00-00-{sid}.jsonl"
            )
            rollout.parent.mkdir(parents=True)
            goal = "Implement invoice rounding and add boundary tests."
            reply = "I will add rounding tests next."
            rows = [
                {"type": "session_meta", "payload": {"id": sid, "cwd": str(project)}},
                {"type": "event_msg", "payload": {"type": "user_message", "message": goal}},
                {"type": "response_item", "payload": {"type": "message", "role": "user",
                    "content": [{"type": "input_text", "text": goal}]}},
                {"type": "response_item", "payload": {"type": "custom_tool_call", "name": "exec",
                    "input": '{"command": "ls"}'}},
                {"type": "event_msg", "payload": {"type": "agent_message", "message": reply}},
                {"type": "response_item", "payload": {"type": "message", "role": "assistant",
                    "content": [{"type": "output_text", "text": reply}]}},
                {"type": "event_msg", "payload": {"type": "turn_aborted", "reason": "interrupted"}},
            ]
            rollout.write_text("".join(json.dumps(row) + "\n" for row in rows))

            def assert_brief(text):
                self.assertIn(goal, text)
                self.assertIn(reply, text)
                self.assertIn("turn_aborted: interrupted", text)
                self.assertIn("## Tools used", text)
                self.assertIn("exec (1)", text)
                self.assertIn(f"session_id: {sid}\n", text)
                self.assertIn(f"cwd: {project}\n", text)
                self.assertIn(str(rollout), text)
                recent = text.split("## Recent turns\n", 1)[1].split("## Ending\n", 1)[0]
                self.assertEqual(recent.count("### User\n"), 1)
                self.assertEqual(recent.count("### Assistant\n"), 1)

            # Controls and discovery use the exact same installed CLI and rollout.
            assert_brief(run(sys.executable, router, "--agent", "codex", "--path", rollout))
            discovered = run(sys.executable, router, "--cwd", project, "codex")
            install("resume-from-codex")
            assert_brief(run(sys.executable, router, "--cwd", project, "codex"))
            assert_brief(discovered)

    def test_agy_discovery_and_explicit_path_with_and_without_sibling(self):
        import sqlite3
        from urllib.parse import quote

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            project = Path(tmp) / "project"
            home.mkdir()
            project.mkdir()
            env = dict(os.environ, HOME=str(home), PYTHONDONTWRITEBYTECODE="1")
            for key in (
                "CODEX_HOME",
                "CLAUDE_CONFIG_DIR",
                "ANTIGRAVITY_APP_DATA_DIR",
                "ANTIGRAVITY_CONVERSATION_ID",
                "ANTIGRAVITY_ROOT_CONVERSATION_ID",
            ):
                env.pop(key, None)

            def run(*args):
                result = subprocess.run(
                    [str(arg) for arg in args], cwd=project, env=env,
                    capture_output=True, text=True, timeout=30,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                return result.stdout

            def install(skill):
                run(ROOT / "install.sh", "--agent", "pi", "--without-prereqs",
                    "--skill", skill)

            install("resume-from-agent")
            skills = project / ".agents" / "skills"
            self.assertFalse((skills / "resume-from-agy").exists())
            router = skills / "resume-from-agent" / "scripts" / "extract-session.py"

            agy_root = home / ".gemini" / "antigravity-cli"
            sid = "33333333-3333-4333-8333-333333333333"
            transcript = (
                agy_root / "brain" / sid / ".system_generated" / "logs" / "transcript.jsonl"
            )
            transcript.parent.mkdir(parents=True)
            goal = "Fix invoice rounding in Antigravity."
            reply = "Updated billing.py and will run pytest next."
            rows = [
                {
                    "step_index": 0,
                    "type": "USER_INPUT",
                    "status": "DONE",
                    "content": f"<USER_REQUEST>\n{goal}\n</USER_REQUEST>",
                },
                {
                    "step_index": 1,
                    "type": "PLANNER_RESPONSE",
                    "status": "DONE",
                    "model": "gemini-4-neon-high",
                    "content": reply,
                    "tool_calls": [
                        {
                            "name": "edit_file",
                            "args": {"Path": json.dumps(str(project / "billing.py"))},
                        }
                    ],
                },
            ]
            transcript.write_text("".join(json.dumps(r) + "\n" for r in rows))

            other_ws = Path(tmp) / "other-project"
            other_ws.mkdir()
            db_path = agy_root / "conversation_summaries.db"
            conn = sqlite3.connect(db_path)
            conn.execute(
                """
                CREATE TABLE conversation_summaries (
                    conversation_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL DEFAULT '',
                    workspace_uris TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT '',
                    parent_conversation_id TEXT NOT NULL DEFAULT '',
                    nesting_depth INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            conn.execute(
                "INSERT INTO conversation_summaries VALUES (?, ?, ?, ?, '', 0)",
                (
                    sid,
                    "Invoice Rounding",
                    json.dumps(
                        [
                            "file://" + quote(str(other_ws), safe="/:"),
                            "file://" + quote(str(project), safe="/:"),
                        ]
                    ),
                    "CASCADE_RUN_STATUS_IDLE",
                ),
            )
            conn.commit()
            conn.close()

            def assert_brief(text, expected_cwd=project):
                self.assertIn("agent: agy\n", text)
                self.assertIn(f"session_id: {sid}\n", text)
                self.assertIn("title: Invoice Rounding\n", text)
                self.assertIn(f"cwd: {expected_cwd}\n", text)
                self.assertIn(goal, text)
                self.assertIn(reply, text)
                self.assertIn("billing.py (1)", text)

            # Without sibling installed: discovery (2nd workspace), --path, and --cwd + --path
            assert_brief(run(sys.executable, router, "--cwd", project, "agy"), project)
            assert_brief(run(sys.executable, router, "--path", transcript), other_ws)
            assert_brief(
                run(sys.executable, router, "--cwd", project, "--path", transcript),
                project,
            )

            # Checkpoint-only transcript, GENERIC-only fallback to DB, malformed type, and blank query
            chk_sid = "44444444-4444-4444-8444-444444444444"
            chk_path = (
                agy_root / "brain" / chk_sid / ".system_generated" / "logs" / "transcript.jsonl"
            )
            chk_path.parent.mkdir(parents=True)
            chk_path.write_text(
                json.dumps({"type": []})
                + "\n"
                + json.dumps(
                    {
                        "step_index": 0,
                        "type": "CHECKPOINT",
                        "status": "DONE",
                        "content": "Compaction summary: finish retry tests.",
                    }
                )
                + "\n"
            )
            gen_sid = "55555555-5555-4555-8555-555555555555"
            gen_path = (
                agy_root / "brain" / gen_sid / ".system_generated" / "logs" / "transcript.jsonl"
            )
            gen_path.parent.mkdir(parents=True)
            gen_path.write_text(
                json.dumps({"type": []})
                + "\n"
                + json.dumps({"step_index": 0, "type": "GENERIC", "status": "DONE"})
                + "\n"
            )
            gen_db = agy_root / "conversations" / f"{gen_sid}.db"
            gen_db.parent.mkdir(parents=True, exist_ok=True)
            gconn = sqlite3.connect(gen_db)
            gconn.execute(
                "CREATE TABLE trajectory_metadata_blob (id TEXT PRIMARY KEY, data BLOB)"
            )
            gconn.execute(
                "INSERT INTO trajectory_metadata_blob VALUES ('main', ?)",
                (
                    (
                        f"\x0afile://{quote(str(other_ws), safe='/:')}\x00"
                        f"\x0afile://{quote(str(project), safe='/:')}\x00"
                    ).encode("utf-8"),
                ),
            )
            gconn.execute(
                "CREATE TABLE steps (idx INTEGER, step_payload BLOB, task_details BLOB, render_info BLOB)"
            )
            gconn.execute(
                "INSERT INTO steps VALUES (0, ?, NULL, NULL)",
                (b"Continue the billing project by adding tests for the retry budget.",),
            )
            gconn.commit()
            gconn.close()

            chk_no_sib = run(sys.executable, router, "--path", chk_path)
            self.assertIn("## Latest compaction checkpoint", chk_no_sib)
            self.assertIn("Compaction summary: finish retry tests.", chk_no_sib)
            gen_no_sib = run(sys.executable, router, "--cwd", project, "agy", gen_sid)
            self.assertIn("Continue the billing project by adding tests", gen_no_sib)
            db_pref = run(sys.executable, router, "--cwd", project, "--path", gen_db)
            self.assertIn(f"cwd: {project}\n", db_pref)

            blank = subprocess.run(
                [sys.executable, str(router), "--cwd", str(project), "   "],
                cwd=project, env=env, capture_output=True, text=True, timeout=30,
            )
            self.assertNotEqual(blank.returncode, 0)

            # With sibling resume-from-agy installed: identical results
            install("resume-from-agy")
            assert_brief(run(sys.executable, router, "--cwd", project, "agy"), project)
            assert_brief(run(sys.executable, router, "--path", transcript), other_ws)
            assert_brief(
                run(sys.executable, router, "--cwd", project, "--path", transcript),
                project,
            )
            chk_with_sib = run(sys.executable, router, "--path", chk_path)
            self.assertIn("Compaction summary: finish retry tests.", chk_with_sib)
            gen_with_sib = run(sys.executable, router, "--cwd", project, "agy", gen_sid)
            self.assertIn("Continue the billing project by adding tests", gen_with_sib)
            tool_sid = "66666666-6666-4666-8666-666666666666"
            tool_path = (
                agy_root / "brain" / tool_sid / ".system_generated" / "logs" / "transcript.jsonl"
            )
            tool_path.parent.mkdir(parents=True)
            tool_path.write_text(
                json.dumps(
                    {
                        "step_index": 0,
                        "type": "PLANNER_RESPONSE",
                        "status": "DONE",
                        "tool_calls": [
                            {"name": "read_file", "args": {"Path": json.dumps(str(project / "app.py"))}}
                        ],
                    }
                )
                + "\n"
            )
            tool_with_sib = run(sys.executable, router, "--path", tool_path)
            self.assertIn("agent: agy\n", tool_with_sib)
            self.assertIn("[read_file]", tool_with_sib)


if __name__ == "__main__":
    unittest.main()

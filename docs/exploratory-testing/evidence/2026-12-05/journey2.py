#!/usr/bin/env python3
"""Journey 2: install resume-from-agent alone and resume this project's latest session."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ET = Path(sys.argv[1])
REPO = Path("/Users/jonathanbaldie/Code-2/github.com/jonbaldie/skills")
LOG = ET / "logs" / "journey2.log"
HOME = ET / "fixtures" / "j2-home"
PROJ = ET / "fixtures" / "j2-project"
OTHER = ET / "fixtures" / "j2-other"
COLLIDE_BASE = ET / "fixtures" / "j2-collide"


def log(text: str) -> None:
    with LOG.open("a") as fh:
        fh.write(text)
        if not text.endswith("\n"):
            fh.write("\n")


def run(name: str, args: list[str], cwd: Path, env: dict) -> int:
    out = ET / "logs" / f"{name}.out"
    log(f"===== {name} =====")
    log("cwd=" + str(cwd))
    log("cmd=" + " ".join(args))
    proc = subprocess.run(args, cwd=cwd, env=env, text=True, capture_output=True)
    out.write_text(proc.stdout + ("\n--- stderr ---\n" + proc.stderr if proc.stderr else ""))
    log(f"exit={proc.returncode}")
    log("----- output -----")
    log(proc.stdout)
    if proc.stderr:
        log("----- stderr -----")
        log(proc.stderr)
    (ET / "logs" / f"{name}.rc").write_text(str(proc.returncode))
    return proc.returncode


def write_jsonl(path: Path, records: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for record in records:
        if isinstance(record, str):
            lines.append(record)
        else:
            lines.append(json.dumps(record))
    path.write_text("\n".join(lines) + "\n")


def main() -> int:
    if LOG.exists():
        LOG.unlink()
    shutil.rmtree(HOME, ignore_errors=True)
    shutil.rmtree(PROJ, ignore_errors=True)
    shutil.rmtree(OTHER, ignore_errors=True)
    shutil.rmtree(COLLIDE_BASE, ignore_errors=True)
    HOME.mkdir(parents=True)
    PROJ.mkdir()
    (PROJ / "src").mkdir()
    (PROJ / "src" / "invoice.py").write_text("def round_invoice(cents): return cents\n")
    OTHER.mkdir()
    env = os.environ.copy()
    env["HOME"] = str(HOME)
    env.pop("CODEX_HOME", None)
    env.pop("CLAUDE_CONFIG_DIR", None)
    env.pop("XDG_CONFIG_HOME", None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    log(f"journey2 start home={HOME} project={PROJ}")

    rc = run(
        "j2-install",
        [
            str(REPO / "install.sh"),
            "--project",
            "--agent",
            "pi",
            "--without-prereqs",
            "--yes",
            "--skill",
            "resume-from-agent",
        ],
        PROJ,
        env,
    )
    installed = PROJ / ".pi" / "skills" / "resume-from-agent" / "scripts" / "extract-session.py"
    canonical = PROJ / ".agents" / "skills" / "resume-from-agent" / "scripts" / "extract-session.py"
    log(f"pi_entry_is_symlink={installed.parent.parent.is_symlink()}")
    log(f"installed_script_exists={installed.is_file()}")
    log(f"canonical_script_exists={canonical.is_file()}")
    log(f"sibling_codex_installed={(PROJ / '.agents' / 'skills' / 'resume-from-codex').exists()}")
    if installed.is_file() and canonical.is_file():
        log(f"bytes_match_through_pi={installed.read_bytes()==canonical.read_bytes()}")
    if rc != 0 or not installed.is_file():
        log("BLOCKED: install did not produce the Pi-visible extractor")
        return 1

    codex_id = "11111111-2222-3333-4444-555555555555"
    pi_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    other_id = "bbbbbbbb-cccc-dddd-eeee-ffffffffffff"
    codex_path = (
        HOME / ".codex" / "sessions" / "2026" / "12" / "01"
        / f"rollout-2026-12-01T12-00-00-{codex_id}.jsonl"
    )
    write_jsonl(
        codex_path,
        [
            {
                "timestamp": "2026-12-01T12:00:00Z",
                "type": "session_meta",
                "payload": {
                    "id": codex_id,
                    "cwd": str(PROJ),
                    "git": {"branch": "fix-invoice"},
                },
            },
            "null",
            {
                "timestamp": "2026-12-01T12:00:01Z",
                "type": "event_msg",
                "payload": {
                    "type": "user_message",
                    "message": "Implement invoice rounding and add boundary tests.",
                },
            },
            {
                "timestamp": "2026-12-01T12:00:02Z",
                "type": "response_item",
                "payload": {
                    "type": "function_call",
                    "name": "apply_patch",
                    "arguments": json.dumps({"path": "src/invoice.py"}),
                },
            },
            {
                "timestamp": "2026-12-01T12:00:03Z",
                "type": "event_msg",
                "payload": {
                    "type": "agent_message",
                    "phase": "commentary",
                    "message": "I will round half away from zero in src/invoice.py.",
                },
            },
            {
                "timestamp": "2026-12-01T12:00:04Z",
                "type": "event_msg",
                "payload": {
                    "type": "turn_aborted",
                    "turn_id": "t1",
                    "reason": "interrupted",
                },
            },
        ],
    )
    pi_dir = HOME / ".pi" / "agent" / "sessions" / ("--" + str(PROJ).strip("/").replace("/", "-") + "--")
    pi_path = pi_dir / f"2026-12-01T10-00-00-000Z_{pi_id}.jsonl"
    write_jsonl(
        pi_path,
        [
            {
                "type": "session",
                "version": 3,
                "id": pi_id,
                "timestamp": "2026-12-01T10:00:00.000Z",
                "cwd": str(PROJ),
            },
            {
                "type": "message",
                "id": "u1",
                "timestamp": "2026-12-01T10:00:01.000Z",
                "message": {
                    "role": "user",
                    "content": [{"type": "text", "text": "Older Pi note: sketch the invoice helper only."}],
                },
            },
            {
                "type": "message",
                "id": "a1",
                "timestamp": "2026-12-01T10:00:02.000Z",
                "message": {
                    "role": "assistant",
                    "content": [{"type": "text", "text": "Sketch only. No tests yet."}],
                },
            },
        ],
    )
    other_dir = HOME / ".pi" / "agent" / "sessions" / ("--" + str(OTHER).strip("/").replace("/", "-") + "--")
    other_path = other_dir / f"2026-12-01T13-00-00-000Z_{other_id}.jsonl"
    write_jsonl(
        other_path,
        [
            {
                "type": "session",
                "version": 3,
                "id": other_id,
                "timestamp": "2026-12-01T13:00:00.000Z",
                "cwd": str(OTHER),
            },
            {
                "type": "message",
                "message": {
                    "role": "user",
                    "content": [{"type": "text", "text": "Migrate the OTHER project database."}],
                },
            },
        ],
    )
    os.utime(pi_path, (1_700_000_000, 1_700_000_000))
    os.utime(codex_path, (1_700_000_100, 1_700_000_100))
    os.utime(other_path, (1_700_000_200, 1_700_000_200))

    extractor = str(installed)
    run("j2-latest", [sys.executable, extractor, "--cwd", str(PROJ)], PROJ, env)
    run("j2-list", [sys.executable, extractor, "--cwd", str(PROJ), "--list"], PROJ, env)
    run(
        "j2-wrong-id",
        [sys.executable, extractor, "--cwd", str(PROJ), "does-not-exist"],
        PROJ,
        env,
    )
    run(
        "j2-id-prefix",
        [sys.executable, extractor, "--cwd", str(PROJ), "11111111-2222"],
        PROJ,
        env,
    )
    run(
        "j2-explicit-path",
        [sys.executable, extractor, "--path", str(codex_path)],
        PROJ,
        env,
    )

    # Neighboring Pi paths that encode to the same directory.
    left = COLLIDE_BASE / "apps" / "web-api"
    right = COLLIDE_BASE / "apps-web" / "api"
    left.mkdir(parents=True)
    right.mkdir(parents=True)
    encoded = "--" + str(left).strip("/").replace("/", "-") + "--"
    encoded_right = "--" + str(right).strip("/").replace("/", "-") + "--"
    log(f"collision_encoding_equal={encoded==encoded_right} left={encoded}")
    collide_dir = HOME / ".pi" / "agent" / "sessions" / encoded
    left_id = "cccccccc-dddd-eeee-ffff-000000000001"
    right_id = "cccccccc-dddd-eeee-ffff-000000000002"
    left_path = collide_dir / f"2026-12-01T09-00-00-000Z_{left_id}.jsonl"
    right_path = collide_dir / f"2026-12-01T11-00-00-000Z_{right_id}.jsonl"
    write_jsonl(
        left_path,
        [
            {"type": "session", "version": 3, "id": left_id, "cwd": str(left)},
            {
                "type": "message",
                "message": {
                    "role": "user",
                    "content": [{"type": "text", "text": "Fix login for web-api."}],
                },
            },
        ],
    )
    write_jsonl(
        right_path,
        [
            {"type": "session", "version": 3, "id": right_id, "cwd": str(right)},
            {
                "type": "message",
                "message": {
                    "role": "user",
                    "content": [{"type": "text", "text": "Migrate the OTHER project database."}],
                },
            },
        ],
    )
    os.utime(left_path, (1_700_000_300, 1_700_000_300))
    os.utime(right_path, (1_700_000_400, 1_700_000_400))
    run(
        "j2-pi-collision",
        [sys.executable, extractor, "--cwd", str(left), "pi"],
        left,
        env,
    )
    run(
        "j2-pi-collision-list",
        [sys.executable, extractor, "--cwd", str(left), "--agent", "pi", "--list"],
        left,
        env,
    )
    log("journey2 done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

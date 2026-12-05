#!/usr/bin/env python3
"""Replay journey 2 with a Codex transcript shaped like observed rollouts."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ET = Path(sys.argv[1])
REPO = Path("/Users/jonathanbaldie/Code-2/github.com/jonbaldie/skills")
RUN = sys.argv[2]
LOG = ET / "logs" / f"journey2-replay-{RUN}.log"
HOME = ET / "fixtures" / f"j2r-{RUN}-home"
PROJ = ET / "fixtures" / f"j2r-{RUN}-project"
OTHER = ET / "fixtures" / f"j2r-{RUN}-other"


def log(text: str) -> None:
    with LOG.open("a") as fh:
        fh.write(text if text.endswith("\n") else text + "\n")


def write_jsonl(path: Path, records: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for record in records:
        lines.append(record if isinstance(record, str) else json.dumps(record))
    path.write_text("\n".join(lines) + "\n")


def run(name: str, args: list[str], cwd: Path, env: dict) -> int:
    log(f"===== {name} =====")
    log("cmd=" + " ".join(args))
    proc = subprocess.run(args, cwd=cwd, env=env, text=True, capture_output=True)
    (ET / "logs" / f"{name}.out").write_text(
        proc.stdout + ("\n--- stderr ---\n" + proc.stderr if proc.stderr else "")
    )
    log(f"exit={proc.returncode}")
    log(proc.stdout)
    if proc.stderr:
        log("----- stderr -----")
        log(proc.stderr)
    return proc.returncode


def main() -> int:
    if LOG.exists():
        LOG.unlink()
    for path in (HOME, PROJ, OTHER):
        shutil.rmtree(path, ignore_errors=True)
        path.mkdir(parents=True)
    (PROJ / "src").mkdir()
    (PROJ / "src" / "invoice.py").write_text("def round_invoice(cents): return cents\n")
    env = os.environ.copy()
    env["HOME"] = str(HOME)
    env.pop("CODEX_HOME", None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"

    rc = subprocess.run(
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
        cwd=PROJ,
        env=env,
        text=True,
        capture_output=True,
    )
    log(f"install_exit={rc.returncode}")
    if rc.returncode != 0:
        log(rc.stdout)
        log(rc.stderr)
        return rc.returncode
    extractor = PROJ / ".pi" / "skills" / "resume-from-agent" / "scripts" / "extract-session.py"
    log(f"extractor_exists={extractor.is_file()} symlink={extractor.parent.parent.is_symlink()}")

    codex_id = "11111111-2222-3333-4444-555555555555"
    other_id = "99999999-2222-3333-4444-555555555555"
    codex_path = (
        HOME / ".codex" / "sessions" / "2026" / "12" / "01"
        / f"rollout-2026-12-01T12-00-00-{codex_id}.jsonl"
    )
    exec_input = "python3 - <<'PY'\nfrom pathlib import Path\nPath('src/invoice.py').write_text('rounded')\nPY"
    write_jsonl(
        codex_path,
        [
            {
                "timestamp": "2026-12-01T12:00:00Z",
                "type": "session_meta",
                "payload": {"id": codex_id, "cwd": str(PROJ), "git": {"branch": "fix-invoice"}},
            },
            "null",
            {
                "timestamp": "2026-12-01T12:00:01Z",
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [
                        {
                            "type": "input_text",
                            "text": "Implement invoice rounding and add boundary tests.",
                        }
                    ],
                },
            },
            {
                "timestamp": "2026-12-01T12:00:02Z",
                "type": "response_item",
                "payload": {
                    "type": "custom_tool_call",
                    "name": "exec",
                    "input": exec_input,
                    "status": "completed",
                },
            },
            {
                "timestamp": "2026-12-01T12:00:03Z",
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "assistant",
                    "content": [
                        {
                            "type": "output_text",
                            "text": "I will round half away from zero in src/invoice.py.",
                        }
                    ],
                },
            },
            {
                "timestamp": "2026-12-01T12:00:04Z",
                "type": "event_msg",
                "payload": {"type": "turn_aborted", "reason": "interrupted"},
            },
        ],
    )
    other_path = (
        HOME / ".codex" / "sessions" / "2026" / "12" / "01"
        / f"rollout-2026-12-01T13-00-00-{other_id}.jsonl"
    )
    write_jsonl(
        other_path,
        [
            {
                "type": "session_meta",
                "payload": {"id": other_id, "cwd": str(OTHER)},
            },
            {
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": "Migrate the OTHER project database."}],
                },
            },
        ],
    )
    os.utime(codex_path, (1_700_000_100, 1_700_000_100))
    os.utime(other_path, (1_700_000_200, 1_700_000_200))
    run(f"j2r-{RUN}-latest", [sys.executable, str(extractor), "--cwd", str(PROJ)], PROJ, env)
    sibling = REPO / "skills" / "resume-from-codex" / "scripts" / "extract-session.py"
    run(
        f"j2r-{RUN}-sibling",
        [sys.executable, str(sibling), str(codex_path)],
        PROJ,
        env,
    )
    log("replay done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Journey 3: install resume-from-pr and extract a real GitHub PR brief."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

ET = Path(sys.argv[1])
REPO = Path("/Users/jonathanbaldie/Code-2/github.com/jonbaldie/skills")
LOG = ET / "logs" / "journey3.log"
HOME = ET / "fixtures" / "j3-home"
PROJ = ET / "fixtures" / "j3-project"


def log(text: str) -> None:
    with LOG.open("a") as fh:
        fh.write(text if text.endswith("\n") else text + "\n")


def run(name: str, args: list[str], cwd: Path, env: dict) -> int:
    log(f"===== {name} =====")
    log("cwd=" + str(cwd))
    log("cmd=" + " ".join(args))
    proc = subprocess.run(args, cwd=cwd, env=env, text=True, capture_output=True)
    (ET / "logs" / f"{name}.out").write_text(
        proc.stdout + ("\n--- stderr ---\n" + proc.stderr if proc.stderr else "")
    )
    (ET / "logs" / f"{name}.rc").write_text(str(proc.returncode))
    log(f"exit={proc.returncode}")
    log(proc.stdout)
    if proc.stderr:
        log("----- stderr -----")
        log(proc.stderr)
    return proc.returncode


def main() -> int:
    if LOG.exists():
        LOG.unlink()
    shutil.rmtree(HOME, ignore_errors=True)
    shutil.rmtree(PROJ, ignore_errors=True)
    HOME.mkdir(parents=True)
    PROJ.mkdir()
    env = os.environ.copy()
    env["HOME"] = str(HOME)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    # Keep gh auth from the real home; the isolated HOME would hide it.
    real_home = os.environ.get("HOME", "")
    gh_config = Path(real_home) / ".config" / "gh"
    if gh_config.is_dir():
        dest = HOME / ".config" / "gh"
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(gh_config, dest)
        log(f"gh_config_linked={dest}")
    log("journey3 start")
    rc = run(
        "j3-install",
        [
            str(REPO / "install.sh"),
            "--project",
            "--agent",
            "pi",
            "--without-prereqs",
            "--yes",
            "--skill",
            "resume-from-pr",
        ],
        PROJ,
        env,
    )
    script = PROJ / ".pi" / "skills" / "resume-from-pr" / "scripts" / "extract-pr.py"
    log(f"script_exists={script.is_file()} symlink={script.parent.parent.is_symlink()}")
    if rc != 0 or not script.is_file():
        return 1
    base = [sys.executable, str(script), "--cwd", str(REPO)]
    run("j3-current-branch", base, REPO, env)
    run("j3-number", [*base, "163"], REPO, env)
    run(
        "j3-url",
        [*base, "https://github.com/jonbaldie/skills/pull/163"],
        REPO,
        env,
    )
    run(
        "j3-url-files-punct",
        [*base, "https://github.com/jonbaldie/skills/pull/163/files."],
        REPO,
        env,
    )
    run("j3-owner-number", [*base, "jonbaldie/skills#163"], REPO, env)
    run("j3-missing", [*base, "999999"], REPO, env)
    run(
        "j3-issue-url",
        [*base, "https://github.com/jonbaldie/skills/issues/243"],
        REPO,
        env,
    )
    run(
        "j3-other-cwd",
        [
            sys.executable,
            str(script),
            "--cwd",
            str(PROJ),
            "https://github.com/jonbaldie/skills/pull/183",
        ],
        PROJ,
        env,
    )
    api = subprocess.run(
        [
            "gh",
            "pr",
            "view",
            "163",
            "--repo",
            "jonbaldie/skills",
            "--json",
            "number,url,state,isDraft,headRefName,headRefOid,baseRefName,title",
        ],
        cwd=REPO,
        env=env,
        text=True,
        capture_output=True,
    )
    (ET / "logs" / "j3-api.json").write_text(api.stdout or api.stderr)
    log(f"api_exit={api.returncode}")
    log(api.stdout or api.stderr)
    log("journey3 done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

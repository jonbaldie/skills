#!/bin/bash
# Journey 1: install skills for a project and copy them into Cursor's skill dir.
set -u
ET="${1:?scratch dir}"
REPO="/Users/jonathanbaldie/Code-2/github.com/jonbaldie/skills"
LOG="$ET/logs/journey1.log"
: >"$LOG"

run() {
  local name="$1"
  shift
  {
    echo "===== $name ====="
    echo "time=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    echo "cwd=$(pwd)"
    echo "cmd: $*"
  } >>"$LOG"
  local out rc
  out="$ET/logs/${name}.out"
  set +e
  "$@" >"$out" 2>&1
  rc=$?
  set -e
  {
    echo "exit=$rc"
    echo "----- output -----"
    cat "$out"
    echo
  } >>"$LOG"
  echo "$rc" >"$ET/logs/${name}.rc"
  return 0
}

set -e
PROJ="$ET/fixtures/j1-project"
HOME1="$ET/fixtures/j1-home"
rm -rf "$PROJ" "$HOME1"
mkdir -p "$PROJ" "$HOME1"
export HOME="$HOME1"
unset CODEX_HOME CLAUDE_CONFIG_DIR XDG_CONFIG_HOME
cd "$PROJ"

{
  echo "journey1 start $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "commit=$(git -C "$REPO" rev-parse HEAD)"
  echo "project=$PROJ"
  echo "home=$HOME1"
} >>"$LOG"

# Ordinary path: documented project install for cursor, skip prereqs.
run install-cursor \
  "$REPO/install.sh" --project --agent cursor --without-prereqs --yes

python3 - <<PY >>"$LOG"
import os, hashlib, pathlib
proj = pathlib.Path("$PROJ")
repo = pathlib.Path("$REPO")
skills = proj / ".agents" / "skills"
print("===== lasting effects after install =====")
print("skills_dir_exists", skills.is_dir())
names = sorted(p.name for p in skills.iterdir()) if skills.is_dir() else []
print("installed_count", len(names))
print("installed", " ".join(names))
print("has_tutor", "tutor" in names)
print("has_ship_spec", "ship-spec" in names)
cursor = pathlib.Path("$HOME1") / ".cursor" / "skills"
print("cursor_skills_exists", cursor.exists())
# sample byte match and symlink check
sample = skills / "options" / "SKILL.md"
src = repo / "skills" / "options" / "SKILL.md"
print("options_is_symlink", sample.is_symlink())
print("options_dir_is_symlink", (skills / "options").is_symlink())
if sample.is_file() and src.is_file():
    print("options_bytes_match", sample.read_bytes() == src.read_bytes())
# no skill entry should be a symlink to the checkout
linked = []
for p in skills.iterdir():
    if p.is_symlink():
        linked.append(f"{p.name}->{os.readlink(p)}")
print("symlinked_entries", linked or "none")
# unrelated project file
print("project_readme_untouched", not (proj / "README.md").exists())
PY

# Variation: invalid agent must fail and not install into a fresh project.
PROJ2="$ET/fixtures/j1-invalid"
mkdir -p "$PROJ2"
cd "$PROJ2"
run install-invalid-agent \
  "$REPO/install.sh" --project --agent not-an-agent --without-prereqs --yes
python3 - <<PY >>"$LOG"
import pathlib
print("invalid_project_agents", (pathlib.Path("$PROJ2")/".agents").exists())
PY

# Variation: correct the agent and install only two skills, then repeat.
run install-filtered \
  "$REPO/install.sh" --project --agent cursor --without-prereqs --yes \
  --skill options --skill resume-from-agent
run install-filtered-repeat \
  "$REPO/install.sh" --project --agent cursor --without-prereqs --yes \
  --skill options --skill resume-from-agent
python3 - <<PY >>"$LOG"
import pathlib
skills = pathlib.Path("$PROJ2")/".agents"/"skills"
names = sorted(p.name for p in skills.iterdir()) if skills.is_dir() else []
print("===== filtered install =====")
print("names", names)
opt = skills/"options"/"SKILL.md"
print("options_readable", opt.is_file(), "bytes", opt.stat().st_size if opt.is_file() else None)
# sentinel inside managed skill, then we will not sync this project
opt.write_text(opt.read_text() + "\n<!-- sentinel -->\n")
print("sentinel_written", "sentinel" in opt.read_text())
PY

# Global install into isolated home: README says cursor agent lands in ~/.agents/skills.
cd "$PROJ"
run install-global-cursor \
  "$REPO/install.sh" --global --agent cursor --without-prereqs --yes
python3 - <<PY >>"$LOG"
import os, pathlib, shutil
home = pathlib.Path("$HOME1")
agents = home/".agents"/"skills"
cursor = home/".cursor"/"skills"
print("===== global cursor install =====")
print("agents_count", len(list(agents.iterdir())) if agents.is_dir() else 0)
print("cursor_exists", cursor.exists())
print("has_tutor", (agents/"tutor").exists() if agents.is_dir() else None)
print("has_ship_spec", (agents/"ship-spec").exists() if agents.is_dir() else None)
# README: copy each skill into ~/.cursor/skills as a real directory; never symlink.
cursor.mkdir(parents=True)
for src in sorted(agents.iterdir()):
    if not src.is_dir():
        continue
    dest = cursor/src.name
    shutil.copytree(src, dest, symlinks=False)
print("copied", len(list(cursor.iterdir())))
symlinks = [p.name for p in cursor.iterdir() if p.is_symlink()]
print("cursor_symlinks", symlinks or "none")
# independence: edit canonical, cursor copy must not change
canon = agents/"options"/"SKILL.md"
copy = cursor/"options"/"SKILL.md"
before = copy.read_bytes()
canon.write_text(canon.read_text() + "\n<!-- canonical-only -->\n")
after = copy.read_bytes()
print("cursor_copy_independent", before == after)
print("cursor_copy_matches_pre_edit", "canonical-only" not in copy.read_text())
PY

echo "journey1 install phase done" >>"$LOG"

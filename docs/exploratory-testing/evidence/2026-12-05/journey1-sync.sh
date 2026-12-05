#!/bin/bash
# Journey 1 variation: sync both collections, preserve unrelated skills, copy for Cursor.
set -u
ET="${1:?}"
REPO="/Users/jonathanbaldie/Code-2/github.com/jonbaldie/skills"
LOG="$ET/logs/journey1-sync.log"
: >"$LOG"
run() {
  local name="$1"; shift
  {
    echo "===== $name ====="
    echo "time=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    echo "cwd=$(pwd)"
    printf 'cmd:'; printf ' %q' "$@"; echo
  } >>"$LOG"
  local out="$ET/logs/${name}.out" rc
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
}

set -e
PROJ="$ET/fixtures/j1-sync"
HOME1="$ET/fixtures/j1-sync-home"
rm -rf "$PROJ" "$HOME1"
mkdir -p "$PROJ/notes" "$HOME1"
printf 'keep me\n' >"$PROJ/notes/local.txt"
export HOME="$HOME1"
unset CODEX_HOME CLAUDE_CONFIG_DIR XDG_CONFIG_HOME MATTPOCOCK_SKILLS_REPO JONBALDIE_SKILLS_REPO
cd "$PROJ"
SYNC="$REPO/skills/sync-jonbaldie-skills/scripts/sync-skills.sh"
COPY="$REPO/skills/sync-jonbaldie-skills/scripts/copy-to-skill-dirs.sh"

{
  echo "sync start $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "project=$PROJ home=$HOME1"
} >>"$LOG"

run sync-first "$SYNC" "$PROJ"
python3 - <<PY >>"$LOG"
import hashlib, pathlib
proj = pathlib.Path("$PROJ")
skills = proj/".agents"/"skills"
manifest = proj/".agents"/"sync-jonbaldie-skills.manifest"
print("===== after first sync =====")
print("skills_count", len(list(skills.iterdir())) if skills.is_dir() else 0)
print("has_tutor", (skills/"tutor").exists())
print("has_ship_spec", (skills/"ship-spec").exists())
print("notes_kept", (proj/"notes"/"local.txt").read_text().strip())
print("manifest_exists", manifest.is_file())
if manifest.is_file():
    text = manifest.read_text()
    print("manifest_head")
    print("\n".join(text.splitlines()[:4]))
    print("manifest_sha256", hashlib.sha256(text.encode()).hexdigest())
print("options_symlink", (skills/"options").is_symlink())
PY

# Unrelated skill plus a stale file inside a managed skill.
mkdir -p "$PROJ/.agents/skills/my-local-skill"
printf 'local skill\n' >"$PROJ/.agents/skills/my-local-skill/SKILL.md"
printf '\n<!-- stale -->\n' >>"$PROJ/.agents/skills/options/SKILL.md"
MANIFEST_BEFORE=$(python3 -c 'import hashlib,pathlib; p=pathlib.Path("'"$PROJ"'/.agents/sync-jonbaldie-skills.manifest"); print(hashlib.sha256(p.read_bytes()).hexdigest())')
echo "manifest_before=$MANIFEST_BEFORE" >>"$LOG"

run sync-repeat "$SYNC" "$PROJ"
python3 - <<PY >>"$LOG"
import pathlib
proj = pathlib.Path("$PROJ")
skills = proj/".agents"/"skills"
opt = (skills/"options"/"SKILL.md").read_text()
print("===== after repeat sync =====")
print("stale_gone", "stale" not in opt)
print("local_skill_remains", (skills/"my-local-skill"/"SKILL.md").is_file())
print("notes_kept", (proj/"notes"/"local.txt").read_text().strip())
print("has_tutor", (skills/"tutor").exists())
import hashlib
manifest = proj/".agents"/"sync-jonbaldie-skills.manifest"
print("manifest_sha_after_repeat", hashlib.sha256(manifest.read_bytes()).hexdigest())
PY
MANIFEST_AFTER=$(python3 -c 'import hashlib,pathlib; p=pathlib.Path("'$PROJ'/.agents/sync-jonbaldie-skills.manifest"); print(hashlib.sha256(p.read_bytes()).hexdigest())')
echo "manifest_after=$MANIFEST_AFTER" >>"$LOG"

# Copy script before any manifest should fail. Use a throwaway dir that has skills but no manifest.
NOMAN="$ET/fixtures/j1-nomanifest"
rm -rf "$NOMAN"
mkdir -p "$NOMAN/.agents/skills/options"
printf 'x\n' >"$NOMAN/.agents/skills/options/SKILL.md"
run copy-without-manifest "$COPY" "$NOMAN" "$HOME1/.cursor/skills"

# Scripted copy of managed skills into Cursor's personal directory.
run copy-cursor-path "$COPY" "$PROJ" "$HOME1/.cursor/skills"
python3 - <<PY >>"$LOG"
import os, pathlib
home = pathlib.Path("$HOME1")
cursor = home/".cursor"/"skills"
print("===== cursor path copy =====")
print("exists", cursor.is_dir())
entries = list(cursor.iterdir()) if cursor.is_dir() else []
print("count", len(entries))
print("symlinks", [p.name for p in entries if p.is_symlink()] or "none")
opt = cursor/"options"/"SKILL.md"
canon = pathlib.Path("$PROJ")/".agents"/"skills"/"options"/"SKILL.md"
print("bytes_match", opt.is_file() and opt.read_bytes()==canon.read_bytes())
print("local_skill_not_copied", not (cursor/"my-local-skill").exists())
print("manifest_copied", (cursor/".sync-jonbaldie-skills.manifest").is_file())
PY

# --agent cursor should be the canonical project dir, not ~/.cursor/skills.
run copy-agent-cursor "$COPY" "$PROJ" --agent cursor
python3 - <<PY >>"$LOG"
import pathlib
print("cursor_home_still", (pathlib.Path("$HOME1")/".cursor"/"skills").is_dir())
PY

# Symlink of the canonical tree must not be treated as a safe extra destination.
ln -s "$PROJ/.agents/skills" "$HOME1/skills-link"
run copy-symlink-dest "$COPY" "$PROJ" "$HOME1/skills-link"
python3 - <<PY >>"$LOG"
import pathlib
link = pathlib.Path("$HOME1/skills-link")
print("link_still_symlink", link.is_symlink())
print("canonical_options_still_file", (pathlib.Path("$PROJ")/".agents"/"skills"/"options"/"SKILL.md").is_file())
PY

# Unknown agent must fail before copying a second destination. Use a fresh cursor dir.
run copy-unknown-agent "$COPY" "$PROJ" --agent not-an-agent "$HOME1/.cursor/skills-other"
python3 - <<PY >>"$LOG"
import pathlib
print("other_created", (pathlib.Path("$HOME1")/".cursor"/"skills-other").exists())
PY

# Failure variation: missing prerequisite repo. Keep the successful manifest hash.
export MATTPOCOCK_SKILLS_REPO="$ET/fixtures/missing-mattpocock"
run sync-missing-prereq "$SYNC" "$PROJ"
python3 - <<PY >>"$LOG"
import hashlib, pathlib
p = pathlib.Path("$PROJ")/".agents"/"sync-jonbaldie-skills.manifest"
print("manifest_sha_after_failure", hashlib.sha256(p.read_bytes()).hexdigest())
print("manifest_after_success", "$MANIFEST_AFTER")
print("manifest_unchanged", hashlib.sha256(p.read_bytes()).hexdigest()=="$MANIFEST_AFTER")
print("local_skill_remains", (pathlib.Path("$PROJ")/".agents"/"skills"/"my-local-skill"/"SKILL.md").is_file())
PY

echo "journey1 sync done" >>"$LOG"

#!/usr/bin/env bash

set -euo pipefail

# shellcheck source=tests/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
new_sandbox test-sweep-skills-install

readonly sync_script="${repository_root}/skills/sync-jonbaldie-skills/scripts/sync-skills.sh"
readonly copy_script="${repository_root}/skills/sync-jonbaldie-skills/scripts/copy-to-skill-dirs.sh"

assert_file() {
  [[ -f "$1" ]] || fail "expected file: $1"
}

assert_missing() {
  [[ ! -e "$1" ]] || fail "expected missing path: $1"
}

assert_same_file() {
  cmp -s "$1" "$2" || fail "file content differs: $1 vs $2"
}

assert_content() {
  local expected="$1"
  local file="$2"
  local actual
  actual="$(<"${file}")"
  [[ "${actual}" == "${expected}" ]] ||
    fail "expected '${expected}' in ${file}, got '${actual}'"
}

run_local_install() {
  local project="$1"
  local log_file="$2"
  shift 2
  mkdir -p "${project}"
  (
    cd "${project}"
    "${repository_root}/install.sh" \
      --project \
      --agent universal \
      --without-prereqs \
      --copy \
      "$@" \
      >"${log_file}" 2>&1
  )
}

assert_missing "${repository_root}/skills/bug-sweep"
assert_missing "${repository_root}/skills/in-progress/bug-sweep"
assert_missing "${repository_root}/skills/deprecated/bug-sweep"

install_project="${test_root}/install-golden"
run_local_install "${install_project}" "${test_root}/install-golden.log" \
  --skill sweep-bugs \
  --skill sweep-enhancements

actual_tree="$(
  cd "${install_project}/.agents/skills"
  find . -type f | LC_ALL=C sort
)"
expected_tree='./sweep-bugs/SKILL.md
./sweep-bugs/agents/openai.yaml
./sweep-enhancements/SKILL.md
./sweep-enhancements/agents/openai.yaml'
[[ "${actual_tree}" == "${expected_tree}" ]] ||
  fail "installed file tree drifted:
expected:
${expected_tree}
actual:
${actual_tree}"

for skill in sweep-bugs sweep-enhancements; do
  assert_same_file \
    "${repository_root}/skills/${skill}/SKILL.md" \
    "${install_project}/.agents/skills/${skill}/SKILL.md"
  assert_same_file \
    "${repository_root}/skills/${skill}/agents/openai.yaml" \
    "${install_project}/.agents/skills/${skill}/agents/openai.yaml"
done

legacy_only_project="${test_root}/negative-legacy-name"
if run_local_install "${legacy_only_project}" "${test_root}/legacy-only.log" \
  --skill bug-sweep; then
  fail "expected --skill bug-sweep to fail when bug-sweep is renamed"
fi
grep -Fxq "No matching skills found for: bug-sweep" "${test_root}/legacy-only.log" ||
  fail "expected no-match diagnostic for bug-sweep, got: $(<"${test_root}/legacy-only.log")"
assert_missing "${legacy_only_project}/.agents/skills/bug-sweep"
assert_missing "${legacy_only_project}/.agents/skills/sweep-bugs"

mixed_filter_project="${test_root}/negative-mixed-filter"
run_local_install "${mixed_filter_project}" "${test_root}/mixed-filter.log" \
  --skill sweep-bugs \
  --skill bug-sweep
assert_file "${mixed_filter_project}/.agents/skills/sweep-bugs/SKILL.md"
assert_missing "${mixed_filter_project}/.agents/skills/bug-sweep"
assert_missing "${mixed_filter_project}/.agents/skills/sweep-enhancements"

enhancements_only_project="${test_root}/negative-enhancements-only"
run_local_install "${enhancements_only_project}" "${test_root}/enhancements-only.log" \
  --skill sweep-enhancements
assert_file "${enhancements_only_project}/.agents/skills/sweep-enhancements/SKILL.md"
assert_missing "${enhancements_only_project}/.agents/skills/sweep-bugs"
assert_missing "${enhancements_only_project}/.agents/skills/bug-sweep"

matt_repo="${test_root}/matt-fixture"
make_skill "${matt_repo}/skills/engineering/triage" triage 'Triage fixture.'
make_skill "${matt_repo}/skills/engineering/diagnosing-bugs" diagnosing-bugs 'Diagnose fixture.'
make_skill "${matt_repo}/skills/engineering/implement" implement 'Implement fixture.'
commit_repository "${matt_repo}"

jon_repo="${test_root}/jon-fixture"
mkdir -p "${jon_repo}/skills"
cp -R "${repository_root}/skills/sweep-bugs" "${jon_repo}/skills/sweep-bugs"
cp -R "${repository_root}/skills/sweep-enhancements" "${jon_repo}/skills/sweep-enhancements"
cp -R "${repository_root}/skills/sync-jonbaldie-skills" "${jon_repo}/skills/sync-jonbaldie-skills"
commit_repository "${jon_repo}"

migrated_project="${test_root}/migrated-project"
mkdir -p \
  "${migrated_project}/.agents/skills/bug-sweep" \
  "${migrated_project}/.agents/skills/local-only" \
  "${migrated_project}/.claude/skills/bug-sweep" \
  "${migrated_project}/.claude/skills/local-only"
printf '%s\n' 'legacy managed bug-sweep' >"${migrated_project}/.agents/skills/bug-sweep/SKILL.md"
printf '%s\n' 'keep local' >"${migrated_project}/.agents/skills/local-only/SKILL.md"
printf '%s\n' 'bug-sweep' >"${migrated_project}/.agents/sync-jonbaldie-skills.manifest"
printf '%s\n' 'legacy claude bug-sweep' >"${migrated_project}/.claude/skills/bug-sweep/SKILL.md"
printf '%s\n' 'keep claude local' >"${migrated_project}/.claude/skills/local-only/SKILL.md"
printf '%s\n' 'bug-sweep' >"${migrated_project}/.claude/skills/.sync-jonbaldie-skills.manifest"

MATTPOCOCK_SKILLS_REPO="${matt_repo}" \
JONBALDIE_SKILLS_REPO="${jon_repo}" \
  "${sync_script}" "${migrated_project}" >"${test_root}/sync.log" 2>&1

"${copy_script}" "${migrated_project}" .claude/skills >"${test_root}/copy.log" 2>&1

assert_missing "${migrated_project}/.agents/skills/bug-sweep"
assert_missing "${migrated_project}/.claude/skills/bug-sweep"
assert_content 'keep local' "${migrated_project}/.agents/skills/local-only/SKILL.md"
assert_content 'keep claude local' "${migrated_project}/.claude/skills/local-only/SKILL.md"

for skill in sweep-bugs sweep-enhancements; do
  assert_same_file \
    "${repository_root}/skills/${skill}/SKILL.md" \
    "${migrated_project}/.agents/skills/${skill}/SKILL.md"
  assert_same_file \
    "${repository_root}/skills/${skill}/SKILL.md" \
    "${migrated_project}/.claude/skills/${skill}/SKILL.md"
done

manifest_entries="$(grep -v '^#' "${migrated_project}/.agents/sync-jonbaldie-skills.manifest")"
expected_manifest='diagnosing-bugs
implement
sweep-bugs
sweep-enhancements
sync-jonbaldie-skills
triage'
[[ "${manifest_entries}" == "${expected_manifest}" ]] ||
  fail "managed manifest drifted:
expected:
${expected_manifest}
actual:
${manifest_entries}"

unmanaged_legacy_project="${test_root}/unmanaged-legacy-project"
mkdir -p "${unmanaged_legacy_project}/.agents/skills/bug-sweep"
printf '%s\n' 'local unmanaged bug-sweep' >"${unmanaged_legacy_project}/.agents/skills/bug-sweep/SKILL.md"

MATTPOCOCK_SKILLS_REPO="${matt_repo}" \
JONBALDIE_SKILLS_REPO="${jon_repo}" \
  "${sync_script}" "${unmanaged_legacy_project}" >"${test_root}/unmanaged-sync.log" 2>&1

assert_content 'local unmanaged bug-sweep' "${unmanaged_legacy_project}/.agents/skills/bug-sweep/SKILL.md"
assert_same_file \
  "${repository_root}/skills/sweep-bugs/SKILL.md" \
  "${unmanaged_legacy_project}/.agents/skills/sweep-bugs/SKILL.md"
assert_same_file \
  "${repository_root}/skills/sweep-enhancements/SKILL.md" \
  "${unmanaged_legacy_project}/.agents/skills/sweep-enhancements/SKILL.md"

for colliding_skill in sweep-bugs sweep-enhancements; do
  collision_matt="${test_root}/collision-matt-${colliding_skill}"
  make_skill "${collision_matt}/skills/engineering/${colliding_skill}" "${colliding_skill}" 'Collision.'
  commit_repository "${collision_matt}"

  untouched_project="${test_root}/untouched-${colliding_skill}"
  mkdir -p "${untouched_project}"
  if MATTPOCOCK_SKILLS_REPO="${collision_matt}" \
     JONBALDIE_SKILLS_REPO="${jon_repo}" \
     "${sync_script}" "${untouched_project}" >"${test_root}/collision-${colliding_skill}.log" 2>&1; then
    fail "expected sync-skills.sh to fail on ${colliding_skill} collision"
  fi
  grep -q "normalized skill name '${colliding_skill}' collides across multiple source directories:" \
    "${test_root}/collision-${colliding_skill}.log" ||
    fail "missing collision diagnostic for ${colliding_skill}"
  assert_missing "${untouched_project}/.agents"
done

pass 'sweep-bugs and sweep-enhancements install, migration, golden, and negative checks passed'

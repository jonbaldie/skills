# Exploratory pass: install, sync, and resume

2026-12-05. The local checkout was `main` at `74033ad724770181680be079f4ecfefd544ff7de` on macOS arm64 with Bash 3.2.57 and Python 3.14.10. Isolated projects and `HOME` directories lived under the pass scratch. The live agent skill directories and session stores were not written. The product has no dependency lockfile. No dependencies were installed.

One bug was confirmed and filed as [#260](https://github.com/jonbaldie/skills/issues/260). The pass did not attempt to reproduce every prior issue. Related closed issues include [#214](https://github.com/jonbaldie/skills/issues/214), [#215](https://github.com/jonbaldie/skills/issues/215), [#216](https://github.com/jonbaldie/skills/issues/216), [#243](https://github.com/jonbaldie/skills/issues/243), and [#253](https://github.com/jonbaldie/skills/issues/253). Those findings are not asserted to be regressions here.

## Install Cursor skills

The goal was to install the shipped skills for Cursor in an isolated project and read them as real directories. This journey used the local checkout. `install.sh --project --agent cursor --without-prereqs --yes` exited 0. It installed 28 skills, omitted `tutor` and `ship-spec`, and did not create `~/.cursor/skills`. The `options` directory was not a symlink, and `options/SKILL.md` matched the checkout byte for byte. An unsupported agent exited 1 and created no `.agents` directory. A filtered install of `options` and `resume-from-agent` exited 0, including a repeat. A global Cursor install wrote 28 skills under the isolated `~/.agents/skills` and did not create `~/.cursor/skills`. A separate copy of those trees stayed unchanged after a later edit to the canonical file. See [install log](evidence/2026-12-05/journey1.log).

## Sync and copy managed skills

The goal was to install both collections, replace changed managed content, keep unrelated project content, and copy managed skills into a real Cursor directory. The sync and copy scripts came from the local checkout. Sync clones the collections, so the installed skill content was not the local checkout. It installed `mattpocock/skills` at `72188b29f453b07d5759c56e303e1542cb1cea92` and `jonbaldie/skills` at `b04a20ff648ea69166a93226ce550ed200ff40ea`, one commit ahead of the tested checkout. The claims below are about that synced content and the local scripts.

The documented sync command exited 0. The project had 60 managed skill directories and no `tutor` or `ship-spec`. Before the repeat, the driver appended `<!-- stale -->` to managed `options/SKILL.md`. The repeat removed that marker. It did not create or remove a separate stale file. An unrelated `my-local-skill` and a notes file remained, and the manifest SHA-256 stayed `893210a37a7394c87e059003733dea73def4453334b7d16d6a791211c7bc9117`. Copying to an isolated `~/.cursor/skills` exited 0, wrote real directories, matched `options/SKILL.md`, and did not copy `my-local-skill`. Copying without a manifest exited 1. An unknown agent exited 1 before creating the extra destination. See [sync log](evidence/2026-12-05/journey1-sync.log).

`--agent cursor` printed `Already canonical` and did not write another copy. A destination that was a symlink to the canonical tree also resolved as already canonical, exited 0, and left the canonical file in place. That is an observation, not a failure to copy into a distinct directory. The README already says not to symlink `~/.cursor/skills` to `~/.agents/skills`.

A missing mattpocock source exited 128 and left the manifest SHA-256 unchanged. That missing path was an environment failure, not a product bug. This pass did not rerun the Claude named-agent copy from [#243](https://github.com/jonbaldie/skills/issues/243). The Cursor path copy did not print that Bash diagnostic.

## Resume the latest session for this project

The goal was to install only `resume-from-agent` for Pi and recover the latest interrupted session for the project, not a newer session from another project. The install used the local checkout and exited 0. Pi's skill entry was a symlink, the extractor bytes matched the canonical file, and `resume-from-codex` was not installed.

The first transcript stored the user goal and assistant text only in Codex `event_msg` records. The brief had the session id, cwd, a `function_call` tool, a file, and `turn_aborted: interrupted`. It omitted both the goal and the assistant sentence. See [first output](evidence/2026-12-05/j2-latest.out). On that same fixture, a wrong id exited 1 and a shortened id selected the session without restoring the goal text. See [wrong id](evidence/2026-12-05/j2-wrong-id.out) and [id prefix](evidence/2026-12-05/j2-id-prefix.out). A structural sample of 100 local Codex rollouts, spread by mtime and parsed without saving transcript text, found response-item user messages in all 100 and `event_msg` `user_message` in none. See [sample counts](evidence/2026-12-05/codex-rollout-sample.json). That sample rejects this record shape as the ordinary path. It does not show that the built-in parser handles `event_msg` text.

The repaired ordinary path used a response-item user message, a `custom_tool_call` named `exec`, an assistant message, a non-object `null` line, and `turn_aborted`. Two clean installs selected that session. Both briefs included the goal, the assistant sentence, the project cwd, and `turn_aborted: interrupted`. Neither selected the newer other-project session. Neither listed `exec`. See [replay A](evidence/2026-12-05/j2r-a-latest.out) and [replay B](evidence/2026-12-05/j2r-b-latest.out).

The same files through `resume-from-codex --cwd` and `--jsonl` exited 0 and listed `exec (1)` as well as the goal and interruption. See [sibling rerun](evidence/2026-12-05/sibling-rerun.log) and [sibling brief](evidence/2026-12-05/sibling-cwd-a.out). A first comparison failed because the Codex extractor was given a path as a session id. That was a driver failure. The later `--cwd` and `--jsonl` runs are the comparison.

The live `src/invoice.py` in the first repaired project still contained `def round_invoice(cents): return cents`. See [read-back](evidence/2026-12-05/invoice-readback.txt). The brief named that file in the assistant sentence, so the missing tool name did not hide the file. It did hide the shell call. That omission is [#260](https://github.com/jonbaldie/skills/issues/260).

As a variation, two Pi sessions shared one encoded directory name: `apps/web-api` and `apps-web/api`. Asking for the Pi session of `apps/web-api` returned that project's login goal, not the other project's database goal. See [collision brief](evidence/2026-12-05/j2-pi-collision.out).

## Extract a GitHub pull request brief

The goal was to recover the provider, URL, number, head branch, and full head SHA for an open pull request without changing the checkout. The installed `resume-from-pr` extractor returned the same header for [#163](https://github.com/jonbaldie/skills/pull/163) from the number, the URL, `jonbaldie/skills#163`, and a `/files.` suffix. Those header fields matched `gh pr view 163`. See [number](evidence/2026-12-05/j3-number.out) and [API header](evidence/2026-12-05/j3-api.json). A separate API query matched the brief's files, commit, and installer check. See [API files](evidence/2026-12-05/j3-api-files.json).

Omitting the argument on `main` exited 1 and said no open pull request exists for that branch. Number `999999` exited 1. An issue URL was rejected instead of being treated as a pull request. A draft URL, [#183](https://github.com/jonbaldie/skills/pull/183), extracted from another directory. Its draft state, head branch, and head SHA matched a later `gh pr view 183`. See [draft brief](evidence/2026-12-05/j3-other-cwd.out) and [draft API](evidence/2026-12-05/j3-api-183.json).

The status recorded after evidence collection still has HEAD at `74033ad724770181680be079f4ecfefd544ff7de` on `main`. It also lists this report's new files, so it is not a clean snapshot from the instant the extractor returned. It does show that the checkout was not left on either pull request head. See [post-journey status](evidence/2026-12-05/post-journey-status.txt). The journey did not check out either head. The brief is output only.

## Candidates

| Candidate | Outcome | Evidence |
| --- | --- | --- |
| Cross-agent Codex brief drops a goal stored only as `event_msg` | Rejected for the ordinary path. The sampled rollouts store user text as a response item. The built-in parser still dropped that text, and the assistant text, on the first fixture. | [first output](evidence/2026-12-05/j2-latest.out), [sample](evidence/2026-12-05/codex-rollout-sample.json) |
| Cross-agent brief omits Codex `custom_tool_call` names | Confirmed as [#260](https://github.com/jonbaldie/skills/issues/260). The same omission recurred in two clean installs. The Codex extractor listed `exec`. | [replay A](evidence/2026-12-05/j2r-a-latest.out), [replay B](evidence/2026-12-05/j2r-b-latest.out), [Codex extractor](evidence/2026-12-05/sibling-cwd-a.out) |
| Symlink copy destination exits 0 | Rejected. It resolved to the canonical tree and did not remove the canonical file. | [symlink output](evidence/2026-12-05/copy-symlink-dest.out) |

No candidate remained unresolved.

## Verification and limits

This pass did not run `tests/run-all.sh`. It did not exercise a live Pi or Cursor agent, Claude or OpenCode session stores, other pull-request hosts, private pull requests, or the one-line network installer. Sync used the network to clone both collections, so its installed content is the remote commits named above, not the local checkout. The isolated `HOME` for pull-request extraction linked the existing `gh` config directory and inherited the process environment. The log does not name the active GitHub account. The rollout sample read local Codex session files and saved only counts. No browser, server, container, or background process was started. [Resource registration](evidence/2026-12-05/resources.txt) records that scope. After the evidence copy, the scratch directory was removed. [Cleanup](evidence/2026-12-05/cleanup-final.txt) records the absence check.

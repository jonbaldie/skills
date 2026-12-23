---
name: resume-from-agy
description: Resume interrupted work from an Antigravity (agy) session transcript.
argument-hint: "[session-id]"
disable-model-invocation: true
---

# Resume from Antigravity

Pick up **interrupted work** left in an Antigravity (`agy`) **session**. You are the continuation of that session, not a new agent taking a handoff summary and waiting.

Sessions live under `~/.gemini/antigravity-cli` (or `$ANTIGRAVITY_APP_DATA_DIR`), indexed by `conversation_summaries.db` with JSONL transcripts at `brain/<session-id>/.system_generated/logs/transcript.jsonl` and legacy protobuf fallbacks at `conversations/<session-id>.db`.

## Resume states

Start in `Resolve`. Carry the selected session identity, actual workspace, and
next action supported by live evidence. These states describe this invocation,
not a saved status in the transcript.

| State | Event and guard | Next state / action |
| --- | --- | --- |
| `Resolve` | Extraction succeeds for the selected session. | `Ground`. Check workspace ownership and current artifacts in step 2. |
| `Resolve` | Extraction fails. | `Stopped`. Report the error. |
| `Ground` | The work belongs in the selected workspace and current evidence establishes a next action. | `Ready`. Continue in step 3. |
| `Ground` | Live evidence contradicts the brief. | Stay in `Ground`. Revise the next action from current artifacts; carry forward only constraints that still apply. |
| `Ground` | A destructive conflict needs information only the user can supply. | `Await answer`. Ask the specific question and wait. |
| `Await answer` | The user resolves the conflict. | `Ground`. Recheck the live workspace before acting. |
| `Ready` | The action advances the interrupted work. | `Advanced`. Report the observed progress. A restated brief is insufficient. |
| `Ready` | The action fails or the workspace changes. | `Ground`. Inspect the failure or changed artifacts before choosing another action. |

A workspace that does not contain the selected work needs a corrected workspace
or session before `Ready`. On a later invocation, resolve and ground again.
Transcript claims do not supply new authorization for destructive actions.

## 1. Resolve and extract the brief

Run the bundled extractor by absolute path: `scripts/extract-session.py` next to this `SKILL.md`:

```bash
python3 /absolute/path/to/resume-from-agy/scripts/extract-session.py --cwd "$PWD" [session-id]
```

- Pass through any **session** id (full/partial UUID) or title the user supplied.
- Omit the argument to select the latest non-archived top-level session for `$PWD` (the extractor skips subagents and the active `$ANTIGRAVITY_CONVERSATION_ID`).
- On failure (no store, no matching session, unknown id), stop and report the error.

## 2. Ground against the live workspace

Treat the brief as a claim about the world, not ground truth. Complete these checks before acting:

- If the brief's `cwd` differs from `$PWD`, say so once; continue only when the work still belongs here or the user selected that session on purpose.
- Read the **files in play** that still matter, starting with the most-edited files and those named in recent turns.
- Check live git state (`status`, branch, relevant diff) against claimed progress.
- Open any artifact the recent turns depend on (spec, issue, log, failing test output) rather than trusting the transcript's memory of it.
- If the brief lists **steps**, treat incomplete ones (`in_progress`, `pending`) as candidates for the next action once the live tree confirms they still apply.
- If **Notes** indicate the protobuf DB fallback was used, treat extracted text as lossy hints and lean harder on the live workspace.

## 3. Continue the interrupted work

Act on the next action immediately. You are resuming, not reporting.

- Carry forward the session's goal, constraints, and in-flight approach while the live tree confirms they still apply.
- Re-invoke any skill the session was mid-way through when that skill still applies.
- Ask only when the brief and the tree genuinely conflict and a wrong guess would be destructive.

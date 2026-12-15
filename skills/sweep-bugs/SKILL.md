---
name: sweep-bugs
description: Triage open issues independently, then diagnose and land ready-for-agent bugs.
argument-hint: "[owner/repo or path]"
disable-model-invocation: true
---

# Sweep Bugs

Triage open issues in a target repository independently, then diagnose and land
each eligible ready-for-agent bug.

Requires `mattpocock/skills` (`/triage`, `/diagnosing-bugs`) and
[`/land-the-plane`](../land-the-plane/SKILL.md).

```text
repo = user-specified repo, else current git repo, else ask

for open issues in {repo}
  /triage {issue} -> decide independently
end

for open unblocked bug + ready-for-agent issues in {repo}
  /diagnosing-bugs {issue} -> /land-the-plane
end
```

## Workflow states

Start in `Resolve`. Track the resolved repository, `triaged` set (open issues
processed this run), eligible bug queue, `attempted` set (issues already
diagnosed or failed this run), blocked candidates, per-issue outcomes (landed,
reclassified, conflicted, or blocked), and skipped non-bug or non-ready issues.

| State | Event and guard | Next state / action |
| --- | --- | --- |
| `Resolve` | Target repository is specified or inferred from the current git repository, and access to the repository and issue tracker is verified. | `Triage`. Record the repository and read its issue-tracker and triage-label config. |
| `Resolve` | No repository is specified and the working directory is not a git repository. | `Waiting`. Ask which repository to sweep and wait for the answer. |
| `Resolve` | Target repository or issue tracker is inaccessible. | `Stopped`. Report the access failure without changing issues or code. |
| `Triage` | Open issues in scope have not yet been evaluated in this run's `triaged` set. | Stay in `Triage`. Run `/triage` independently on the next unvisited open issue (including external PRs only when the repo config marks PRs as a triage surface), add it to `triaged`, and record the outcome. |
| `Triage` | Every open issue in scope is in `triaged` and at least one open issue carries `bug` and `ready-for-agent` roles (exclusively or with conflicting extra roles). | `Select`. Build the candidate bug queue using the repo's triage-label mapping, including label-conflicting candidates so `Select` flags them. |
| `Triage` | Every open issue in scope is in `triaged` and no open issue carries `bug` and `ready-for-agent` roles. | `Complete`. Report the triage outcomes and empty bug queue. |
| `Select` | Repository base branch or working tree cannot be prepared cleanly. | `Stopped`. Report the baseline blocker without modifying other issues. |
| `Select` | Next unattempted candidate has conflicting category or state roles (such as both `bug` and `enhancement`, or multiple state labels). | Stay in `Select`. Add it to `attempted`, flag the label conflict on the issue without implementing it, and continue. |
| `Select` | Next unattempted exclusive `bug` + `ready-for-agent` candidate is blocked by an open dependency or external blocker. | Stay in `Select`. Defer it as blocked without adding it to `attempted` so it can be re-evaluated if a blocker lands, and continue. |
| `Select` | Next unattempted exclusive `bug` + `ready-for-agent` candidate is unblocked and a clean base checkout is confirmed. | `Diagnose`. Add it to `attempted` and start `/diagnosing-bugs` for that issue. |
| `Select` | No unattempted label-conflicting candidate remains, and no unattempted, unblocked exclusive `bug` + `ready-for-agent` candidate remains. | `Complete`. Report every triaged, landed, reclassified, conflicted, blocked, and unverified issue with its exact disposition (sweep completion never claims a blocked or unverified issue landed). |
| `Diagnose` | `/diagnosing-bugs` reproduces the bug, isolates the root cause, and verifies a fix with regression tests. | `Land`. Hand off to [`/land-the-plane`](../land-the-plane/SKILL.md). |
| `Diagnose` | Diagnosis shows the issue is already fixed, not reproducible, out of contract, an enhancement, or needs human judgment. | `Select`. Reclassify the issue (`wontfix`, `needs-info`, `ready-for-human`, or `enhancement`) with evidence, restore a clean working tree, and continue. |
| `Diagnose` | Diagnosis hits a hard blocker on this issue while the repository baseline stays intact. | `Select`. Leave the issue open with findings, restore a clean working tree, and continue. |
| `Land` | [`/land-the-plane`](../land-the-plane/SKILL.md) reaches `Complete` and the merged or synced result is verified. | `Select`. Record the landed issue, re-check whether closing it unblocked any dependency-blocked bug, and continue. |
| `Land` | [`/land-the-plane`](../land-the-plane/SKILL.md) ends in `Integrated with failure`. | `Stopped`. Preserve failure evidence, report the failed integration, and stop without touching remaining issues. |
| `Land` | [`/land-the-plane`](../land-the-plane/SKILL.md) ends in `Stopped` or `Unverified` and the repository baseline remains clean. | `Select`. Keep the issue open with landing findings and continue to the next eligible bug. |
| `Land` | [`/land-the-plane`](../land-the-plane/SKILL.md) ends in `Stopped` or `Unverified` and the repository baseline is broken or dirty. | `Stopped`. Report the baseline and landing failure without touching remaining issues. |

## Rules

1. **Resolve and verify access first.** Use the user-specified repository, else
   the current git repository. If neither exists, ask and stop in `Waiting`.
   Verify repository and issue-tracker access before entering `Triage`. Never
   guess a repository.
2. **Decide triage independently without forcing readiness.** Evaluate each
   open issue in scope at most once per run (`triaged` set) without pausing for
   approval on clear calls. Keep ambiguous reports in `needs-info`, product or
   contract calls in `ready-for-human`, and already-fixed or out-of-scope
   issues closed as `wontfix`.
3. **Restrict implementation to exclusive, ready bugs.** Process only open
   issues carrying `bug` as their sole category role and `ready-for-agent` as
   their sole state role (per `docs/agents/triage-labels.md` when present).
   Flag conflicting category or state labels without implementing them. Never
   implement `enhancement`, `needs-triage`, `needs-info`, `ready-for-human`, or
   `wontfix` issues during a bug sweep.
4. **Prevent re-selection loops and track dependencies.** Record every
   diagnosed or failed issue in `attempted` so an unchanged blocker is never
   retried in the same run. Skip dependency-blocked bugs and re-check them only
   after another landed issue closes a blocker.
5. **Isolate each issue and stop on failed integration.** Restore a clean
   working tree after any reclassified or blocked attempt before selecting the
   next issue. If [`/land-the-plane`](../land-the-plane/SKILL.md) reports
   `Integrated with failure`, stop immediately and preserve evidence. Never
   close an issue as fixed unless its fix landed and verified through
   [`/land-the-plane`](../land-the-plane/SKILL.md).
6. **Report every outcome.** List triage decisions, landed issues with PR or
   commit links, reclassified issues, label conflicts, and blocked or unlanded
   issues with exact reasons.

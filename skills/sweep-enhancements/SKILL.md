---
name: sweep-enhancements
description: Triage open issues independently, then implement and land ready-for-agent enhancements.
argument-hint: "[owner/repo or path]"
disable-model-invocation: true
---

# Sweep Enhancements

Triage open issues in a target repository independently, verify readiness on
each eligible enhancement, and implement and land ready-for-agent enhancements.

Requires `mattpocock/skills` (`/triage`, `/implement` or `/tdd` +
`/code-review`) and [`/land-the-plane`](../land-the-plane/SKILL.md).

```text
repo = user-specified repo, else current git repo, else ask

for open issues in {repo}
  /triage {issue} -> decide independently
end

for open unblocked enhancement + ready-for-agent issues in {repo}
  verify brief & scope -> /implement (or /tdd + /code-review) -> /land-the-plane
end
```

## Workflow states

Start in `Resolve`. Track the resolved repository, `triaged` set (open issues
processed this run), eligible enhancement queue with dependency order,
`attempted` set (issues already implemented, reclassified, or failed this run),
blocked candidates, per-issue outcomes (landed, reclassified, conflicted, or
blocked), and skipped non-enhancement or non-ready issues.

| State | Event and guard | Next state / action |
| --- | --- | --- |
| `Resolve` | Target repository is specified or inferred from the current git repository, and access to the repository and issue tracker is verified. | `Triage`. Record the repository and read its issue-tracker, triage-label, glossary, and ADR config. |
| `Resolve` | No repository is specified and the working directory is not a git repository. | `Waiting`. Ask which repository to sweep and wait for the answer. |
| `Resolve` | Target repository or issue tracker is inaccessible. | `Stopped`. Report the access failure without changing issues or code. |
| `Triage` | Open issues in scope have not yet been evaluated in this run's `triaged` set. | Stay in `Triage`. Run `/triage` independently on the next unvisited open issue (including external PRs only when the repo config marks PRs as a triage surface), add it to `triaged`, and record the outcome. |
| `Triage` | Every open issue in scope is in `triaged` and at least one open issue carries `enhancement` and `ready-for-agent` roles (exclusively or with conflicting extra roles). | `Select`. Build the candidate enhancement queue using the repo's triage-label mapping and dependency order, including label-conflicting candidates so `Select` flags them. |
| `Triage` | Every open issue in scope is in `triaged` and no open issue carries `enhancement` and `ready-for-agent` roles. | `Complete`. Report the triage outcomes and empty enhancement queue. |
| `Select` | Repository base branch or working tree cannot be prepared cleanly. | `Stopped`. Report the baseline blocker without modifying other issues. |
| `Select` | Next unattempted candidate has conflicting category or state roles (such as both `bug` and `enhancement`, or multiple state labels). | Stay in `Select`. Add it to `attempted`, flag the label conflict on the issue without implementing it, and continue. |
| `Select` | Next unattempted exclusive `enhancement` + `ready-for-agent` candidate is blocked by an open dependency or prerequisite issue (evaluated before brief readiness checks). | Stay in `Select`. Defer it as blocked without adding it to `attempted` so it can be re-evaluated if its blocker lands, and continue. |
| `Select` | Next unattempted, unblocked exclusive `enhancement` + `ready-for-agent` candidate is already implemented, contradicts an ADR, requires a human product or architecture decision, or has an incomplete agent brief (missing acceptance criteria, touched seams, or out-of-scope boundaries). | Stay in `Select`. Add it to `attempted`, reclassify to `wontfix`, `ready-for-human`, or `needs-info` with findings, and continue. |
| `Select` | Next unattempted, unblocked exclusive `enhancement` + `ready-for-agent` candidate passes all readiness checks and sits on a clean base checkout. | `Implement`. Add it to `attempted` and start `/implement` (or `/tdd` followed by `/code-review`) for that issue. |
| `Select` | No unattempted label-conflicting candidate remains, and no unattempted, unblocked exclusive `enhancement` + `ready-for-agent` candidate remains. | `Complete`. Report every triaged, landed, reclassified, conflicted, blocked, and unverified issue with its exact disposition (sweep completion never claims a blocked or unverified issue landed). |
| `Implement` | Acceptance criteria, negative and boundary tests, golden or regression checks where applicable, full verification suite, and `/code-review` pass within scope. | `Land`. Hand off to [`/land-the-plane`](../land-the-plane/SKILL.md). |
| `Implement` | Implementation uncovers an unresolved product or architecture decision, scope conflict, or missing specification. | `Select`. Reclassify to `ready-for-human` or `needs-info` with concrete findings, restore a clean working tree, and continue. |
| `Implement` | Implementation or review hits a hard blocker while the repository baseline stays intact. | `Select`. Leave the issue open with findings, restore a clean working tree, and continue. |
| `Land` | [`/land-the-plane`](../land-the-plane/SKILL.md) reaches `Complete` and the merged or synced result is verified. | `Select`. Record the landed issue, re-check whether closing it unblocked any dependency-blocked enhancement, and continue. |
| `Land` | [`/land-the-plane`](../land-the-plane/SKILL.md) ends in `Integrated with failure`. | `Stopped`. Preserve failure evidence, report the failed integration, and stop without touching remaining issues. |
| `Land` | [`/land-the-plane`](../land-the-plane/SKILL.md) ends in `Stopped` or `Unverified` and the repository baseline remains clean. | `Select`. Keep the issue open with landing findings and continue to the next eligible enhancement. |
| `Land` | [`/land-the-plane`](../land-the-plane/SKILL.md) ends in `Stopped` or `Unverified` and the repository baseline is broken or dirty. | `Stopped`. Report the baseline and landing failure without touching remaining issues. |

## Rules

1. **Resolve and verify access first.** Use the user-specified repository, else
   the current git repository. If neither exists, ask and stop in `Waiting`.
   Verify repository and issue-tracker access before entering `Triage`. Never
   guess a repository.
2. **Decide triage independently without forcing readiness.** Evaluate each
   open issue in scope at most once per run (`triaged` set) without pausing for
   approval on clear calls. Keep ambiguous requests in `needs-info`, product or
   architecture calls in `ready-for-human`, and already-implemented or
   out-of-scope issues closed as `wontfix`.
3. **Restrict implementation to exclusive, ready, unblocked enhancements.**
   Process only open issues carrying `enhancement` as their sole category role
   and `ready-for-agent` as their sole state role (per
   `docs/agents/triage-labels.md` when present). Flag conflicting category or
   state labels without implementing them. Respect native issue dependencies
   and explicit `Blocked by` links. Never implement `bug`, `needs-triage`,
   `needs-info`, `ready-for-human`, or `wontfix` issues during an enhancement
   sweep.
4. **Verify readiness before coding and prevent re-selection loops.** Rejection
   checks take precedence over implementation: confirm a complete agent brief
   (acceptance criteria, touched seams, and out-of-scope boundaries), check
   `GLOSSARY.md` and `docs/adr/` when present, and confirm the change is not
   already implemented. Never invent requirements to force an issue forward;
   reclassify it instead. Record every implemented, reclassified, or failed
   issue in `attempted` so unchanged candidates are never retried in the same
   run.
5. **Implement test-first within scope.** Delegate to `/implement`, or to `/tdd`
   followed by `/code-review` when `/implement` is unavailable. Cover both the
   new capability and negative or boundary cases, plus golden or regression
   checks where existing outputs or contracts must stay intact.
6. **Isolate each issue and stop on failed integration.** Restore a clean
   working tree after any reclassified or blocked attempt before selecting the
   next issue. If [`/land-the-plane`](../land-the-plane/SKILL.md) reports
   `Integrated with failure`, stop immediately and preserve evidence. Never
   close an issue as done unless its change landed and verified through
   [`/land-the-plane`](../land-the-plane/SKILL.md).
7. **Report every outcome.** List triage decisions, landed issues with PR or
   commit links, reclassified issues, label conflicts, and blocked or unlanded
   issues with exact reasons.

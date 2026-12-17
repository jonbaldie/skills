---
name: new-repository
description: Use when setting up a new repository from scratch or finishing the initial scaffold.
---

# Set up a new repository

Use this checklist within the requested scope. Read the user's brief, applicable
instructions and any scaffold first. Keep what already works. A small project
may need just one source file.

- **Layout.** Follow the language's conventions for packages, entry points and
  tests. Name modules after what they do. Keep code that changes together behind
  a small interface that callers and tests can both use. Add a directory or
  layer only when it has a job. Keep session notes and one-off scripts outside
  the repository.
- **Coding preferences.** Put the user's durable coding preferences in
  `CODING_STANDARDS.md` at the root. Draw from their instructions and standards
  they've adopted. If none are known, ask which standards to follow or whether
  to choose idiomatic defaults. Call delegated choices project conventions.
  Point to formatter and linter settings for rules they enforce.
- **Agent entry point.** In a short root `AGENTS.md`, link to
  `CODING_STANDARDS.md` and say when to read it: before changing code.
  Keep only shared instructions here. Put specialized guidance beside the
  code it governs and link to it by task.
- **Human introduction.** Use [`/writing-readmes`](../writing-readmes/SKILL.md)
  for `README.md`. Write for someone arriving without the conversation: what
  problem does this solve for them, and what can they try or decide first?
  Keep the implementation handoff in your reply. If the linked skill is missing,
  look for an installed copy and flag any missing dependency.

## Check the result

Review the diff and untracked files. Each addition should earn its place beyond
this session. Replace snapshots with the source or command that answers the
question. For example, show how to run the tests rather than how many pass today.

Start at `AGENTS.md` with a plausible change. Follow the links and locate the
applicable rule, the code to change and the check that would catch a mistake.
Fix missing pointers, run the relevant checks and report any gaps.

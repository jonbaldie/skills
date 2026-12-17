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
  Include a rule only if it changes how someone implements or checks code.
  For automated rules, point to the config that enforces them.
- **Agent entry point.** Make root `AGENTS.md` a short set of task pointers.
  Start with `Before changing code, read [the coding standards](CODING_STANDARDS.md).`
  Keep the rules themselves in the linked file. Put specialized guidance beside
  the code it governs. Add a pointer only when an agent needs help finding it.
- **Human introduction.** Use [`/writing-readmes`](../writing-readmes/SKILL.md)
  for `README.md`. Write for someone arriving without the conversation: what
  problem does this solve for them, and what can they try or decide first?
  Keep the implementation handoff in your reply. If the linked skill is missing,
  look for an installed copy and flag any missing dependency.

## Check the result

Review the diff and untracked files. Keep only what serves a lasting purpose.
Give each fact one home. For each line of guidance, ask: would an ordinary file
move, tool change or test run make it false? Cut file inventories, reports of
missing tools and test counts. Point to the source or command instead.

Start at `AGENTS.md` with a plausible change. Follow the links and locate the
applicable rule, the code to change and the check that would catch a mistake.
Fix missing pointers, run the relevant checks and report any gaps.

---
name: writing-readmes
description: Write or revise a README.md for a project, package, or directory named by the user or clear from the conversation.
---

# Write a README

## Choose the reader and the task

Use the user's explicit target first. Otherwise infer it from the conversation
and check it against the workspace. If the target is still ambiguous, ask one
focused question before editing.

Read any existing README and local instructions. Identify who comes here, what
they need to decide, and the first useful thing they want to do. Check that path
against the project's entry points, manifests, examples, and tests. Distinguish
what ships today from what only works in a checkout.

## Write `README.md` in the target directory

Open with what the project does for that reader. Show the result early enough
that they can decide whether to keep reading. Mention a constraint up front if
it rules the project in or out.

Pick an example that shows why someone would use this project. Adapt the
pattern to the reader:

- For a library, pair a small input with its return value. `pretty-bytes` shows
  `1337` becoming `1.34 kB` before explaining any options.
- For a CLI, start with a task. `fd` finds a half-remembered filename, shows the
  matching path, then explains where it searched.
- For a visual tool, show what changes. Rich puts a demo command right after
  installation so readers can check their own terminal.
- For a collection, help readers choose an entry and follow a working link to
  it. A useful first step can be a decision rather than a command.

Give one complete route to that result. Put prerequisites, the starting
directory, and any warnings before the steps that need them. Separate copyable
commands from output. Supply the sample input or say where to get it.

Let the reader's next questions decide what follows. Point to `--help` or a
reference guide instead of duplicating every option. On revisions, keep useful
project-specific details, notices, and working links intact.

## Edit for plain English

Apply ISO 24495-1 and plainlanguage.gov flexibly. Can the intended reader find,
understand, and use what they need?

- Use headings readers would scan for. Put the answer first.
- Address the reader as "you" where natural. Prefer familiar words, active
  verbs, and short paragraphs. Keep a condition with the action it changes.
- Replace praise with specifics. Instead of "powerful search", say what a
  search includes and what it skips.
- Keep precise technical terms and exact identifiers. Explain unfamiliar terms
  at first use. Let clarity and the project's voice outweigh a readability score.

## Check the reader's path

Follow the saved README from its stated starting point. Run safe examples in
isolation and compare the result with what the reader was promised. Check local
links, anchors, and assets relative to the README. Fix gaps and stale claims
within the requested scope. When a step needs unavailable access or would
change a live system, check it against source and report what you couldn't run
in your reply.

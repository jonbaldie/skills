---
name: writing-readmes
description: Use whenever writing or editing README.md files, model cards, or other front-facing repository documentation.
---

# Write for someone new to the project

## Choose the reader and the task

Use the user's explicit target first. Otherwise infer it from the conversation
and check it against the workspace. Default to `README.md` in the target
directory. For other documents, follow the project's naming and location
conventions. If the target is still ambiguous, ask one focused question before
editing.

Read any existing document and local instructions. Identify who comes here and
what they need to decide or do. Check claims against the relevant release,
source, examples, tests, or evaluation reports. Distinguish what ships today
from what only works in a checkout.

## Write the document

Open with what the project does for that reader. Show the result early enough
that they can decide whether to keep reading. Mention a constraint up front if
it rules the project in or out.

Choose a pattern that fits the reader's task:

- For a library, pair a small input with its return value. `pretty-bytes` shows
  `1337` becoming `1.34 kB` before explaining any options.
- For a CLI, start with a task. `fd` finds a half-remembered filename, shows the
  matching path, then explains where it searched.
- For a visual tool, show what changes. Rich puts a demo command right after
  installation so readers can check their own terminal.
- For a collection, help readers choose an entry and link directly to it.
- For a model card, help readers judge fit. Describe intended uses, limitations,
  and risks. Tie evaluation results to the model version, dataset, and test
  conditions. Preserve required metadata and distinguish untested uses from
  known failures.

If the reader needs to perform a task, give one complete route to the result.
Put prerequisites, the starting directory, and warnings before the steps that
need them. Separate copyable commands from output. Supply the sample input or
say where to get it. For a decision, show the evidence and its limits instead
of adding a quickstart.

Let the reader's next questions decide what follows. Point to `--help` or a
reference guide instead of duplicating every option. On revisions, keep useful
project-specific details, notices, and working links intact.

## Write for the reader, not the repository

- Prefer durable facts. Link to the maintained support matrix or package index
  instead of copying a list that changes with every release.
- Keep a number when it helps readers decide, act, or interpret a result.
  A minimum runtime version can matter. A count of passing tests rarely does.
- Give features space according to their importance to readers, regardless of
  when they shipped. Leave implementation history to the changelog.
- Keep caveats that change a reader's decision or next step. Put each beside
  the choice it affects. Retain required disclosures and safety warnings.
- Simplify the explanation, not the facts. Preserve distinctions that affect
  meaning, such as "runs locally" versus "works offline".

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

Reread the saved document without relying on the conversation or recent work.
What would a newcomer still need to know? What can they safely skip? Fill the
gaps and cut distractions within the requested scope.

Trace claims that affect the decision to their sources. Run safe examples in
isolation from the stated starting point. Compare the results with what the
reader was promised. Check local links, anchors, and assets relative to the
document. When a step needs unavailable access or would change a live system,
check it against source and report what you couldn't run in your reply.

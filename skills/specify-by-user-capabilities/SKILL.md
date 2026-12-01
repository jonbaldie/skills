---
name: specify-by-user-capabilities
description: Co-author a plain-language capability specification that gives implementers concrete, verifiable user capabilities to build toward and test.
argument-hint: "[feature, change, or problem]"
disable-model-invocation: true
---

# Specify by User Capabilities

Co-author a plain-language **Capability specification** capturing the concrete,
verifiable **User capabilities** that must exist once a piece of work is
implemented. Giving an implementer real capabilities and their intended use
provides a clear target to build toward and test, rather than bare instructions
disconnected from how the software will be used.

This is a specification skill only. Stop once the approved specification is
delivered; implementation begins only on a separate request.

## Pass states

Start in `Gather context`. Track the subject, grounded repo facts,
preservation-only mode (if chosen), named actors, supported interfaces,
candidate capabilities, return state for `Await answers`, and for the current
shown draft, content approval and delivery choice. Check the two `Any active
state` rows first, in order, before any state-specific row. In `Await
approval`, when no revision applies, update both fields from the current reply
before checking the rows below: (1) record any explicit content approval, and
(2) update delivery choice by clearing it if the reply contains conflicting
delivery instructions, or replacing it with any unambiguous delivery choice in
the reply.

| State | Event and guard | Next state / action |
| --- | --- | --- |
| Any active state | The user asks to stop or cancel the pass. | `Stopped`. Close briefly without writing a specification. |
| Any active state | Scope, actors, interfaces, or hard constraints change. | Return to `Gather context` if the change calls for new repository facts, otherwise `Elicit capabilities`; clear content approval and delivery choice, and reset preservation-only mode if scope changed. |
| `Gather context` | No subject or readable starting point exists. | `Await input`. Ask what feature, change, or problem to specify and wait. |
| `Await input` | The user replies. | `Gather context`. |
| `Gather context` | A readable subject exists and available repository facts are grounded (open scope or interface choices pass to elicitation). | `Elicit capabilities`. |
| `Elicit capabilities` | The request is confirmed to add or change no user capabilities (such as a pure refactor, build-only maintenance, or visual-only tweak), and preservation-only mode has not been chosen. | `Await answers`. Explain this and ask whether to stop or write a preservation-only specification. |
| `Elicit capabilities` | Not paused by the capability-neutral gate above, and either capability impact is still unclear, or actors, supported interfaces, intended uses, or candidate capabilities are not yet settled, or unresolved material ambiguities or solution-first framing remain. | `Await answers`. Grill the user with one focused batch of questions and recommendations, then wait. |
| `Await answers` | The user replies (including partial answers or choosing preservation-only mode). | Record the answers and return to the state that asked (`Elicit capabilities` or `Shape & verify`). |
| `Elicit capabilities` | Capability impact is confirmed (user capabilities change, or preservation-only mode is chosen for a capability-neutral change); actors, supported interfaces, intended uses, and candidate capabilities are settled with no unresolved material ambiguity or solution-first framing. | `Shape & verify`. |
| `Shape & verify` | A capability fails the quality bar or the draft is not yet self-contained, and grounded facts are enough to fix it. | Stay in `Shape & verify`. Revise the draft from grounded facts and recheck. |
| `Shape & verify` | A capability fails the quality bar or the draft is not yet self-contained, and user input is needed to resolve it. | `Await answers`. Ask the focused follow-up questions and wait. |
| `Shape & verify` | Every capability passes the quality bar and the draft is self-contained. | `Await approval`. Show the complete specification in chat and ask for approval and whether to save it. |
| `Await approval` | The user requests content revisions (with or without mentioning approval or a path). | Clear content approval and delivery choice, return to the earliest affected state, and show the revised specification before seeking approval again. |
| `Await approval` | No revisions apply, the current shown specification has explicit content approval, and the updated delivery choice is chat-only. | `Specification complete`. Stop here. |
| `Await approval` | No revisions apply, the current shown specification has explicit content approval, and the updated delivery choice confirms an exact destination path. | Write the approved file. If the write succeeds, enter `Specification complete` and stop; if it fails, stay in `Await approval` and report the error. |
| `Await approval` | No revisions apply, and neither completion guard above is met (content approval is missing, delivery choice is undecided or cleared by conflict, or a save path is unconfirmed). | Stay in `Await approval` and ask to resolve what is missing or conflicting. |

`Specification complete` and `Stopped` end this pass.

## 1. Gather context

Read the prompt, any referenced files or links, and the repository itself before
asking questions. When working inside a codebase, check `GLOSSARY.md`,
`GLOSSARY-MAP.md`, `docs/adr/`, existing documentation, and the supported
interfaces in source. Look up repository facts yourself rather than asking the
user for information you can read.

Establish whether this is greenfield work or a change to an existing system.
Complete this step when a readable subject exists and available repository facts
are grounded; leave open scope or interface choices for step 2.

## 2. Elicit capabilities

Establish the named **Actors** (such as end user, operator, API caller, or
library consumer; always use a specific role), the supported interfaces, the
intended uses, and the candidate **User capabilities**.

When the user arrives with **solution-first framing** (endpoints, tables,
caches, internal modules), invert it by asking what an actor will be able to do
or observe differently once it exists. Keep genuine hard constraints or explicit
out-of-scope boundaries brief and factual rather than disguising them as
capabilities.

When changing an existing system, identify any critical **Preserved
capabilities** that must continue working. If the request is confirmed to add
or change no user capabilities (such as a pure refactor, build-only
maintenance, or visual-only tweak), pause and ask whether to stop or write a
preservation-only specification; once preservation-only mode is chosen, elicit
the preserved capabilities normally.

**Grill the user** in focused rounds until no material ambiguity remains: batch
open decisions with concrete recommendations worded so a short reply accepts
them. Scale the interview to the work; a single-capability bug fix needs one
quick check, not several rounds of ceremony.

Complete this step when actors, supported interfaces, intended uses, and
candidate capabilities are settled with no unresolved material ambiguity or
solution-first framing.

## 3. Shape and verify the specification

Write a plain, uncomplicated, self-contained Markdown artifact with strictly two
parts:

1. `# <Title>` followed by a brief plain intro paragraph stating what this work
   is for, who uses it, and through what interface. Fold any genuine hard
   constraint or explicit out-of-scope call into a brief sentence here (or into
   the relevant capability) rather than adding extra sections.
2. `## User capabilities`, the core of the document, with each capability as its
   own flat, standalone `### <Capability>` subsection written in brief, plain,
   concrete prose rather than a rigid labelled template.

When changing an existing system, include critical preserved capabilities
directly as `###` subsections noted as existing behavior to keep intact.

Contrast solution-first instructions with a concrete capability:

- Solution-first: *"Add a `/invoices/export` endpoint that streams UTF-8 CSV rows from Postgres."*
- Capability:

```md
### Export paid invoices for a date range

An accountant can pick a start and end date and download a CSV of all paid
invoices in that range so they can import them into their accounting software.

The CSV includes only paid invoices (not unpaid or voided ones) with invoice
number, client, date paid, and amount. Non-accountants cannot export, and an
inverted date range is rejected with a clear message. Verify by exporting a
range containing both paid and unpaid invoices as an accountant and checking
that the file lists only the paid ones with matching totals.
```

Check every capability subsection against four rules before presenting the
draft:

1. **Plain and actor-facing**: understandable by a layman in that actor's
   domain, free of internal implementation mechanics.
2. **Intended use explicit**: states who can do what and why (to what end).
3. **Independently verifiable**: names the observable outcome, any important
   starting conditions or limits, and a concrete check through the supported
   interface.
4. **Right-sized**: captures one concrete capability; split multi-goal umbrellas
   into separate subsections.

A draft is self-contained when a fresh coding agent or human implementer can
build and test every capability from the artifact alone, without this
conversation.

## 4. Review and deliver

Follow the `Await approval` transitions in the state table before writing or
completing the pass. When saving without a user-supplied path, match an
existing specification directory in the target repository (such as
`docs/specs/` or `specs/`); otherwise suggest `docs/specs/<slug>.md` and wait
for confirmation.

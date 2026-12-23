# Skills

A small, curated subset of my coding agent skills.

## Prerequisite

Some skills extend the engineering workflow from
[`mattpocock/skills`](https://github.com/mattpocock/skills) and hand off to its
skills, such as `/diagnosing-bugs`. Install that collection for the full flow.

## Install

These instructions require Bash, Git, curl, and network access on macOS, Linux,
or WSL. **No Node.js or npm.**

### One-line global install

```bash
curl -fsSL https://raw.githubusercontent.com/jonbaldie/skills/main/install.sh | bash
```

Installs this collection into your user skill directories and asks before also
installing the `mattpocock/skills` prerequisite set. With no terminal to ask,
it skips the prerequisite; pass `--with-prereqs` to install it. Pass flags after
`bash -s --`:

Once installed successfully, use `/sync-jonbaldie-skills` to update them.
The skill installs both collections into the requested project's
`.agents/skills` directory first, then asks whether to copy them into another
agent's skill directory (such as Claude Code's or Gemini CLI's) or any other
skill directory.

```bash
curl -fsSL https://raw.githubusercontent.com/jonbaldie/skills/main/install.sh | bash -s -- --agent codex --with-prereqs
```

### Cursor plugin

This repository is also a Cursor plugin marketplace
(`.cursor-plugin/marketplace.json`) with a single `jonbaldie-skills` plugin.
Add `https://github.com/jonbaldie/skills` as a plugin marketplace in Cursor, then
install `jonbaldie-skills`. The plugin ships every skill under `skills/<name>/`;
skills under `skills/in-progress/` and `skills/deprecated/` are left out. It does
not install `mattpocock/skills`.

### Cursor skill sync

`install.sh --global --agent cursor` installs into `~/.agents/skills`, not
`~/.cursor/skills`. Cursor's **Sync Skills for Cloud Agents** setting syncs only
`~/.cursor/skills`, and once enabled it effectively removes those skills from
this disk. Copy each skill into `~/.cursor/skills` as a real directory; never
symlink `~/.cursor/skills` or its entries to `~/.agents/skills`. Cursor does not
surface this.

### Just ask your agent

These steps look like a lot? Paste this into your agent:

```text
Install jonbaldie/skills for me. It needs mattpocock/skills, so install that
too. First ask: this project, or my user (global)? Use the same scope and agent
for both.
```

<details>
<summary><strong>Manual install</strong></summary>

### Globally with the installer

Clone this repository and pass `--global` so the skills are available across
projects:

```bash
git clone https://github.com/jonbaldie/skills.git jonbaldie-skills
cd jonbaldie-skills
agent=codex # Or claude-code, opencode, pi, cursor, or gemini
./install.sh --global --agent "${agent}" --yes
```

### In one project with the installer

Run the cloned installer while the project is the working directory:

```bash
cd "/path/to/your-project"
git clone https://github.com/jonbaldie/skills.git ../jonbaldie-skills
agent=codex # Or claude-code, opencode, pi, cursor, or gemini
../jonbaldie-skills/install.sh --agent "${agent}" --yes
```

The installer asks before installing the full `mattpocock/skills` prerequisite
set. Any options, including agent selection, apply to both collections.
If the collection is already cloned, skip the `git clone` command and rerun
`install.sh` from the documented working directory.

### In one project manually

Run from the project that will use the skills. Clones this repo to a temp dir and
installs both collections into the current project:

```bash
agent=codex # Or claude-code, opencode, pi, cursor, or gemini
repo="$(mktemp -d)/jonbaldie-skills"
git clone --depth 1 https://github.com/jonbaldie/skills.git "${repo}"
printf 'y\n' | "${repo}/install.sh" --agent "${agent}" --yes
```

### Globally manually

```bash
agent=codex # Or claude-code, opencode, pi, cursor, or gemini
curl -fsSL https://raw.githubusercontent.com/jonbaldie/skills/main/install.sh | bash -s -- --global --agent "${agent}" --with-prereqs
```

Skills that hand off to the `mattpocock/skills` workflow need it installed for
the same scope and harness.

Skill names below use the `/skill-name` form. In Codex, use `$skill-name`
instead.

</details>

## Test

Run every shell and Python test suite with one command:

```bash
tests/run-all.sh
```

The runner skips `install-ship-spec.sh` with a warning when Docker or
`sandbox-exec` is unavailable. Set `RUN_ALL_SKIP` to a comma-separated list of
suite names to skip a suite explicitly.

## Skills

### I want to set up a new repository

[`new-repository`](./skills/new-repository/SKILL.md) helps you choose a layout
that fits the language, record your coding preferences in `CODING_STANDARDS.md`,
and give people and agents separate starting points: `README.md` and `AGENTS.md`.

```text
/new-repository Set up a Go library for parsing invoices. I prefer table-driven tests.
```

If you install selected skills, include both `--skill new-repository` and
`--skill writing-readmes` for the README step.

---

### I want to write a README or model card

[`writing-readmes`](./skills/writing-readmes/SKILL.md) writes or edits READMEs,
model cards, and other front-facing repository docs in plain English. It helps
readers try a project or decide whether it fits their needs.
[How we chose the README examples](docs/research/writing-readmes.md).

```text
/writing-readmes
/writing-readmes packages/cli
/writing-readmes Update the limitations in MODEL_CARD.md
```

Name a target or use the one already under discussion.

---

### I want replies in plain English

Use [`/plain-english`](./skills/plain-english/SKILL.md) once. The agent replies
in plain English for the rest of the conversation or until you ask it to stop.

---

### I want to understand how something works and why it helps

[`worked-example`](./skills/worked-example/SKILL.md) traces a concrete example
step by step, showing what changes and what is retained. It compares the same
example with a simple baseline to make the benefit visible.

```text
/worked-example Coverage-guided property-based testing
```

---

### I want options and a recommendation

[`options`](./skills/options/SKILL.md) summarises the situation, gives 2–3 choices,
then recommends one. The whole response stays under 240 words.

```text
/options
```

---

### I ran out of Claude usage and need to continue!

**The problem.** Usage limits, crashes, and closed terminals interrupt agent work
mid-change, leaving its useful context stranded in a transcript. Starting over
wastes completed work. An informal handoff loses the thread: what was in flight,
which files mattered, and what needed to happen next.

**The fix.** Resume skills extract a brief from the interrupted session
transcript, ground it against the live workspace, and continue the work, not
report on it.

| Skill | Harness |
| --- | --- |
| [`resume-from-agent`](./skills/resume-from-agent/SKILL.md) | **Any known agent** (cross-agent discovery) |
| [`resume-from-agy`](./skills/resume-from-agy/SKILL.md) | Antigravity (`agy`) |
| [`resume-from-claude`](./skills/resume-from-claude/SKILL.md) | Claude Code |
| [`resume-from-pi`](./skills/resume-from-pi/SKILL.md) | Pi |
| [`resume-from-codex`](./skills/resume-from-codex/SKILL.md) | Codex CLI |
| [`resume-from-opencode`](./skills/resume-from-opencode/SKILL.md) | OpenCode |

Prefer `/resume-from-agent` when you don't know which harness ran last. It ranks
sessions for the current directory across Hermes, Dirac, Goose, Cursor, Gemini
CLI, Antigravity/agy, Claude, Pi, Codex, and OpenCode. Use a per-harness skill
when you already know which agent died.

With no argument, each skill uses the latest session for the current directory.
Pass an id (or agent name for the generic skill) when you need a specific one:

```text
# Any agent: latest for $PWD, or pin agent / id
/resume-from-agent
/resume-from-agent hermes
/resume-from-agent goose 20251016_150658

# Antigravity (agy): optional full/partial UUID or title
/resume-from-agy
/resume-from-agy dce83fa8
/resume-from-agy "Sweep Bugs"

# Claude Code: optional full session UUID
/resume-from-claude
/resume-from-claude 5d4a2d3b-121a-435a-beb0-2ec0d54dc859

# Pi: optional full or partial session UUID
/resume-from-pi
/resume-from-pi 019fd33e-ae16

# Codex: optional full/partial session UUID or thread name
/resume-from-codex
/resume-from-codex 019fb9a9-4c3f
/resume-from-codex "fix auth middleware"

# OpenCode: optional full/partial ses_ id, slug, or title
/resume-from-opencode
/resume-from-opencode ses_02cd32efbffeNwXYERC4uDu7OD
/resume-from-opencode clever-canyon
/resume-from-opencode "Resume Claude session skill"
```

---

### I have a pull request I need to pick up

**The problem.** The work already lives on a pull or merge request: review
threads, failing checks, a draft, a branch an earlier agent (or a teammate)
left mid-change. Opening a fresh session without that thread loses the goal,
the files, and the next action.

**The fix.** [`resume-from-pr`](./skills/resume-from-pr/SKILL.md) extracts a
brief from the PR/MR on any git host, grounds it against the live workspace,
and continues the work, not report on it.

```text
/resume-from-pr https://github.com/owner/repository/pull/42
/resume-from-pr https://gitlab.com/group/project/-/merge_requests/7
/resume-from-pr https://bitbucket.org/owner/repository/pull-requests/3
/resume-from-pr https://codeberg.org/owner/repository/pulls/9
/resume-from-pr 42
```

Pass a URL from GitHub, GitLab, Bitbucket, Gitea/Forgejo, Azure DevOps, or
another host. A number uses the current repository. No argument uses the open
PR/MR for the current branch.

---

### I want to finish the current task and land it

[`land-the-plane`](./skills/land-the-plane/SKILL.md) finishes the assigned
task, verifies the integration candidate, merges it into the default branch,
and syncs the local and remote branches. It uses `ship-pr` when the repository
uses pull requests.

```text
/land-the-plane
```

When using the installer's `--skill` filter, select both `land-the-plane` and
`ship-pr` to make the PR workflow available.

---

### I want to triage open issues and land ready bugs

[`sweep-bugs`](./skills/sweep-bugs/SKILL.md) triages open issues in a target
repository independently with `/triage`, then diagnoses and lands each
unblocked, exclusive `bug` + `ready-for-agent` issue through `/diagnosing-bugs`
and `/land-the-plane`.

```text
/sweep-bugs
/sweep-bugs owner/repo
```

---

### I want to triage open issues and land ready enhancements

[`sweep-enhancements`](./skills/sweep-enhancements/SKILL.md) triages open
issues in a target repository independently with `/triage`, verifies each
unblocked, exclusive `enhancement` + `ready-for-agent` issue has an actionable
brief, and implements and lands it through `/implement` (or `/tdd` +
`/code-review`) and `/land-the-plane`.

```text
/sweep-enhancements
/sweep-enhancements owner/repo
```

---

### I finished the work: ship it through a PR

**The problem.** Finished work may still be only a local branch. The last mile
is easy to half-do: forget to open the PR, merge the wrong head, or stop at the
merge queue instead of the target branch.

**The fix.** [`ship-pr`](./skills/ship-pr/SKILL.md) creates or reuses the PR for
the current branch, waits for required checks on its exact head, merges it onto
the target branch, closes linked issues, and verifies the remote result.

```text
/ship-pr
/ship-pr 42
/ship-pr https://github.com/owner/repository/pull/42
```

---

### I have changes on a fork that belong upstream

**The problem.** A fork branch can carry extra merges, setup commits, or other
fork-only history. Opening it upstream as-is either creates a duplicate PR or
asks maintainers to review changes that were never meant for them.

**The fix.** [`promote-fork-pr-upstream`](./skills/promote-fork-pr-upstream/SKILL.md)
finds the real upstream repository and any existing PR, audits the fork head,
rebuilds contaminated history from the upstream base, and creates or updates
one clean upstream PR.

```text
/promote-fork-pr-upstream https://github.com/fork-owner/repository/pull/42
```

---

### I need an accurate summary of a massive amount of text

**The problem.** Long documents, transcripts, and articles can be too large for
one summarisation pass. Ad hoc chunking risks omitting sections, losing their
order, or applying the requested focus inconsistently, leaving a final summary
that does not faithfully cover the whole source.

**The fix.** [`to-summary`](./skills/to-summary/SKILL.md) reduces one source
through successive layers (chunk, summarise, repeat) until a final pass fits,
then writes the summary you asked for.

```text
/to-summary /path/to/large-source.txt
```

Accepts a file, URL, or pasted text. Optional focus, audience, format, or length.

---

### I need an LLM to improve an important spec without changing what it means

**The problem.** You have an important specification and want an LLM's help
turning it into a clean, implementable design. A fluent rewrite can quietly
change behavior, drop an edge case, or smuggle in an assumption, and still sound
completely convincing. With correctness at stake, "looks reasonable" is not
enough.

**The fix.** [`bmf`](./skills/bmf/SKILL.md) uses the Bird–Meertens formalism, a
calculational method for deriving programs from specifications. It starts from
the obviously correct version and changes one thing at a time, showing why each
step preserves the meaning you care about. You get the practical design first,
followed by an audit trail of every transformation, assumption, and unresolved
obligation, written for developers, not mathematicians.

```text
/bmf
/bmf path/to/spec.md
```

Pass an idea or specification, or invoke it without an argument to use the
accepted conversation so far. In Codex, use `$bmf`.

---

### I need to know whether my tests observe production behavior

**The problem.** A passing test can assert values made entirely by fixtures,
mocks, helpers, or the test itself. The test is green, but its result may say
nothing about the production system.

**The fix.** [`deintrovert-tests`](./skills/deintrovert-tests/SKILL.md) traces
every assertion back to its source, classifies its evidence, and highlights
tests whose results never reach the system under test.

Credit: [`unclebob/deintroverter4clj`](https://github.com/unclebob/deintroverter4clj?utm_source=chatgpt.com).

---

### I need to know whether my tests catch faults

[`mutation-testing`](./skills/mutation-testing/SKILL.md) manually introduces small
faults, runs the existing checks, and restores the code after each experiment.
It reports observed kills, survivors, and inconclusive results with concrete test
recommendations. An optional tool index starts with Quality Gates' Go, Rust, and
Haskell runners, then covers other ecosystems.

```text
/mutation-testing
/mutation-testing Focus on validation and retries in src/payments
```

Uses the codebase supplied by your instruction or conversation, falling back to
the current repository. [Audit and rationale](docs/research/mutation-testing-audit.md).

---

### I want to find real bugs before my users do

**The problem.** Agents wrote the code. TDD says the behavior you anticipated
works, so you are reasonably confident, but you will not really know until
people use it. Their time is the expensive part. Before asking humans to test
the software, you want automation to explore beyond the examples you thought
to write and find as many of the remaining bugs as it can.

**The fix.** [`finding-bugs`](./skills/finding-bugs/SKILL.md) gives the code an
automated shakedown before it reaches human testers. It checks invariants over
SUT observations, drives generated and mutated inputs through the actual system
under test, and grows a corpus from coverage until saturation. Every
counterexample is diagnosed and kept only when it is tightly reproducible.

You enter human testing with fewer avoidable defects and a clear account of
what coverage-guided testing found.

```text
/finding-bugs
```

---

### I want to know which user journeys account for most activity

[`user-journeys`](./skills/user-journeys/SKILL.md) identifies the ranked,
end-to-end journeys accounting for 95% of an app or system's activity. It uses
usage evidence when available; otherwise it returns an explicit coverage
hypothesis rather than invented percentages. Each journey includes its actor,
starting state, actions, and observable outcome, with the long tail left visible.

```text
/user-journeys
/user-journeys path/to/app
```

---

### I want an agent to actually use my software

**The problem.** Individual operations can work while a complete user journey
fails. You want an agent to attempt real tasks through the interface and check
whether the intended outcomes actually happen.

**The fix.** [`exploratory-testing`](./skills/exploratory-testing/SKILL.md) drives
a few user-critical journeys, follows unexpected behaviour, and records
reproducible bugs with evidence. It reports what was explored and what remains
unexplored, leaving product fixes for a subsequent task.

```text
/exploratory-testing
/exploratory-testing Try implementing a small feature through the TUI
```

In **customer-promise mode**, the customer's expectations are the test oracle:
it extracts verifiable promises from the pricing page, documentation, onboarding,
and product UI; tests each against the actual experience through the same
journeys and candidate lifecycle; and reports a promise → observed behaviour
→ evidence → discrepancy matrix. Paid-tier access, quotas, cancellation,
data export, and renewal states get an explicit matrix row or a "no such
promise found" entry.

```text
/exploratory-testing Check it against its pricing page and docs
```

Pass notes: [2026-09-26 skills](docs/exploratory-testing/2026-09-26-skills.md),
[2026-10-03 resume skills](docs/exploratory-testing/2026-10-03-resume-skills.md),
[2026-10-10 PR hosts and install](docs/exploratory-testing/2026-10-10-pr-hosts-and-install.md),
[2026-10-17 install, sync, and custom copies](docs/exploratory-testing/2026-10-17-install-sync-copy.md),
[2026-10-24 standalone resume and workspace identity](docs/exploratory-testing/2026-10-24-resume-portability.md),
[2026-11-07 install, sync, and GitHub PR briefs](docs/exploratory-testing/2026-11-07-install-sync-pr.md),
[2026-12-05 install, sync, and resume](docs/exploratory-testing/2026-12-05-install-resume.md).

---

### I want to test that users cannot reach each other's data

**The problem.** Invalid-input fuzzing never proves that one customer cannot
read another's resources. A valid request from the wrong principal can still
succeed, and a hidden button is not enforcement.

**The fix.** [`access-boundary-testing`](./skills/access-boundary-testing/SKILL.md)
tests as different real users: it creates isolated accounts, tenants, roles,
and subscription states; tries other users' resource IDs, prohibited writes,
direct API calls bypassing the UI, and access after downgrade or expiry; and
classifies every discovered boundary as tested (a replayable failure was
found), blocked (the probe was denied, with a successful authorised control),
or untested (no usable probe or a failed control).

```text
/access-boundary-testing
```

---

### I want to know whether my system survives failures without corrupting state

**The problem.** Stateful testing generates sequences of operations under
healthy conditions, but production delivers timeouts, provider errors, and
crashes mid-write. A system can pass every healthy-condition sequence and
still double-charge customers or lose committed data under fault.

**The fix.** [`failure-recovery-testing`](./skills/failure-recovery-testing/SKILL.md)
deliberately injects timeouts, HTTP 429/500 errors, dropped connections,
duplicate webhook deliveries, restarts, and interrupted writes into a
disposable environment, then checks invariants after recovery: no duplicate
charges, no missing committed data, no permanently stuck operations, and
correct retry behaviour, verified through independent durable-state reads.

```text
/failure-recovery-testing
```

---

### I need to make slow code faster

**The problem.** Performance work can point at the wrong code or produce a
benchmark win that disappears in real use. A profiler only shows where time was
spent in one run, a benchmark is only as good as its workload, and some
algorithms fail only when their input gets large.

**The fix.** [`seeking-performance`](./skills/seeking-performance/SKILL.md)
audits every production subsystem, traces reachable bottlenecks, and ranks them
by time complexity. Its report includes reproducible runtime evidence, space
costs, remediation directions, and the expected Big-O improvement without
changing the code unless you also ask for fixes.

```text
/seeking-performance
```

---

### Agent-generated changes are overwhelming my CI

[`scale-test-impact-analysis`](./skills/scale-test-impact-analysis/SKILL.md)
instruments listener backlog and selection freshness, reproduces the bottleneck,
and implements a scalable result pipeline. It proves listener interchangeability
and horizontal scaling, then canaries and tunes within an approved budget.
Correctness and rollback checks preserve safe test selection; release-load gates
stay separate from longer-term growth planning.

```text
/scale-test-impact-analysis Assess our test-selection service
/scale-test-impact-analysis Implement the agreed redesign
```

---

### I want to make a slow user journey faster

[`hill-climbing`](./skills/hill-climbing/SKILL.md) turns one journey into a
measured optimization loop: establish a baseline, prove benchmark feedback
tracks latency, improve the code, verify the result, and protect the gain with
a regression ceiling. It keeps work within a budget and distinguishes local
benchmark wins from improvements verified with real users.

```text
/hill-climbing Feedback export for 25 minutes
```

---

### I want to find inputs that make my code slow

**The problem.** Ordinary benchmarks can miss expensive input shapes. You need
concrete inputs that expose hotspots and can be replayed to investigate them.

**The fix.** [`perffuzz`](./skills/perffuzz/SKILL.md) mutates inputs using
independent performance maxima, adapts instrumentation to the codebase, and
validates and reduces expensive witnesses. It preserves the harness, corpus,
measurements, and a report within a bounded search budget.

```text
/perffuzz
/perffuzz parser for 20 minutes
```

---

### I want to find where my service stops coping with load

**The problem.** Latency work optimises one journey and input-shape fuzzing
finds pathological cases, but neither says how much traffic the service can
carry before queues, saturation, or error rates cross a boundary.

**The fix.** [`load-capacity-testing`](./skills/load-capacity-testing/SKILL.md)
runs representative user journeys under increasing concurrency, bursts, and
sustained traffic, measuring p95/p99 latency, error rates, queues,
throughput, and resource saturation. It produces an independently
reproducible workload, a documented environment and resource budget, and a
measured boundary at which the service degrades or remains healthy.

```text
/load-capacity-testing
/load-capacity-testing Checkout for 30 minutes
```

---

### I need to find clean modular boundaries in a tangled codebase

**The problem.** Codebases grow tangled when domain capabilities couple directly
to UI, database, or transport details. Logic gets duplicated across frontends and
background jobs, callers reach through backdoors instead of stable interfaces,
and public APIs diverge from internal capabilities.

**The fix.** [`finding-seams`](./skills/finding-seams/SKILL.md) audits the
codebase for capability-oriented boundaries, deep modules, and architectural
backdoors. It produces a ranked list of incremental, in-process enhancements to
help UI and API consumers dogfood the same underlying capabilities.

```text
/finding-seams
```

---

### I want to specify what users will be able to do before building

**The problem.** Telling an implementer what to build without explaining how it
will be used invites guesswork, over-engineering, and tests that miss the real
goal.

**The fix.** [`specify-by-user-capabilities`](./skills/specify-by-user-capabilities/SKILL.md)
co-authors a plain-language specification whose core is the concrete,
verifiable user capabilities that must exist once the work is implemented. It
challenges solution-first framing, grills you in focused rounds to settle
ambiguities, and stops at the approved specification so an implementer or
tester has a clear target.

```text
/specify-by-user-capabilities
/specify-by-user-capabilities Export paid invoices as CSV
```

---

### I need to find what a spec hasn't thought of yet

**The problem.** Specs read as complete until someone starts building them. The
gaps only show up mid-implementation, when they are expensive.

**The fix.** [`walk-the-spec`](./skills/walk-the-spec/SKILL.md) walks the spec
one tiny step at a time from now to closed, as the implementer, to surface
unknown-unknowns before work starts.

```text
/walk-the-spec
```

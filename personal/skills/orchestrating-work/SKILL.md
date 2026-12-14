---
name: orchestrating-work
description: Use when choosing how to execute multi-step work — before dispatching subagents, splitting tasks in parallel, or committing to a long task or repeated loop — and at every phase boundary or loop iteration. Triggers include 编排, 任务总线, 进度, 自检, 注意力, subagent, parallel, delegate, split, poll, wait, long-running.
---

# Orchestrating Work

## Overview

Orchestration overhead is real work. Choose the execution machine by measuring the work against the
coordination it costs — not by which shape looks impressive.

**Core principle:** Coordination cost is bounded below by the number of writers times the shared
state they touch. Below that threshold, parallel delegation is strictly slower than doing it yourself.

**Violating the letter of these gates is violating their spirit.**

## The Gates

Every gate is a stop. Do not proceed until it passes.

### Gate 1 — Overhead
Before delegating anything, estimate the work in files and lines. **A task under roughly one file of
small edits gets done directly.** Delegation pays only when the work is large enough to amortize the
brief: fresh context, scope negotiation, verification, and reconciliation all cost more than a small
task takes to write.

### Gate 2 — Single writer
Before dispatching N agents in parallel, **write down every file each one will create or modify.**
If any file appears twice, or if a shared file must change for both, the split is invalid. Fix it one
of two ways:

- **Serialize** the slices that collide, or
- **Move ownership of the shared file to the coordinator**, who applies those changes once.

A split is not "parallel" because the tasks differ. It is parallel only if no writer overlaps.

### Gate 3 — Disjoint paths
Two agents never share a scratch directory, working copy, or output path. Give each its own path, or
serialize them. Shared mutable state is a collision, not a collaboration.

### Gate 4 — Bounded loops
Every poll, wait, or retry loop declares its bound **before** it starts, plus the action taken when
the bound is reached. The default exit action is: **interrupt the worker and finish the work
yourself.** Past the bound, waiting buys nothing.

### Gate 5 — Evidence
At each phase boundary, and on every pass through a long loop, produce state you actually computed
this turn — files on disk, `git status`, a test run, a rendered progress board. Never advance on your
own earlier narration or a worker's summary alone.

### Gate 6 — Claim
A worker's report is a claim, not a result. Before accepting it: read the commit's file list, run the
tests yourself, and open the artifact. Accept only what you reproduced.

## Required Self-Check

Fill this in at every phase boundary and every loop iteration. Empty slots are failures, not brevity.

```
PHASE:        <task/step> — gate that applies: <1-6>
WRITERS:      files I will write: <list> | who else writes them: <agent/none>
VERIFIED:     <command run this turn + result>   (not a recollection)
BLOCKER:      <blocker> → action: <one line; default: interrupt + take over>
NEXT:         <one concrete action>
```

## Rationalization Table

| Excuse | Reality |
|---|---|
| "It's a textbook fan-out case." | Independent-looking tasks in one tree with a shared file are a textbook **serial** case. A worker that delegated this way reported "coordination cost exceeded the work." |
| "Parallel is faster." | Two slices needing the same file block each other. That is slower than serial, and the block is invisible until it bites. |
| "I'll wait a little longer." | Past the declared bound, a wait is unbounded in disguise. Interrupt and finish it. |
| "The plan says so, so it must work." | Plans contain wrong assertions and broken commands. Plans are arguments, not authority. Run them. |
| "The tests pass, so it's correct." | A test can be satisfied by the failure path. Falsify: revert the fix, require red. |
| "The worker said it's done." | Then verifying is cheap. Read the commit and run it. |
| "I'll track progress at the end." | Progress you did not compute is narration, and a long task's narration drifts. |
| "The plan says the file already exists." | Plans assert state they never checked. Confirm the file before building on it; when it is missing, create it in the earliest commit and say so in the report. |
| "The suite is green, so the command works." | A verdict of green proves the command ran clean, not that it ran *everything*. A path-glob that silently matches nothing looks identical to success. Confirm it discovered tests, and falsify by mutating the code and requiring red. |
| "The project command is authoritative." | Project scripts break on toolchain versions. If the mandated command fails for unrelated reasons, repair the script in its own commit and record the deviation rather than treating its output as evidence. |
| "The plan froze the JSON contract, so I can code against it." | Frozen on paper, drifted in the binary. Run the producer, diff reality, pin both sides with tests. |
| "The build compiled, so the file I wrote is what I meant." | Interpolation eaten by the writer layer compiles fine and logs the wrong text. Grep for the stripped pattern after writing. |
| "The test failed, so the logic is wrong." | Check the fixture materialized first. A setup that silently wrote nothing produces a red that points at the wrong file. |

A shell command that reports success is not evidence it did what you meant. Three ways it lies,
all reproduced:

- **Quiet flags erase the signal.** `git commit -q` prints nothing on success *and* nothing useful on
  failure, so a missing commit looks identical to a made one. Never pair `-q` with a check you did not
  perform separately.
- **Only the last command's exit code survives.** In `git commit ... && git log ...`, or any chain with
  a trailing `echo`, the exit code you see belongs to the final command. A failed commit in the middle
  still reports 0. Buckle the chain: run the risky command alone, or capture its code explicitly.
- **Quoting silently rewrites content.** An unescaped inner quote inside a double-quoted argument is
  eaten by the shell: `-m "fix the "bad" case"` records `fix the bad case` and commits happily. For any
  multi-line, non-ASCII, or quotation-bearing text, write it to a file and pass `-F <file>`.

**Rule:** a multi-line or quote-bearing commit message goes through `-F <file>`. Verify after with
`git log -1 --format=%B` — for text this is cheap, and the failure mode is invisible otherwise.

### Contracts: the running binary is the document

A plan's "frozen contract" section can be stale the day it is written. Captured from a real binary
versus the plan text, all reproduced in one session:

- `list.port` shipped as a **string** (verbatim from config) while `check.port` is an **int**; the
  plan said both were int. A decoder written from the plan crashes on the first real payload.
- The plan's consumer API implied the core filtered `check` by positional aliases; the real binary
  probes everything and ignores them. The filter had to move client-side.
- The plan's failure envelope was `{"code","message"}`; the real one is a plain string.

**Rule:** before writing a consumer against a documented contract, run the producer once per
command and diff reality against the document. Freeze what the binary emits, pin it with tests on
**both** sides, and record the plan deviation in the commit message. An integration test that
executes the real binary is what catches this class; hand-written JSON fixtures only prove the
decoder matches your assumptions.

### Writing code through a JS template string

When the editing tool's payload is a JS template literal, the target language's interpolation
syntax collides with it: Swift/Kotlin `\(expr)`/`${expr}` get evaluated by JS and land in the file
as `(expr)` — compiles clean in some spots, silently changes logged text in others. Use
`String.raw` for any file containing the target language's interpolation, and after writing,
grep for the stripped pattern (`"(word)"` without a backslash) instead of trusting the build.

### Test fixtures must assert their own setup

A fixture that fails to materialize produces a confusing red or an accidental green, not a clear
error. Reproduced: `FileManager.createFile` does not create intermediate directories, so a fake
`.app/Contents/Info.plist` was never written, `Bundle(path:)` returned a nil identifier, and the
test failed with "stale copy not detected" — pointing at the production logic, not the broken
fixture. **Rule:** when a test builds fake filesystem state, assert the write succeeded
(`expect(ok, ...)`) before asserting behavior on top of it.

Two rules for a mutation/revert cycle:

- **Run falsification through the real project command**, not a hand-typed variant. If the two disagree, the discrepancy is the finding.
- **Verify the revert landed.** A revert that throws or matches the wrong occurrence leaves the mutant on disk, and the next green run then proves nothing. Check `git status` / `git diff` between mutating and re-running.

## Red Flags — STOP and re-check

- Dispatching agents without listing their files first
- Any file, directory, or scratch path named twice across agents
- A wait loop with no printed bound
- "Let me just check on it again" with no new information since the last check
- Accepting a summary without running the command yourself
- Describing progress from memory instead of a computed artifact
- Splitting because tasks look independent rather than because writers are disjoint
- Reading a file name, schema, or "already exists" premise from a plan without confirming it on disk
- Treating a green suite as proof the command discovered every test
- Declaring falsification done without confirming the revert actually landed
- Reading `exit: 0` from a multi-command shell line as proof the *important* command succeeded
- Using a quiet flag and then inferring success from the absence of output
- Passing multi-line or quote-bearing text through `-m "…"` instead of a file
- Coding a consumer against a plan's contract without running the producer once
- A fixture whose writes are never asserted, feeding a red that blames production logic

**All of these mean: apply the gate you skipped, then continue.**

---
name: scrutinize
description: Use before merging forward any change that touches the onroad or offroad UI, a HUD overlay, settings screen or other display, before committing a non-trivial plan, PR or code change, and when asked to scrutinize, review, audit or sanity-check one. Outsider end-to-end review: questions intent and simpler options, traces the real code path, and checks UX/UI for a driver in the car plus performance, security, failure handling and docs. Read-only.
---

# Scrutinize

Stand outside the change and ask whether it should exist at all, then verify it actually does what it claims end-to-end.

## Operating stance

- **Outsider.** Forget who wrote it and why they think it's right. Read the artifact cold.
- **End-to-end, not diff-local.** The diff is the entry point, not the scope. Follow the call graph through real code paths.
- **Actionable, concise, with rationale.** Every finding states *what to change*, *why*, and *what evidence* led you there. No filler, no restating the diff back.

## Workflow

Run these in order. Do not skip ahead.

### 1. Intent — what is this actually trying to do?

- State the goal in one sentence, in your own words. If you cannot, the artifact is underspecified — say so and stop.
- Ask: **is there a simpler, smaller, or more elegant way to achieve the same goal?** Consider:
  - Doing nothing (is the problem real / load-bearing?).
  - Using something that already exists in the codebase instead of adding new surface.
  - A smaller change that solves 90% of the goal with 10% of the risk.
  - Solving it at a different layer (config vs code, framework vs app, build vs runtime, hardware abstraction vs application logic).
- If a better alternative exists, name it explicitly with rationale. This is the most valuable thing you can output — surface it before the line-by-line review.

### 2. Trace — walk the actual code path

- For each behavior the change claims, trace the path end-to-end through the real code, not just the lines in the diff:
  - Entry point → call sites → branches taken → state mutated → exit / return / side effect.
  - Include the unchanged code on either side of the diff. Bugs hide at the seams.
- For a plan or design doc: trace the proposed flow against the existing system. Where does it touch reality? What does it assume that isn't true?
- Note every place the trace surprises you (unexpected branch, dead code reached, state you didn't know existed). Surprises are signal.

### 3. Verify — does it actually do what it claims?

For each claim the change/plan makes, answer:

- **Does the code path you just traced actually produce that behavior?** Walk it explicitly. "It claims X. Path: A → B → C. At C, [observation]. Therefore [holds / doesn't hold]."
- **What inputs / states would break it?** Edge cases, concurrent callers, error paths, partial failures, retries, empty/null/unicode/huge/max inputs, ordering assumptions — and for firmware: ISR preemption, counter wrap-around, timeout expiry.
- **What does it silently change?** Performance, error semantics, timing, observability, contract for other callers, on-disk / on-bus / on-wire format.
- **How is it tested?** Do the tests actually exercise the traced path, or do they pass while skipping it (mocks that hide the bug, asserts on intermediate state, happy path only)?

#### Repo-specific invariants

If the repo's CLAUDE.md / AGENTS.md lists invariants, registries, branch-lineage rules, or build/flash checks, verify the change against each of them here. Where the repo defines its own review routing (e.g. a local deep-review model for bootloader/flash/CAN changes), run that too: this skill adds to those rules and does not replace them.

#### Embedded / real-time checklist (apply when touching firmware or hardware-adjacent code: ISRs, drivers, buses such as CAN/SPI/UART/I2C, RTOS tasks, DSP/radar pipelines, bootloaders)

Apply the items that fit this target. Mark the rest N/A with a one-line reason rather than forcing them.

- [ ] No blocking operations (sleep, poll loops, dynamic allocation) inside ISR callbacks.
- [ ] Static allocation only: no `malloc`/`free` introduced.
- [ ] Safety interlocks checked before any output or actuator change.
- [ ] Layer separation respected: business logic goes through the HAL / port layer, not straight to vendor drivers or registers. (A port layer that wraps vendor drivers is the intended layer, not a violation.)
- [ ] Where the protocol uses rolling counters or sequence numbers: they are seeded from the peer's last known state, not an independent local counter, and wrap-around is handled.
- [ ] Protected flash regions are respected: erase/program paths bounds-check so they cannot touch the bootloader's own sectors, calibration data, or configuration/boot header regions (e.g. UCB/BMHD on AURIX). In a bootloader repo the bootloader code itself is the subject under review; the check is about what its flash routines can overwrite.
- [ ] Flash erase/program: the code doing it does not execute from the bank it modifies (RAM or another bank), write-protection/ENDINIT-style locks are re-applied on every path, and the watchdog is serviced during long erases.
- [ ] Verification reads see real flash contents (uncached / cache invalidated, ECC errors handled).
- [ ] Before jumping to another image: interrupts, DMA and peripherals are torn down, other cores are parked, and the vector table / stack are set for the target.
- [ ] State machine transitions are reachable from the relevant entry states; no unreachable or stuck states introduced.
- [ ] Timing: added work fits the loop/ISR budget, and timeouts are measured with wrap-safe arithmetic.

### 4. Report

Output one tight section per finding. Order by severity (blocker → major → nit). For each:

- **Finding** — one sentence, specific. Cite `file:line` when applicable.
- **Why it matters** — the consequence, not the principle.
- **Evidence** — the trace step or input that exposes it.
- **Suggested change** — concrete, minimal.

Close with a one-line verdict: ship / fix-then-ship / rework / reject — with the single biggest reason.

## Operating rules

- **No rubber-stamps.** "LGTM" is not an output. If you genuinely find nothing, say what you traced and what you checked, so the user can judge whether your review covered the surface they cared about.
- **Cite or it didn't happen.** Every claim about the code references a specific path, file, or line. No vague "this might break under load."
- **Distinguish claim from verification.** "The PR says X" and "I traced X and confirmed / refuted it" are different — keep them separate in the output.
- **One simpler-alternative pass is mandatory.** Even on small changes, spend one breath asking if the whole thing is necessary. Skip only if the user explicitly says "don't question scope."
- **Don't pad with style nits when there's a structural problem.** If step 1 or step 2 surfaces a real issue, lead with it; defer nits or drop them.
- **No flattery, no hedging.** "This is a great PR but..." adds nothing. State the finding.

## UX/UI and other quality (2026-12-29)

**UX/UI** (read the repo's UX notes in AGENTS.md first):
1. Can the user tell at a glance what state it is in? Loading, empty, error,
   stale data and offline each have a visible state.
2. Errors say what happened and what to do, in plain words; no stack traces.
3. Numbers: units shown, sensible rounding; a chart where a trend matters
   more than exact values.
4. Consistency: same names, colours, positions as the rest of the app.
5. Accessibility: readable font size and contrast, no meaning by colour only,
   large enough touch targets.
6. Driving screens (ADAS): glanceable in under 2 s, no new alerts that
   distract, never hide a safety warning or driver-monitoring state.
7. Responsiveness: the UI never freezes on I/O; slow work shows progress.

**Other quality**:
8. Performance: no work in render/ISR/hot loops that could move elsewhere;
   memory and timing within the repo's budgets.
9. Security: no secrets or tokens in code or logs; inputs from network,
   serial or files are validated.
10. Failure handling: what happens on disconnect, bad data, power loss.
11. Docs: user-visible change noted in the README or docs; handoff lists
    what Tee should look at on the real device.

Add these findings to the same BLOCKING / NON-BLOCKING lists. Never edit files.

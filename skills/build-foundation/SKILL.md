---
name: build-foundation
description: Use for a new application or substantial feature spanning components when the user wants a working, tested implementation. Pair with delegate for implementation and independent checks. Skip for small edits, research and isolated fixes.
---

# Build foundation

Own two questions: **Can we prove the system works without external services? Does it solve the user's actual problem with real inputs?** A pass on one does not answer the other.

Use `delegate` (`ask`) when a fork helps. This is the parent's job, not a workflow to repeat inside each worker. Derive the checks and interfaces from the request and this project. Follow its conventions; do not impose a particular stack, layout or test framework.

## Before the first implementation

1. Pick the smallest valuable journey from input to observable output. Write one concrete example of success and a plausible wrong result that would still look successful. Choose how to tell them apart.
2. Put the shared contract in one short project document, extending an existing one if possible. Define boundaries, example data with units/IDs, relevant state transitions, failure and recovery behavior, and what the user must see. Separate required behavior from design choices. Keep secrets and generated data out of source control.
3. **Define the acceptance check before handing off code.** The parent selects an existing project command or writes a small project-native check for the public interface, build and relevant tests. Specify expected outputs and scenarios, not a test count. Record pre-existing failures. In a new project the check may fail initially; missing tests must not count as passing. Workers add cases but may not weaken the check.

## Build and accept one working path

For each substantial handoff, fill these four lines with specifics, not just a link to the spec:

- **Mission:** One outcome and where to stop.
- **Inputs:** Relevant contract sections, actual interfaces, fixture and setup.
- **Constraints:** Allowed changes, exclusions, required retained tests and commands.
- **Evidence:** Expected vs observed behavior, changed paths, command results with failures/skips, and gaps. No logs or self-grading.

Require a **repeatable test in the project**, not just a one-off demo: run a representative input through the real entry point to the final observable output offline. Fake only external or nondeterministic boundaries. Assert the contents, not just exit status. Cover the most consequential failure or recovery path for this task. Test consumers against the producer's actual output. When the result is interactive, exercise the critical action and check what the user sees. Don't add a production bypass solely for tests.

Before relying on a result, check the relevant changes, run the decisive check yourself and inspect one output against the example. Preserve the command's real exit status. A worker finishing, a build passing or a service responding is not acceptance. Fix gaps or name the blocker; rerun affected checks after changes. Don't repeat unrelated exploration.

## Then improve the outcome

Exercise the integrated journey as a user, including the documented launch command. For uncertain quality, keep a small labeled example and a repeatable comparison. Define success before tuning. Measure a baseline, including plausible wrong outputs and misses. Fix the largest observed failure, add a regression, and compare again under the same conditions. Disclose changes to inputs, tools or configuration that limit comparison. Respect authorization, privacy, time and cost limits. Stop when the agreed behavior is demonstrated or further progress needs a decision.

For important work, give a fresh reviewer the original request (without secrets), constraints and run instructions, not your verdict. For authorized execution use `ask` in a disposable copy with temporary data, no source edits or external calls, and request reproducible failures and gaps. `--read-only` is for text inspection only; if execution is restricted, respect that and report what wasn't run. Resolve findings and rerun affected checks.

Report how to launch, how to verify, what was actually observed and what remains uncertain.

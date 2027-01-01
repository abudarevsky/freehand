---
name: build-foundation
description: Use for new applications and substantial features that need a working, tested implementation. Define acceptance, challenge the checks and verify the outcome. Pair with delegate when useful. Skip small edits, research and isolated fixes.
---

# Build foundation

**Build working software, not merely software that passes its own checks.** As the parent, answer three questions:

1. Does the implementation satisfy the required behavior?
2. Would the checks expose a plausible incorrect implementation?
3. Does the result solve the user's problem under representative conditions?

A yes to one does not answer the others. Choose methods that fit the project. These are decision principles, not mandatory phases for every worker. Reuse existing checks, investigate the most consequential uncertainty first and prefer cheap, deterministic experiments before expensive ones.

## Define success independently

Start with one valuable user journey from input to observable result. Describe a concrete success and a plausible wrong result that would still look successful. Identify what distinguishes them. Separate user requirements from your design choices.

**Own acceptance before handing off implementation.** Specify the decisive check, its expected result and where that expectation comes from. Prefer an existing command or a small executable check you control. If that's impractical, use an independent reference or a reproducible observation. Record relevant pre-existing failures. Workers can add tests, but their own checks must not be the sole basis for accepting their work. Never silently weaken the criteria to accommodate a result.

## Establish the foundation

Share a concise contract wherever components meet. Use existing documentation when possible. Specify only what matters: example inputs and outputs, units, identities, state transitions, failure and recovery behavior, and what the user sees. Follow project conventions rather than prescribing a stack or layout.

**Avoid circular evidence.** Derive expected results from the requirement, an independent reference or separately established ground truth, not the implementation being checked. Substitute external or nondeterministic dependencies at their boundaries. A substitute may supply controlled inputs, not the answer to the behavior under evaluation. State what remains untested without the real dependency.

## Implement and integrate

Use `delegate` (`ask`) when isolation helps. For a substantial handoff, specify:

- **Mission:** one outcome and where to stop.
- **Inputs:** relevant contract, actual interfaces, setup and fixtures.
- **Constraints:** permitted changes, exclusions, required tests and commands.
- **Evidence:** expected versus observed results, changed paths, exit status, failures, skips and gaps. No self-grading.

Retain a repeatable test through the real entry point to observable output, offline where practical. Assert the contents, not just successful execution. Exercise the most consequential failure or recovery path. Check consumers against actual producer output and interactive behavior against what the user sees.

Before building on a result, inspect the relevant changes, run the decisive check yourself and compare an output with the expectation. Preserve the command's actual exit status. Missing or skipped checks are not passes.

## Challenge the result

**Prove the check can fail.** Feed it the plausible wrong result or introduce a reversible fault in an isolated copy. Confirm it fails for the intended reason and passes on the correct result. If it accepts both, repair the check before trusting it.

For stateful work, identify what must remain true when operations repeat, overlap, fail or finish out of order. Test the interaction most likely to cause silent corruption, incorrect association, unintended side effects or data loss.

When quality varies with input, reserve a materially different case before tuning. Evaluate it separately. Compare against a baseline under like conditions, counting both missed and spurious results. Once a case guides a fix, retain it as a regression and seek fresh evidence for broader claims. Disclose changes that limit comparisons.

For important work, give a fresh reviewer the original request, constraints and instructions for use, not your verdict. Ask for independently chosen cases, gaps in the checks and reproducible counterexamples. Keep review separate from correction. For authorized execution use a disposable copy with temporary data, no credentials or unrelated private files. `--read-only` permits text inspection only. Respect permissions and cost limits.

## Deliver

Resolve findings and rerun affected checks. Exercise documented setup and usage in a clean or isolated environment where practical. Check for undeclared dependencies, running services, temporary artifacts and machine-specific paths. Keep reusable tests and fixtures, not secrets or private data.

Stop when the evidence supports acceptance or further progress requires a decision. Report how to use and verify the result, what you observed, and any unresolved failures or uncertainty.

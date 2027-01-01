# Build foundation

This skill guides the parent session on substantial implementation work. It helps the parent specify what users should see, preserve repeatable checks, and evaluate whether the result solves the problem. It introduces no commands, hooks, mandatory toolchain or project layout.

## Use

Default and project [installations](../delegate/README.md#install) include both skills. Use `--upgrade` when updating an earlier installation. Check `freehand skills`, then open a fresh session. For an explicit request, append:

> Use build-foundation with delegate. Verify a complete workflow, show that the checks reject a plausible wrong result, and evaluate the outcome under representative conditions.

The parent chooses the checks appropriate to this project. The installed `delegate` skill handles forks. For small changes, use the project's normal checks directly.

## Short alternative for a prompt or AGENTS.md

Use this instead of loading the skill, for substantial features only:

> As parent, define a user journey, a plausible false success and an independent acceptance check before handing off implementation. Share the relevant interfaces, scope, constraints and required evidence. Retain tests through the public entry point, including consequential failures or overlapping operations. Derive expected results independently; substitutes must not supply the answer being tested. Run the decisive check yourself and show that it rejects the wrong result for the right reason. When quality varies with input, reserve a different case before tuning. For important work, ask a fresh reviewer to challenge both the result and the checks without seeing your verdict. Fix gaps, rerun affected checks, verify documented setup in isolation and report limits. Scale effort to uncertainty and consequences.

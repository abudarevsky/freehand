# Build foundation

This skill guides the parent session on substantial implementation work. It helps the parent specify what users should see, preserve repeatable checks, and evaluate whether the result solves the problem. It introduces no commands, hooks, mandatory toolchain or project layout.

## Use

Default and project [installations](../delegate/README.md#install) include both skills. Use `--upgrade` when updating an earlier installation. Check `freehand skills`, then open a fresh session. For an explicit request, append:

> Use build-foundation with delegate. Prove a complete workflow with repeatable checks, then evaluate the result under representative conditions. Continue through review and fixes.

The parent chooses the checks appropriate to this project. The installed `delegate` skill handles forks. For small changes, use the project's normal checks directly.

## Short alternative for a prompt or AGENTS.md

Use this instead of loading the skill, for substantial features only:

> Before delegating, define one user journey, a plausible false success, shared interfaces and an executable acceptance check. Give each worker a bounded mission, inputs, constraints and required evidence. Retain tests through the public entry point to the actual output, including a failure path. Substitute only external or nondeterministic boundaries. Run the decisive check yourself before building on the result. Measure usefulness on representative inputs, fix the biggest observed failure and rerun under comparable conditions. Have a fresh reviewer try the original request without seeing your verdict. Close gaps, verify the documented usage and report what remains untested.

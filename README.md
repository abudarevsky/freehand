# Freehand skills

- [delegate](skills/delegate/README.md) hands a bounded task to a fresh session and returns its answer. The parent keeps the decisions.
- [build-foundation](skills/build-foundation/README.md) guides the parent through substantial builds: define acceptance before implementation, keep repeatable checks, then evaluate the actual outcome.

## Install both

```sh
npx github:abudarevsky/freehand --check     # check prerequisites without installing
npx github:abudarevsky/freehand             # first installation
npx github:abudarevsky/freehand --upgrade   # update an existing installation with a backup
```

From a checkout, use `node bin/install.js` with the same options. `--project PATH` installs both skills in that project's `.freehand/skills`; `--dest PATH` is an exact destination for delegate alone. See [installation and guard settings](skills/delegate/README.md#install) for prerequisites and permissions.

Run `freehand skills` and start a fresh session. To request both explicitly, add “Use build-foundation with delegate” to your task.

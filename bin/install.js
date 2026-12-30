#!/usr/bin/env node
// Thin npx entry point: find Python and run the skill's own installer.
'use strict';
const { spawnSync } = require('child_process');
const path = require('path');

const skill = path.join(__dirname, '..', 'skills', 'delegate');
const installer = path.join(skill, 'install.py');
const args = process.argv.slice(2);

function run(command, commandArgs) {
  return spawnSync(command, commandArgs, { stdio: 'inherit' });
}

let result;
if (process.platform === 'win32') {
  const candidates = [['py', ['-3']], ['python', []], ['python3', []]];
  if (process.env.DELEGATE_PYTHON) candidates.unshift([process.env.DELEGATE_PYTHON, []]);
  const found = candidates.find(([command, prefix]) =>
    spawnSync(command, [...prefix, '-c', 'import sys; sys.exit(sys.version_info < (3, 9))']).status === 0);
  if (!found) {
    console.error('delegate: Python 3.9+ required; set DELEGATE_PYTHON');
    process.exit(2);
  }
  result = run(found[0], [...found[1], '-EsB', installer, ...args]);
} else {
  result = run('bash', [path.join(skill, 'scripts', 'python.sh'), installer, ...args]);
}
if (result.error) console.error('delegate: ' + result.error.message);
process.exit(result.status === null ? 1 : result.status);

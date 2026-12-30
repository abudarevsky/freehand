"""Installer smoke tests with no real provider, package installs or home changes."""
import json
import os
import subprocess as sp
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Installation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / 'user home'
        self.env = dict(os.environ, FREEHAND_HOME=str(self.home), FREEHAND_SESSION='',
                        FREEHAND_BIN=str(ROOT / 'tests/mock/freehand-mock.sh'))
        self.env.pop('DELEGATE_PYTHON', None)
        self.env.pop('DELEGATE_MAX_PARALLEL', None)
        self.target = self.home / 'skills/delegate'

    def install(self, *args, success=True, hook=False):
        p = sp.run([ROOT / 'install.sh', *(() if hook else ('--no-hook',)), *args], env=self.env, cwd=self.root, text=True,
                   capture_output=True, timeout=30)
        self.assertEqual(p.returncode == 0, success, p.stdout + p.stderr)
        return p

    def test_check_and_missing_cli(self):
        self.assertIn('Agents: JSON', self.install('--check').stdout)
        self.assertFalse(self.target.exists())
        self.env['FREEHAND_BIN'] = str(self.root / 'missing')
        self.assertIn('Freehand CLI required', self.install(success=False).stderr)
        self.assertFalse(self.target.exists())

    def test_configured_copy(self):
        shim = self.root / 'python3'
        shim.write_text('#!/bin/sh\nexit 1\n')
        shim.chmod(0o755)
        self.env['PATH'] = os.pathsep.join((str(self.root), str(Path(sys.executable).parent), self.env['PATH']))
        self.install()
        self.env.pop('FREEHAND_BIN')  # the installed skill must use its recorded executable
        scripts = self.target / 'scripts'
        self.assertTrue((scripts / '.runtime/python').is_file())
        agent = self.root / 'role.json'
        agent.write_text('{"name":"inspect","type":"batch","prompt":"Inspect inputs."}')
        result = sp.check_output([scripts / 'delegate.sh', '--agent', agent, '--model', 'test',
                                  '--provider', 'openai-responses', '--task', 'Do checks.',
                                  '--output-dir', self.root / 'out'], env=self.env, cwd=self.root, timeout=15)
        self.assertEqual(json.loads(result)['execution']['type'], 'batch')
        self.assertTrue((self.target / 'types/batch.md').is_file())

    def test_no_overwrite(self):
        self.target.mkdir(parents=True)
        (self.target / 'SKILL.md').write_text('custom')
        self.assertIn('refusing to overwrite', self.install(success=False).stderr)
        self.assertEqual((self.target / 'SKILL.md').read_text(), 'custom')

    def test_parallel_limit_from_environment(self):
        saved = self.home / 'delegate/parallel.json'
        self.env['DELEGATE_MAX_PARALLEL'] = '99'
        self.assertIn('integer from 1 to 8', self.install(success=False).stderr)
        self.assertFalse(self.target.exists())
        self.env['DELEGATE_MAX_PARALLEL'] = '3'
        self.install('--check')
        self.assertFalse(saved.exists())
        self.install()
        self.assertEqual(json.loads(saved.read_text()), {'max_parallel': 3})

    def test_upgrade_keeps_a_backup(self):
        self.install()
        (self.target / 'SKILL.md').write_text('custom')
        parallel = self.target.with_name('delegate-parallel')
        (parallel / 'SKILL.md').write_text('old')
        self.install('--upgrade')
        backup, = (self.home / 'delegate/backups').iterdir()
        self.assertEqual((backup / 'delegate/SKILL.md').read_text(), 'custom')
        self.assertNotEqual((self.target / 'SKILL.md').read_text(), 'custom')
        self.assertNotEqual((parallel / 'SKILL.md').read_text(), 'old')
        self.assertEqual(sorted(p.name for p in self.target.parent.iterdir()), ['delegate', 'delegate-parallel'])

    def test_missing_guard_is_announced(self):
        self.assertIn('not registered', self.install('--check').stdout)
        self.assertIn('will refuse to run', self.install().stderr)
        self.assertFalse((self.home / 'config.json').exists())

    @unittest.skipUnless((ROOT / 'scripts/.runtime/parser').is_dir(), 'needs the parser; no downloads in tests')
    def test_default_install_enables_read_only_tasks(self):
        self.home.mkdir(parents=True)
        (self.home / 'config.json').write_text('{"model": "mine"}')
        self.install(hook=True)
        config = json.loads((self.home / 'config.json').read_text())
        self.assertEqual((config['model'], len(config['hooks']['pre_bash'])), ('mine', 1))
        self.assertIn('Guard hook: registered', self.install('--check').stdout)
        repo = self.root / 'repo'
        sp.run(['git', 'init', '-q', repo], check=True)
        command = [self.target / 'scripts/delegate.sh', 'run', '--cwd', repo, '--task', 'Inspect', '--read-only',
                   '--model', 'test', '--provider', 'openai-responses',
                   '--output-dir', self.root / 'out']
        result = sp.run(command, env=self.env, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.install('--upgrade', hook=True)
        self.assertEqual(json.loads((self.home / 'config.json').read_text()), config)
        project = self.root / 'other'
        self.install('--project', project, hook=True)
        self.assertEqual(json.loads((self.home / 'config.json').read_text()), config)

    def test_project(self):
        self.install('--project', self.root)
        self.assertTrue((self.root / '.freehand/skills/delegate/SKILL.md').is_file())
        self.assertFalse(self.target.exists())


if __name__ == '__main__':
    unittest.main(verbosity=2)

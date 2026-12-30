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

    def install(self, *args, success=True):
        p = sp.run([ROOT / 'install.sh', *args], env=self.env, cwd=self.root, text=True,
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

    def test_project(self):
        self.install('--project', self.root)
        self.assertTrue((self.root / '.freehand/skills/delegate/SKILL.md').is_file())
        self.assertFalse(self.target.exists())


if __name__ == '__main__':
    unittest.main(verbosity=2)

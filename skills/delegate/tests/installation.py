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
        self.foundation = self.home / 'skills/build-foundation'

    def install(self, *args, success=True, hook=False):
        p = sp.run([ROOT / 'install.sh', *(() if hook else ('--no-hook',)), *args], env=self.env, cwd=self.root, text=True,
                   capture_output=True, timeout=30)
        self.assertEqual(p.returncode == 0, success, p.stdout + p.stderr)
        return p

    def test_check_and_missing_cli(self):
        self.assertIn('Agents: JSON', self.install('--check').stdout)
        self.assertFalse(self.foundation.exists())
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
        for name in ('SKILL.md', 'README.md'):
            self.assertEqual((self.foundation / name).read_bytes(), (ROOT.parent / 'build-foundation' / name).read_bytes())
        self.env.pop('FREEHAND_BIN')  # the installed skill must use its recorded executable
        self.env['MOCK_REPLY'] = 'Inspected'
        scripts = self.target / 'scripts'
        self.assertTrue((scripts / '.runtime/python').is_file())
        result = sp.check_output([scripts / 'delegate.sh', 'ask', '--model', 'test', '--provider', 'openai-responses',
                                  '--output-dir', self.root / 'out', 'Do checks.'], env=self.env, cwd=self.root, timeout=15)
        self.assertTrue(result.startswith(b'Inspected'))

    def test_no_overwrite(self):
        self.target.mkdir(parents=True)
        (self.target / 'SKILL.md').write_text('custom')
        self.assertIn('refusing to overwrite', self.install(success=False).stderr)
        self.assertEqual((self.target / 'SKILL.md').read_text(), 'custom')

    def test_companion_conflict_leaves_both_untouched(self):
        self.foundation.mkdir(parents=True)
        (self.foundation / 'SKILL.md').write_text('custom')
        self.assertIn('refusing to overwrite', self.install(success=False).stderr)
        self.assertFalse(self.target.exists())
        self.assertEqual((self.foundation / 'SKILL.md').read_text(), 'custom')

    def test_upgrade_refuses_linked_companion_before_replacing_delegate(self):
        self.target.mkdir(parents=True)
        (self.target / 'SKILL.md').write_text('custom')
        self.foundation.symlink_to(self.root / 'elsewhere', target_is_directory=True)
        self.assertIn('refusing to overwrite', self.install('--upgrade', success=False).stderr)
        self.assertEqual((self.target / 'SKILL.md').read_text(), 'custom')
        self.assertTrue(self.foundation.is_symlink())

    def test_exact_dest_only_installs_delegate(self):
        target = self.root / 'custom location' / 'delegate'
        self.install('--dest', target)
        self.assertTrue((target / 'SKILL.md').is_file())
        self.assertFalse(target.with_name('build-foundation').exists())
        self.assertFalse(self.foundation.exists())

    def test_custom_upgrade_leaves_siblings_alone(self):
        self.install('--dest', self.target)
        sibling = self.target.with_name('delegate-parallel')
        sibling.mkdir()
        self.install('--dest', self.target, '--upgrade')
        self.assertTrue(sibling.is_dir())

    def test_missing_source_is_not_reported_installed(self):
        self.install('--dest', self.target)
        result = sp.run([self.target / 'install.sh', '--no-hook'], env=self.env, cwd=self.root,
                        text=True, capture_output=True, timeout=30)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('build-foundation', result.stderr)
        self.assertFalse(self.foundation.exists())

    @unittest.skipUnless((ROOT / 'scripts/.runtime/parser').is_dir(), 'needs the parser; no downloads in tests')
    def test_default_hook_under_linked_home(self):
        self.home.mkdir()
        link = self.root / 'linked home'
        link.symlink_to(self.home, target_is_directory=True)
        self.env['FREEHAND_HOME'] = str(link)
        self.install(hook=True)
        self.assertIn('Guard hook: registered', self.install('--check').stdout)

    def test_upgrade_from_delegate_only(self):
        self.install('--dest', self.target, hook=True)
        self.assertFalse((self.home / 'config.json').exists())
        self.assertFalse(self.foundation.exists())
        self.install('--upgrade')
        self.assertTrue((self.foundation / 'SKILL.md').is_file())
        self.assertTrue((self.target / 'scripts/delegate.sh').is_file())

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
        (self.foundation / 'SKILL.md').write_text('old guidance')
        parallel = self.target.with_name('delegate-parallel')
        parallel.mkdir()  # left by an earlier version
        (parallel / 'SKILL.md').write_text('old')
        self.install('--upgrade')
        backup, = (self.home / 'delegate/backups').iterdir()
        self.assertEqual((backup / 'delegate/SKILL.md').read_text(), 'custom')
        self.assertEqual((backup / 'delegate-parallel/SKILL.md').read_text(), 'old')
        self.assertNotEqual((self.target / 'SKILL.md').read_text(), 'custom')
        self.assertEqual((backup / 'build-foundation/SKILL.md').read_text(), 'old guidance')
        self.assertIn('name: build-foundation', (self.foundation / 'SKILL.md').read_text())
        self.assertCountEqual([p.name for p in self.target.parent.iterdir()], ['delegate', 'build-foundation'])

    def test_upgrade_waits_for_running_sessions_of_any_version(self):
        self.install()
        name = 'delegate-20260101-000000-' + '0' * 16
        out = self.root / name
        out.mkdir()
        (self.home / 'delegate/tasks').mkdir(parents=True)
        (self.home / 'delegate/tasks' / name).symlink_to(out)
        (out / 'state.json').write_text('{"status": "running", "execution_status": "running"}')
        locks = self.home / 'delegate/locks'
        locks.mkdir()
        import fcntl
        import hashlib
        with (locks / hashlib.sha256(('lifetime:' + name).encode()).hexdigest()).open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertIn('still running', self.install('--upgrade', success=False).stderr)
        self.install('--upgrade')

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
        command = [self.target / 'scripts/delegate.sh', 'ask', 'Inspect', '--cwd', repo, '--read-only',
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
        self.assertTrue((self.root / '.freehand/skills/build-foundation/SKILL.md').is_file())
        self.assertFalse(self.foundation.exists())
        self.assertFalse(self.target.exists())


if __name__ == '__main__':
    unittest.main(verbosity=2)

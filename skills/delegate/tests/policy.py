"""Offline pre_bash checks. Only temporary homes; never run model-supplied Bash."""
import io
import json
import os
import shlex
import subprocess as sp
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1]
ROOT = Path(os.getenv('DELEGATE_TEST_ROOT', SOURCE))
sys.path.insert(0, str(ROOT / 'scripts'))
import agents
import guard
import hook


class Policies(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / 'project with spaces'
        self.home = self.base / 'home'
        self.home.mkdir()
        self.config = self.home / 'config.json'
        for name in ('src', 'tests', 'src/secrets', 'build'):
            (self.root / name).mkdir(parents=True)
        self.policy = {'include': ['src/**', 'tests/**', 'build/**', 'CMakeLists.txt'],
                       'exclude': ['**/.env*', '**/secrets/**', '**/credentials.json']}
        self.env = {'FREEHAND_HOME': str(self.home)}

    def allow(self, source, cwd=None, policy=None):
        guard.validate(source, cwd or self.root, self.root, self.policy if policy is None else policy)

    def deny(self, *commands, cwd=None, policy=None):
        for cmd in commands:
            with self.subTest(command=cmd), self.assertRaises(ValueError):
                self.allow(cmd, cwd, policy)

    def test_patterns(self):
        self.allow('cat arbitrary .env', policy={})
        self.allow('cat src/a tests/b CMakeLists.txt', policy={'include': self.policy['include']})
        self.deny('cat misc', policy={'include': ['src/**']})
        self.allow('cat arbitrary', policy={'exclude': ['**/.env*']})
        self.deny('cat .env', policy={'exclude': ['**/.env*']})
        self.allow('pwd; echo no-files', policy={'include': []})
        self.deny('cat src/a', 'touch new', policy={'include': []})
        self.deny('cat src/.env.local', 'rm -rf src/secrets/', 'wc -c tests/credentials.json')

    def test_cwd_absolute_and_traversal(self):
        src = self.root / 'src'
        self.allow('cat "a b" ../tests/file ' + shlex.quote(str(src / 'two words')), src)
        self.deny('cat ../blocked', 'touch ../../outside', 'cat ' + shlex.quote(str(src / '.env')), cwd=src)
        self.deny('pwd', cwd=self.base)
        self.deny('cat ' + shlex.quote(str(self.base / 'file')), policy={})

    def test_links_and_creation(self):
        src = self.root / 'src'
        (src / 'outer').symlink_to(self.base)
        (src / 'inside').symlink_to(self.root / 'tests')
        (src / 'hidden').symlink_to(src / 'secrets')
        (src / 'broken').symlink_to('nonexistent')
        (src / 'secrets/apparent').symlink_to(self.root / 'tests')
        self.allow('mkdir -p build/new/sub; touch src/inside/future; printf ok >build/new/sub/log')
        query = agents.check_paths(dict(checkout=self.root, policy=self.policy), ['src', 'src/inside', 'src/hidden'])
        self.assertEqual(query, {'src':True, 'src/inside':True, 'src/hidden':False})
        self.deny('cat src/outer/x', 'echo fail >src/hidden/new/file', 'mkdir src/outer/new',
                  'touch src/broken', 'cat src/secrets/apparent/foo', 'cat src/outer/../x')

    def test_file_operations(self):
        self.allow('cp src/file build/file; mv build/file tests/file; rm tests/file; [ -f src/a ]')
        self.deny('cp src/.env tests/file', 'cp src/a build/credentials.json', 'mv src/a other',
                  'rm -- src/.env', 'test -r src/secrets/key', 'touch build/.env', 'tee src/.env',
                  'cp src/f build', policy={'exclude': ['**/.env*', 'build/f', '**/secrets/**', 'other', '**/credentials.json']})

    def test_redirects_and_pipelines(self):
        self.allow('cat <src/file | grep needle | tee build/copy >>build/log 2>&1')
        self.deny('cat <src/.env', 'cat src/x > src/.env', 'printf x 2>> src/secrets/err',
                  'echo ok &> outside', 'cat src/a | tee src/.env', '(echo hi) >src/.env',
                  'cat src/.env | wc -l', 'echo > build/ok;\n# comment\ncat src/.env')

    def test_scopes_and_background(self):
        self.allow('(cd src && cat f) | tee build/log & (cd tests && cat g) & wait')
        self.allow('cd src && cat f & cat tests/file & wait')
        self.allow('cd src && cat f && cat ../tests/g')
        self.deny('cd src && cat .env', 'cd src && cat ../blocked', 'pwd || cd src; cat outside',
                  '(cd src && cat f); cat other', 'true && cat src/.env & echo ok; wait',
                  'cat src/a; { touch build/a; cat src/secrets/x; }', 'cat src/a || cat src/.env')

    def test_native_and_documented_batch(self):
        self.allow('ctest --test-dir build -j 4 --output-on-failure; pytest -n auto tests; cmake --build build --parallel 2')
        self.deny('ctest --test-dir=src/secrets -j 2', 'make -C outside -j 2', 'pytest -n 2 tests/.env')
        example = (ROOT / 'types/batch.md').read_text().split('```bash')[1].split('```')[0]
        self.allow(example.replace('check_a', 'cat src/a', 1).replace('check_b', 'cat tests/b', 1))

    def test_indeterminate(self):
        self.deny('cat "$FILE"', 'touch "$(pwd)/src/a"', 'cat src/*', 'cat src/{a,b}', 'cd ~',
                  'cat <(cat src/a)', 'echo hi >$log', 'bash -c "cat src/.env"', 'eval echo',
                  'python -c "pass"', 'cat <<EOF\na\nEOF', 'rm --unknown=src/.env', 'source src/a',
                  'cat "', 'for f in src/*; do cat "$f"; done', 'unrecognized src/x')

    def test_hook_snapshot_and_prompt(self):
        path = self.base / 'agents'
        path.mkdir()
        rules = path / 'shared.json'
        rules.write_text(json.dumps(self.policy))
        role = path / 'role.json'
        role.write_text(json.dumps(dict(name='test', type='batch', permissions='shared.json', prompt='AGENT ROLE')))
        agent = agents.load(role)
        hook.bind(self.env, agent['policy'], self.root, self.base)
        rules.write_text('{}')
        prompt = agents.compose('FINAL TASK', agent, 'batch', self.root, False, 'Check access')
        labels = ['## Batch execution', 'AGENT ROLE', '## Project access policy', '**/.env*', 'FINAL TASK']
        offsets = [prompt.index(label) for label in labels]
        self.assertEqual(offsets, sorted(offsets))
        self.assertEqual(json.loads(Path(self.env[hook.POLICY]).read_text()), self.policy)
        event = dict(event='pre_bash', command='cat src/.env', cwd=str(self.root), session='s')
        with self.assertRaisesRegex(ValueError, 'access denied'):
            hook.check(self.env, io.StringIO(json.dumps(event)))
        with self.assertRaisesRegex(ValueError, 'invalid Freehand'):
            hook.check(self.env, io.StringIO('{}'))
        snapshot = Path(self.env[hook.POLICY])
        snapshot.write_text('{}')
        with self.assertRaisesRegex(ValueError, 'snapshot changed'):
            hook.check(self.env, io.StringIO(json.dumps(event)))
        snapshot.unlink()
        with self.assertRaises(OSError):
            hook.check(self.env, io.StringIO(json.dumps(event)))

    def test_read_only(self):
        hook.bind(self.env, self.policy, self.root, self.base, read_only=True)
        def check(command):
            event = dict(event='pre_bash', command=command, cwd=str(self.root), session='s')
            hook.check(self.env, io.StringIO(json.dumps(event)))
        check('cat src/a | wc -l; (cd tests && head -n 3 b)')
        for command in ('touch src/a', 'cat src/a > src/b', 'rm src/a', 'cat src/a | tee tests/log',
                        'echo ok; (mv tests/a tests/b)', 'pytest tests/a', 'cat src/.env', 'make -C build'):
            with self.subTest(command=command), self.assertRaises(ValueError):
                check(command)

    def test_documented_bounded_source_read(self):
        section = (ROOT / 'types/batch.md').read_text().split('## Bounded source reads', 1)[1]
        command = section.split('```bash', 1)[1].split('```', 1)[0].strip()
        source = self.root / 'src/example.cpp'
        source.write_text(''.join(f'line {n}\n' for n in range(1, 10001)))
        guard.validate(command, self.root, self.root, self.policy, read_only=True)
        result = sp.run(['bash', '-o', 'pipefail', '-c', command], cwd=self.root,
                        capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertEqual(len(lines), 41)
        self.assertEqual([int(line.split()[0]) for line in lines], list(range(80, 121)))
        self.assertEqual([line.split('\t', 1)[1] for line in lines],
                         [f'line {n}' for n in range(80, 121)])
        for path in ('src/.env', 'src/secrets/file', '../outside'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                guard.validate(command.replace('src/example.cpp', path), self.root,
                               self.root, self.policy, read_only=True)

    def test_hook_registration(self):
        original = {'model': 'old', 'hooks': {'pre_bash':['echo first', {'command':'echo second','timeout_s':4}],
                                              'post_turn':'echo notify'}}
        self.config.write_text(json.dumps(original))
        with patch.dict(os.environ, self.env):
            hook.edit(True)
            before = self.config.read_bytes()
            hook.edit(True)
            self.assertEqual(before, self.config.read_bytes())
            actual = json.loads(before)
            self.assertEqual(actual['hooks']['pre_bash'], original['hooks']['pre_bash'] + [hook.command()])
            hook.preflight(self.env, self.policy, self.root)
            self.assertEqual(before, self.config.read_bytes())
            hook.edit(False)
            hook.edit(False)
            self.assertEqual(json.loads(self.config.read_text()), original)
            with self.assertRaisesRegex(ValueError, 'pre_bash'):
                hook.preflight(self.env, self.policy, self.root)
            self.config.write_text('{bad json')
            with self.assertRaises(ValueError):
                hook.edit(True)
            self.assertEqual(self.config.read_text(), '{bad json')

    def test_unrestricted_and_parent(self):
        parent = self.env.copy()
        child = parent.copy()
        hook.bind(child, self.policy, self.root, self.base)
        self.assertEqual(parent, self.env)
        hook.preflight(child, None, self.root)
        self.assertEqual(child, parent)
        hook.check({}, io.StringIO('not even JSON'))
        self.assertEqual(sp.run(hook.command(), shell=True, cwd=self.root, env=parent).returncode, 0)
        parent[hook.ROOT] = str(self.root)
        p = sp.run(hook.command(), shell=True, cwd=self.root, env=parent, capture_output=True)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn(b'Delegate policy', p.stderr)


if __name__ == '__main__':
    guard.parser()
    unittest.main(verbosity=2)

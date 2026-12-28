"""Offline CLI, agent and policy regression tests. Run with Python 3.9+."""
import json
import os
import subprocess as sp
import sys
import tempfile
import time
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]
ROOT = Path(os.getenv('DELEGATE_TEST_ROOT', SOURCE))
sys.path.insert(0, str(ROOT / 'scripts'))
import agents
import session
import guard
import hook

try:
    guard.parser()
    PARSER = True
except ValueError:
    PARSER = False

try:
    agents.yaml_data('name: test')
    YAML = True
except ValueError:
    YAML = False


class Configuration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / 'home'
        self.parent = self.home / 'sessions/parent'
        self.parent.mkdir(parents=True)
        self.env = dict(os.environ, FREEHAND_HOME=str(self.home), FREEHAND_SESSION=str(self.parent))
        self.repo = self.root / 'project'
        self.repo.mkdir()
        self.agent = self.root / 'agent.json'
        self.policy = self.root / 'rules.json'
        self.active = dict(provider='openai-chat', model='active', reasoning_effort='medium',
                           api_base='http://localhost:9000/v1', api_key_env='PARENT_KEY')
        (self.parent / 'config.json').write_text(json.dumps(self.active))
        (self.home / 'config.json').write_text('{"provider":"anthropic","model":"last-used"}')

    def call(self, *args, rc=0):
        p = sp.run([ROOT / 'scripts/delegate.sh', *args, '--output-dir', self.root / 'out'],
                   capture_output=True, text=True, env=self.env, timeout=20)
        self.assertEqual(p.returncode, rc, (p.stderr, p.stdout))
        if rc in (2, 6):
            self.assertNotIn('Traceback', p.stderr)
            return p.stderr
        return json.loads(p.stdout)

    def task(self, *opts, task='TASK BODY', rc=0):
        return self.call('--freehand-bin', SOURCE / 'tests/mock/freehand-mock.sh',
                         '--cwd', self.repo, '--task', task, *opts, rc=rc)

    def write_agent(self, **fields):
        data = dict(name='reviewer', prompt='ROLE TEXT')
        data.update(fields)
        self.agent.write_text(json.dumps(data))

    def test_parent(self):
        r = self.task()
        self.assertEqual(json.loads((self.home / 'sessions' / r['session_id'] / 'config.json').read_text()), self.active)
        self.assertTrue(r['execution']['verified'])
        self.assertEqual(r['execution']['effort'], 'medium')
        self.assertIsNone(r['execution']['agent'])
        self.assertIsNone(r['execution']['type'])
        self.assertTrue(Path(r['task_path']).read_text().startswith('TASK BODY\n\n---\n'))

    def test_no_fallback(self):
        for invalid in ('not JSON', '{}', '{"model":"only"}'):
            (self.parent / 'config.json').write_text(invalid)
            self.task(rc=2)
        del self.env['FREEHAND_SESSION']
        self.assertIn('resolve model', self.task(rc=2))
        self.task('--model', 'chosen', rc=2)
        self.task('--model', 'chosen', '--provider', 'openai-chat', rc=2)
        self.assertFalse((self.root / 'out').exists())
        r = self.task('--model', 'chosen', '--provider', 'anthropic')
        self.assertEqual(r['execution']['model'], 'chosen')

    def test_mismatch(self):
        r = self.task('--env', 'MOCK_SELECTED_MODEL=wrong', rc=1)
        self.assertEqual(r['worker_claim'], 'unreported')
        self.assertIn('model', r['unresolved_issues'][0])
        self.assertFalse(r['execution']['verified'])

    def test_session_titles(self):
        def check(result, title):
            self.assertEqual(result['title'], title)
            self.assertEqual(Path(result['task_path']).read_text().splitlines()[0], title)

        spec = self.repo / 'task.md'
        spec.write_text('# Task: Diagnose stalled imports\n\n## Objective\nInspect timeout paths.')
        check(self.call('--freehand-bin', SOURCE / 'tests/mock/freehand-mock.sh', '--cwd', self.repo,
                        '--task-file', spec, '--type', 'batch'), 'Diagnose stalled imports')
        check(self.task(task='# Delegated task\n## Objective\nTrace cancellation. Report findings.'),
              'Trace cancellation')
        check(self.task(task='## Mission\nTrace cancellation.\n## Inputs\nexport.py'), 'Trace cancellation')
        check(self.task('--title', '  Audit\n  CSV export  '), 'Audit CSV export')
        check(self.task('--env', 'FIXTURE_TOKEN=private-value', task='Check private-value access'),
              'Check [REDACTED] access')
        long = self.task(task='Inspect ' + 'large project ' * 10)
        self.assertLessEqual(len(long['title']), 80)
        self.assertTrue(long['title'].endswith('…'))
        slash = self.task(task='/clear')
        self.assertFalse(Path(slash['task_path']).read_text().startswith('/'))

    def test_prompts(self):
        self.write_agent()
        r = self.task('--agent', self.agent)
        self.assertEqual(r['execution']['agent'], 'reviewer')
        prompt = Path(r['task_path']).read_text()
        self.assertNotIn('Batch execution', prompt)
        self.assertIn('ROLE TEXT\n\nTASK BODY', prompt)
        r = self.task('--type', 'batch')
        prompt = Path(r['task_path']).read_text()
        self.assertNotIn('ROLE TEXT', prompt)
        self.assertLess(prompt.index('## Batch execution'), prompt.rindex('TASK BODY'))
        self.task('--type', 'batch', '--agent', self.agent, rc=2)
        self.task('--type', 'unknown', rc=2)

    def test_agent_and_override(self):
        self.write_agent(description='testing', type='batch',
                         model=dict(name='agent-model', provider='anthropic', effort='low'))
        del self.env['FREEHAND_SESSION']
        r = self.task('--agent', self.agent)
        meta = r['execution']
        self.assertEqual((meta['model'], meta['provider'], meta['effort']), ('agent-model', 'anthropic', 'low'))
        self.assertEqual((meta['agent_path'], meta['type']), (str(self.agent), 'batch'))
        prompt = Path(r['task_path']).read_text()
        self.assertNotIn('agent-model', prompt)
        self.assertLess(prompt.index('## Batch execution'), prompt.index('ROLE TEXT'))
        self.assertLess(prompt.index('ROLE TEXT'), prompt.rindex('TASK BODY'))
        r = self.task('--agent', self.agent, '--model', 'explicit', '--provider', 'openai-responses', '--effort', 'high')
        meta = r['execution']
        self.assertEqual((meta['model'], meta['provider'], meta['effort']), ('explicit', 'openai-responses', 'high'))

    def test_json_validation(self):
        for bad in ('not JSON', '{}', '[]', '{"name":"x"}', '{"name":1,"prompt":"x"}',
                    '{"name":"a","name":"b","prompt":"x"}'):
            self.agent.write_text(bad)
            with self.assertRaises(ValueError):
                agents.load(self.agent)
        for field in (dict(type='other'), dict(extends='x'), dict(model=[]), dict(prompt=' '),
                      dict(model={'name':'x','temperature':0.2}), dict(permissions=None)):
            self.write_agent(**field)
            with self.assertRaises(ValueError):
                agents.load(self.agent)
        self.write_agent(permissions='rules.json')
        for bad in ({'include': None}, {'exclude':'src/**'}, {'include':[1]}, {'extra':[]}, {'include':['!x']}):
            self.policy.write_text(json.dumps(bad))
            with self.assertRaises(ValueError):
                agents.load(self.agent)
        self.assertFalse((self.root / 'out').exists())

    @unittest.skipUnless(YAML, 'optional PyYAML not installed')
    def test_markdown_equivalence(self):
        path = self.root / 'review.md'
        self.write_agent(type='batch', model={'name':'chosen'}, permissions='rules.json')
        self.policy.write_text('{"include":["src/**"]}')
        path.write_text('---\nname: reviewer\ntype: batch\nmodel: {name: chosen}\npermissions: rules.yaml\n---\nROLE TEXT')
        (self.root / 'rules.yaml').write_text('include:\n  - src/**\n')
        prompts = []
        for agent in (path, self.agent):
            data = agents.load(agent)
            self.assertEqual(data['model']['name'], 'chosen')
            prompts.append(agents.compose('test', data, data['type'], self.repo, False, 'Check agent'))
        self.assertEqual(*prompts)
        for field in ('name: duplicate', 'type: recursive', '<<: {type: batch}', 'model: []',
                      'description: [x]', 'model: {provider: anthropic}', 'model: !unsafe {}', 'model: *bad'):
            path.write_text(f'---\nname: reviewer\n{field}\n---\nROLE TEXT')
            with self.subTest(field=field), self.assertRaises(ValueError):
                agents.load(path)

    def test_policy_patterns(self):
        paths = {'src/read.c', 'src/deep/x.cc', 'src/.env.local', 'src/secrets/k', 'tests/a',
                 'docs/key', 'Makefile', 'sub/Makefile', 'credentials.json'}
        include = ['src/**', 'tests/*', '/Makefile']
        exclude = ['**/.env*', '**/secrets/**', '**/credentials.json']
        missed = {'docs/key', 'sub/Makefile', 'credentials.json'}
        hidden = {'src/.env.local', 'src/secrets/k', 'credentials.json'}
        for policy, denied in (({}, set()), ({'exclude': []}, set()), ({'include': []}, paths),
                               ({'include': include}, missed), ({'exclude': exclude}, hidden),
                               ({'include': include, 'exclude': exclude}, missed | hidden)):
            self.assertEqual(agents.denied(policy, paths), denied)

    def test_requires_hook(self):
        self.write_agent(permissions='rules.json')
        self.assertIn('rules.json', self.task('--agent', self.agent, rc=2))
        self.policy.write_text('{"include": 4}')
        self.assertIn('must be a list', self.task('--agent', self.agent, rc=2))
        self.policy.write_text('{}')
        self.assertIn('pre_bash', self.task('--agent', self.agent, rc=2))
        self.assertFalse((self.root / 'out').exists())

    @unittest.skipUnless(PARSER, 'optional Bash parser not installed')
    def test_policy_audit(self):
        from unittest.mock import patch
        with patch.dict(os.environ, self.env):
            hook.edit(True)
        self.env['DELEGATE_PYTHON'] = sys.executable
        sp.run(['git', 'init', '-q', self.repo], check=True)
        self.write_agent(permissions='rules.json')
        self.policy.write_text('{"include":["**"],"exclude":["new dir/**"]}')
        r = self.task('--agent', self.agent, task='MOCK_EDIT', rc=1)
        self.assertIn('outside agent path policy', r['unresolved_issues'][0])
        self.assertTrue((self.repo / 'new dir/one.txt').exists())  # audit, not a sandbox
        self.assertEqual(r['execution']['policy'], 'pre_bash')
        prompt = Path(r['task_path']).read_text()
        self.assertIn(str(self.repo), prompt)
        self.assertIn('new dir/**', prompt)
        self.policy.write_text('{}')  # edits after launch must not affect the snapshot
        (self.repo / 'link').symlink_to('new dir/one.txt')
        (self.repo / 'external').symlink_to(self.policy)
        access = self.call('check-access', r['task_id'], 'link', 'file.txt', 'new dir/one.txt', 'external', rc=1)
        self.assertEqual(access, {'link': False, 'file.txt': True, 'new dir/one.txt': False, 'external': False})
        self.call('check-access', r['task_id'], '../outside', rc=2)

    def test_foreground_compatibility(self):
        for removed in ('start', 'wait', 'status', 'cancel', 'list', '--allow-nested', '--max-parallel'):
            self.task(removed, rc=2)
        r = self.task('--type', 'batch', task='Check three independent inputs.')
        self.assertEqual(len(list((self.home / 'sessions').glob('mock-*'))), 1)
        self.assertEqual(json.loads(Path(r['result_path']).read_text()), r)
        self.assertEqual(self.call('list')[0]['task_id'], r['task_id'])

    def test_guard(self):
        from unittest.mock import patch
        with patch.dict(os.environ, self.env), session.exclusive(self.repo):
            self.assertIn('already in use', self.task('--read-only', rc=6))
        self.assertIn('pre_bash', self.task('--read-only', rc=2))

    def test_interrupt(self):
        p = sp.Popen([ROOT / 'scripts/delegate.sh', '--task', 'MOCK_SLEEP', '--cwd', self.repo,
                      '--freehand-bin', SOURCE / 'tests/mock/freehand-mock.sh', '--output-dir', self.root / 'out',
                      '--timeout', '15'], env=self.env, stdout=sp.PIPE, text=True)
        try:
            for _ in range(100):
                if (self.repo / 'sleep.pid').exists():
                    break
                time.sleep(.05)
            self.assertTrue((self.repo / 'sleep.pid').exists())
            p.terminate()
            output, _ = p.communicate(timeout=6)
            self.assertEqual(p.returncode, 5)
            self.assertEqual(json.loads(output)['status'], 'cancelled')
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()


if __name__ == '__main__':
    unittest.main(verbosity=2)

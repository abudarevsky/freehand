"""Whole requests through the CLI with a mock Freehand, no inference."""
import json
import os
import subprocess as sp
import sys
import time
import unittest
import unittest.mock
from pathlib import Path
from unittest.mock import patch

import configuration as fixture
import hook
import report

D = fixture.ROOT / 'scripts/delegate.sh'
MOCK = fixture.SOURCE / 'tests/mock/freehand-mock.sh'


class Sessions(unittest.TestCase):
    call = fixture.Configuration.call
    task = fixture.Configuration.task

    def setUp(self):
        fixture.Configuration.setUp(self)
        self.env['DELEGATE_PYTHON'] = sys.executable

    def reply(self, text, rc=0, *opts):
        with patch.dict(self.env, MOCK_REPLY=text):
            return self.task(*opts, rc=rc)

    def background(self, *args, reply='done'):
        p = sp.Popen([D, 'ask', '--freehand-bin', MOCK, '--cwd', self.repo, '--output-dir', self.root / 'out', *args],
                     env=dict(self.env, **({'MOCK_REPLY': reply} if reply else {})), text=True, stdin=sp.DEVNULL,
                     stdout=sp.PIPE, stderr=sp.PIPE)
        self.addCleanup(lambda: (p.poll() is None and p.kill(), p.communicate()))
        return p

    def test_any_reply_is_the_answer(self):
        for text in ('Three failures:\n- a.py:4', '{"summary": 5, "x": [1]}', '```delegate-result\n{broken',
                     'ünïcode "quoted" ``` text'):
            with self.subTest(text):
                r = self.reply(text)
                self.assertTrue(r['stdout'].startswith(text + '\n\n[' + r['task_id'] + ' completed, '), r['stdout'])
                self.assertEqual((r['summary'], r['issues']), (text, []))
                self.assertEqual(len(r['stdout'].rstrip().splitlines()), len(text.splitlines()) + 2)
        self.assertEqual(self.call('result', r['task_id']).stdout, r['stdout'])
        self.assertEqual(self.call('wait', r['task_id']).stdout, r['stdout'])
        self.assertEqual(r['token_usage'], dict(input=100, output=50, cached=20))

    def test_request_sources(self):
        body = '- may look like an option\nsecond $(touch PWNED) line'
        p = sp.run([D, 'ask', '--freehand-bin', MOCK, '--cwd', self.repo, '--output-dir', self.root / 'out'],
                   env=dict(self.env, MOCK_REPLY='ok'), input=body, text=True, capture_output=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        prompt = (self.root / 'out' / p.stderr.split()[1] / 'task.md').read_text()
        self.assertIn(body, prompt)
        self.assertIn('build, change or fix something, do it fully', prompt)
        self.assertFalse((self.repo / 'PWNED').exists())
        self.assertIn('empty request', self.task(task=None, rc=2))
        self.assertIn('empty', self.task(task='  ', rc=2))
        self.assertIn('not allowed with', self.task('--task-file', 'x', rc=2))
        self.assertIn('invalid choice', self.call('run', rc=2).stderr)
        self.assertIn('invalid working directory', self.task('--cwd', MOCK, rc=2))

    def test_problems_are_plain(self):
        r = self.reply('x' * 25000)
        self.assertIn('Answer cut at 20000 of 25000', r['stdout'])
        self.assertEqual(Path(r['answer_path']).read_text(), 'x' * 25000)
        self.assertIn(r['answer_path'], r['stdout'])
        for task in ('MOCK_FAIL', 'MOCK_NO_RESULT', 'MOCK_MALFORMED', 'MOCK_LIMIT'):
            with self.subTest(task):
                self.assertIn('NOT COMPLETED', self.task(task=task, rc=1)['stdout'])
        self.assertIn('without an answer', self.reply(' ', 1)['stdout'])
        r = self.task('--timeout', '1', task='MOCK_SLEEP', rc=4)
        self.assertIn('timed_out', r['stdout'])
        with patch.dict(self.env, FREEHAND_DELEGATE_DEPTH='1'):
            self.assertIn('nested', self.call('ask', 'x', rc=3).stderr)

    def test_changes_are_listed_with_and_without_git(self):
        for git in (False, True):
            with self.subTest(git=git):
                self.repo = self.root / f'repo{git}'
                self.repo.mkdir()
                if git:
                    sp.run(['git', 'init', '-q', self.repo], check=True)
                (self.repo / '.gitignore').write_text('new dir/\n')
                (self.repo / 'file.txt').write_text('dirty\n')
                r = self.task(task='MOCK_EDIT')
                self.assertEqual(r['modified_files'], ['file.txt'])
                self.assertIn('Files changed during this run: file.txt', r['stdout'])
                self.assertEqual(self.reply('ok')['modified_files'], [])

    def test_secrets_are_redacted(self):
        r = self.task('--env', 'MOCK_SECRET=private-credential-example', task='MOCK_SECRET')
        self.assertTrue(r['stdout'].startswith('[REDACTED]'))
        for path in Path(r['result_path']).parent.iterdir():
            self.assertNotIn('private-credential-example', path.read_text(), path.name)

    def test_queue_deadline_and_cancel(self):
        p = self.call('ask', '--freehand-bin', MOCK, '--cwd', self.repo, '--wait-timeout', '3', 'MOCK_SLEEP', rc=7)
        id = p.stderr.split()[1]
        self.assertIn('wait ' + id, p.stdout)
        self.assertEqual(self.call('list').stdout.split()[:2], [id, 'running'])
        self.assertIn('still running', self.call('wait', id, '--timeout', '1', rc=7).stdout)
        queued = self.background('next', reply='second')
        self.assertIn('waiting for earlier', queued.stderr.readline())
        self.assertIn(id + ' cancelled', self.call('cancel', id, rc=5).stdout)
        out, err = queued.communicate(timeout=60)
        self.assertEqual(queued.returncode, 0, err)
        self.assertTrue(out.startswith('second'))

    def test_interrupted_caller_loses_nothing(self):
        p = self.background('MOCK_SLEEP', reply=None)
        id = p.stderr.readline().split()[1]
        p.kill()
        p.wait()
        for _ in range(100):
            if (self.repo / 'sleep.pid').exists():
                break
            time.sleep(.05)
        self.assertEqual(self.call('list').stdout.split()[:2], [id, 'running'])
        with patch.dict(self.env, FREEHAND_SESSION=str(self.home / 'sessions/other')):
            self.assertIn('originating parent', self.call('result', id, rc=2).stderr)
            self.assertEqual(self.call('list').stdout, '')
        self.call('cancel', id, rc=5)

    def test_lost_worker(self):
        r = self.reply('ok')
        Path(r['result_path']).unlink()
        self.assertIn('Supervisor lost', self.call('wait', r['task_id'], rc=1).stdout)
        self.assertIn('NOT COMPLETED', self.call('result', r['task_id'], rc=1).stdout)

    def test_answers_of_earlier_versions_stay_readable(self):
        r = self.reply('ok')
        Path(r['result_path']).write_text(json.dumps(dict(
            task_id=r['task_id'], status='completed', execution_status='completed', summary='Old finding',
            findings=[], unresolved_issues=['x'], result_path=r['result_path'])))
        self.assertTrue(self.call('result', r['task_id']).stdout.startswith('Old finding\n'))

    @unittest.skipUnless(fixture.PARSER, 'install the optional hook parser')
    def test_read_only(self):
        self.assertIn('pre_bash', self.task('--read-only', rc=2))
        with patch.dict(os.environ, self.env):
            hook.edit(True)
        r = self.reply('seen', 0, '--read-only')
        self.assertEqual(r['execution']['policy'], 'pre_bash')
        self.assertIn('READ ONLY', Path(r['task_path']).read_text())
        self.assertIn('read-only request', self.task('--read-only', task='MOCK_EDIT', rc=1)['stdout'])

    @unittest.skipUnless(fixture.PARSER, 'install the optional hook parser')
    def test_declared_capacity_lets_only_readers_overlap(self):
        with patch.dict(os.environ, self.env):
            hook.edit(True)
        self.env['DELEGATE_MAX_PARALLEL'] = 'many'
        self.assertIn('integer from 1 to 8', self.task('--read-only', rc=2))
        del self.env['DELEGATE_MAX_PARALLEL']
        (self.home / 'delegate').mkdir(exist_ok=True)
        (self.home / 'delegate/parallel.json').write_text('{"max_parallel": 2}')
        ids = []
        for _ in range(2):
            p = self.call('ask', '--freehand-bin', MOCK, '--cwd', self.repo, '--read-only', '--wait-timeout', '2', 'MOCK_SLEEP', rc=7)
            ids.append(p.stderr.split()[1])
        try:
            for opts in (('--read-only',), ()):  # no third slot, and no writer beside readers
                self.assertRegex(self.task('--wait-timeout', '1', *opts, rc=6), 'in use')
        finally:
            for id in ids:
                self.call('cancel', id, rc=5)

    def test_missing_reply_comes_from_the_journal(self):
        journal = self.home / 'sessions/s1/log'
        journal.mkdir(parents=True)
        lines = [dict(kind='assistant', text='early'), dict(kind='tool_result'), dict(kind='assistant', text='Partial secret-1')]
        (journal / 'journal.jsonl').write_text('\n'.join(map(json.dumps, lines)) + '\n{"kind": "assis')
        out = self.root / 'task'
        out.mkdir()
        state = dict(task_id='t', title='t', parent_session=None, cwd='.', started_epoch=1, ended_epoch=2,
                     execution=dict(verified=False))
        (self.home / 'sessions/s1/config.json').write_text('{"provider": "p", "model": "m"}')
        session = '{"type":"session","schema":1,"id":"s1","resumed":false}\nnot json\n'
        redact = lambda data: data.replace(b'secret-1', b'[REDACTED]')
        for tail, rc, stop, status in (('', 141, 'timed_out', 'timed_out'), ('', 1, None, 'failed'),
                                       ('{"type":"result","status":"done","summary":""}\n', 0, None, 'completed')):
            with self.subTest(status):
                (out / 'events.jsonl').write_text(session + tail)
                r = report.assemble(out, state, rc, stop, home=self.home, redact=redact)
                self.assertEqual((r['status'], r['summary']), (status, 'Partial [REDACTED]'))
                self.assertIn('session journal', ' '.join(r['issues']))
        self.assertEqual(report.last_reply(self.home, '../s1', redact), '')


class Redaction(unittest.TestCase):
    def test_only_plausible_secrets_are_redacted(self):
        import session
        env = dict(MAX_THINKING_TOKENS='1', TOKEN_LIMIT='4096000', SECRET_MODE='off',
                   API_TOKEN='abcdef-123456', CUSTOM='k1')
        line = b'{"schema":1,"limit":4096000,"mode":"off"}'
        self.assertEqual(session.redactor(env, None)(line), line)
        self.assertEqual(session.redactor(env, 'CUSTOM')(b'abcdef-123456 k1'), b'[REDACTED] [REDACTED]')


class FakeMsvcrt:
    """Windows byte-range semantics: any overlap with another handle fails."""
    LK_NBLCK, LK_UNLCK = 1, 2

    def __init__(self):
        self.held, self.handles = {}, {}

    def open(self, number):
        handle = unittest.mock.Mock()
        handle.fileno.return_value = number
        handle.seek.side_effect = lambda offset: self.handles.__setitem__(number, offset)
        return handle

    def locking(self, number, mode, length):
        region = set(range(self.handles[number], self.handles[number] + length))
        if mode == self.LK_UNLCK:
            self.held[number] -= region
        elif any(region & other for other in self.held.values()):
            raise OSError('locked')
        else:
            self.held.setdefault(number, set()).update(region)


class WindowsLocks(unittest.TestCase):
    def test_readers_share_and_writers_exclude(self):
        import session
        fake = FakeMsvcrt()
        readers = [session.lock_range(fake, fake.open(i), True) for i in range(3)]
        self.assertEqual(readers, [(0, 1), (1, 1), (2, 1)])
        writer = fake.open(100)
        with self.assertRaises(OSError):
            session.lock_range(fake, writer, False)
        for number in range(3):
            fake.held[number].clear()
        self.assertEqual(session.lock_range(fake, writer, False), (0, session.SLOTS))
        with self.assertRaises(OSError):
            session.lock_range(fake, fake.open(101), True)


if __name__ == '__main__':
    unittest.main(verbosity=2)

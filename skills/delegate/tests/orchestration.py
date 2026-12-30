"""One mock worker at a time; disposable parent, registry, checkout and gate."""
import json
import os
import subprocess as sp
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import configuration as fixture
import hook

D = fixture.ROOT / 'scripts/delegate.sh'
MOCK = fixture.SOURCE / 'tests/mock/freehand-mock.sh'


class Workflow(unittest.TestCase):
    call = fixture.Configuration.call

    def setUp(self):
        fixture.Configuration.setUp(self)
        sp.run(['git', 'init', '-q', self.repo], check=True)
        self.env['DELEGATE_PYTHON'] = sys.executable
        self.gate = self.root / 'verify.sh'
        self.gate.write_text('test "$HOME" = "$TMPDIR" || exit 3\ngrep -q changed file.txt || exit 42\n')

    def launch(self, *args, task='TASK', cmd='run', rc=0):
        return self.call(cmd, '--freehand-bin', MOCK, '--cwd', self.repo, '--task', task, *args, rc=rc)

    def decide(self, id, *opts, verdict='accepted', rc=0):
        return self.call('decide', id, verdict, '--reason', 'Inspected the evidence', *opts, rc=rc)

    def test_completion_and_parent_authority(self):
        r = self.launch('--type', 'batch')
        id = r['task_id']
        self.assertEqual((r['execution_status'], r['acceptance_status'], r['worker_claim']),
                         ('completed', 'unverified', 'unreported'))
        self.assertTrue(r['evidence_recorded'])
        self.assertTrue(r['execution']['verified'])
        self.assertEqual(self.call('wait', id), r)
        self.assertEqual(len(list((self.home / 'sessions').glob('mock-*'))), 1)
        with patch.dict(self.env, FREEHAND_SESSION=str(self.home / 'sessions/other')):
            self.assertIn('originating parent', self.decide(id, rc=2))
        with patch.dict(self.env, FREEHAND_DELEGATE_DEPTH='1'):
            p = sp.run([D, 'decide', id, 'accepted', '--reason', 'worker'], env=self.env, capture_output=True)
            self.assertEqual(p.returncode, 3)
        self.assertEqual(self.decide(id)['acceptance_status'], 'accepted')
        self.assertEqual(self.call('result', id)['decision']['parent'], 'parent')
        self.decide(id, verdict='rejected', rc=2)

    def test_wait_deadline_not_task_timeout(self):
        r = self.launch('--wait-timeout', '1', '--timeout', '40', task='MOCK_SLEEP', rc=7)
        id = r['task_id']
        try:
            self.assertEqual(r['event'], 'wait_deadline')
            self.assertEqual(r['acceptance_status'], 'pending')
            if hasattr(os, 'pread'):
                self.assertTrue(r['session_id'].startswith('mock-'))
            self.assertEqual(self.call('list')[0]['task_id'], id)
            self.assertIn('already in use', self.launch(rc=6))
            self.decide(id, rc=6)
        finally:
            self.assertEqual(self.call('cancel', id)['execution_status'], 'cancelled')
        self.assertEqual(self.call('wait', id, rc=5)['acceptance_status'], 'unverified')
        self.decide(id, rc=2)

    def test_fan_out(self):
        role = ('--freehand-bin', MOCK, '--cwd', self.repo)
        with patch.dict(self.env, FREEHAND_HOME=str(self.home)):
            sp.run([D.parent / 'python.sh', D.parent / 'hook.py', 'install'], env=self.env, check=True,
                   capture_output=True)
        pilot = self.launch('--read-only')['task_id']
        files = []
        for i in range(3):
            files += ['--task-file', self.root / f'item{i}.md']
            (self.root / f'item{i}.md').write_text(f'Inspect item {i}')
        self.assertIn('is off', self.call('fan-out', '--pilot', pilot, *files, *role, rc=2))
        (self.home / 'delegate/parallel.json').write_text('{"max_parallel": 2}')
        refused = self.call('fan-out', '--pilot', pilot, *files, *role, rc=1)
        self.assertIn('accepted read-only pilot', refused['reason'])
        self.assertEqual(len(refused['not_started']), 3)
        self.decide(pilot)
        with patch.dict(self.env, DELEGATE_MAX_PARALLEL='1'):
            self.assertIn('is off', self.call('fan-out', '--pilot', pilot, *files, *role, rc=2))
        with patch.dict(self.env, DELEGATE_MAX_PARALLEL='many'):
            self.assertIn('integer from 1 to 8', self.call('fan-out', '--pilot', pilot, *files, *role, rc=2))
        r = self.call('fan-out', '--pilot', pilot, *files, *role)
        self.assertEqual((r['event'], len(r['finished']), r['not_started']), ('completed', 3, []))
        self.assertEqual({x['status'] for x in r['finished']}, {'completed'})
        # Slow workers really overlap, and a normal run cannot start beside them.
        for i in range(3):
            (self.root / f'item{i}.md').write_text(f'MOCK_SLEEP {i}')
        r = self.call('fan-out', '--pilot', pilot, '--wait-timeout', '4', *files, *role, rc=7)
        try:
            self.assertEqual((len(r['running']), len(r['not_started'])), (2, 1))
            self.assertIn('already in use', self.launch(rc=6))
        finally:
            for item in r['running']:
                self.call('cancel', item['task_id'])
        # One bad report stops the queue.
        for i in range(3):
            (self.root / f'item{i}.md').write_text(f'MOCK_FAIL {i}')
        r = self.call('fan-out', '--pilot', pilot, *files, *role, rc=1)
        self.assertEqual((r['event'], len(r['not_started'])), ('stopped', 1))

    def test_waiter_loss_and_recovery(self):
        p = sp.Popen([D, 'run', '--freehand-bin', MOCK, '--cwd', self.repo, '--output-dir', self.root / 'out',
                      '--task', 'MOCK_SLEEP', '--timeout', '30'], stdout=sp.PIPE, env=self.env)
        try:
            for _ in range(150):
                if (self.repo / 'sleep.pid').exists():
                    break
                time.sleep(.05)
            self.assertTrue((self.repo / 'sleep.pid').exists())
        finally:
            p.kill()
            self.assertEqual(p.communicate(timeout=4)[0], b'')
        id = self.call('list')[0]['task_id']
        try:
            running = self.call('status', id)
            self.assertEqual(running['execution_status'], 'running')
        finally:
            self.call('cancel', id)

    def test_execution_deadline_and_failure(self):
        launched = self.launch('--timeout', '1', cmd='start', task='MOCK_SLEEP')
        self.assertEqual(launched['execution_status'], 'pending')
        r = self.call('wait', launched['task_id'], '--timeout', '10', rc=4)
        self.assertEqual(r['execution_status'], 'timed_out')
        self.assertEqual(self.launch(task='MOCK_FAIL', rc=1)['execution_status'], 'failed')
        self.assertIn('missing', self.launch('--agent', 'missing', rc=2))

    def test_lost_worker_recovery(self):
        # Reconstruct a post-crash registry entry without actually orphaning a subprocess.
        r = self.launch()
        report = Path(r['result_path'])
        report.unlink()
        lost = self.call('wait', r['task_id'], rc=1)
        self.assertEqual((lost['event'], lost['execution_status']), ('worker_lost', 'failed'))
        self.assertEqual(self.call('result', r['task_id']), lost)

    def test_legacy_read_only(self):
        r = self.launch()
        report = Path(r['result_path'])
        out = report.parent
        (out / 'task.json').unlink()
        (out / 'state.json').write_text(json.dumps(dict(task_id=out.name, parent_session='parent',
                                         checkout=str(self.repo), state='completed', title='legacy')))
        original = json.dumps(dict(task_id=out.name, status='completed', acceptance='met'))
        report.write_text(original)
        normalized = self.call('result', out.name)
        self.assertEqual(normalized['worker_claim'], 'met')
        self.assertEqual(normalized['acceptance_status'], 'unverified')
        self.assertTrue(self.call('list')[0]['legacy'])
        self.decide(out.name, rc=2)
        self.assertEqual(report.read_text(), original)

    def test_intervention(self):
        r = self.launch(task='MOCK_INTERVENTION')
        self.assertEqual(r['event'], 'intervention')
        self.assertIn('Which', r['intervention'])
        self.decide(r['task_id'], rc=2)
        self.decide(r['task_id'], verdict='rejected')

    def test_failed_gate_and_changed_script(self):
        id = self.launch('--gate', self.gate)['task_id']
        self.assertIn('passing gate', self.decide(id, rc=2))
        self.assertEqual(self.call('gate', id, rc=1)['exit_code'], 42)
        self.assertIn('passing gate', self.decide(id, rc=2))
        self.gate.write_text('exit 0')
        self.assertIn('runner changed', self.call('gate', id, rc=2))
        self.decide(id, rc=2)

    def test_gate_stale_and_timeout(self):
        id = self.launch('--gate', self.gate, task='MOCK_EDIT')['task_id']
        self.assertEqual(self.call('gate', id)['status'], 'passed')
        self.assertEqual(self.call('status', id)['acceptance_status'], 'unverified')
        (self.repo / 'file.txt').write_text('mutated')
        self.assertIn('stale', self.decide(id, rc=2))
        self.gate.write_text('sleep 30')
        id = self.launch('--gate', self.gate)['task_id']
        self.assertEqual(self.call('gate', id, '--timeout', '1', rc=4)['status'], 'timed_out')
        self.decide(id, rc=2)

    @unittest.skipUnless(fixture.PARSER, 'install the optional hook parser')
    def test_independent_review_and_correction(self):
        with patch.dict(os.environ, self.env):
            hook.edit(True)
        first = self.launch('--require-review', '--gate', self.gate, task='MOCK_EDIT')
        id = first['task_id']
        self.call('gate', id)
        self.assertIn('independent review', self.decide(id, rc=2))
        review = self.launch('--review-of', id, task='MOCK_PARTIAL')
        self.assertNotEqual(review['session_id'], first['session_id'])
        prompt = Path(review['task_path']).read_text()
        self.assertIn('READ ONLY', prompt)
        self.assertNotIn('Claim met', prompt)
        self.assertTrue(review['evidence_recorded'])
        self.assertEqual(review['unresolved_issues'], ['second check blocked'])
        self.assertEqual(review['snapshot'], first['snapshot'])
        self.assertIn('unresolved findings', self.decide(id, '--review', review['task_id'], rc=2))
        self.decide(id, '--review', review['task_id'], verdict='rejected')
        corrected = self.launch('--correction-of', id, task='MOCK_EDIT')
        self.assertEqual(corrected['verification_policy'], first['verification_policy'])
        next_id = corrected['task_id']
        self.decide(next_id, rc=2)
        self.call('gate', next_id)
        self.assertIn('distinct', self.decide(next_id, '--review', review['task_id'], rc=2))
        check = self.launch('--review-of', next_id)
        self.assertEqual(self.decide(next_id, '--review', check['task_id'])['acceptance_status'], 'accepted')
        self.assertEqual(self.call('result', id)['acceptance_status'], 'rejected')

    def ask(self, *args, rc=0, reply=None, stdin=None):
        env = dict(self.env, **({'MOCK_REPLY': reply} if reply is not None else {}))
        r = sp.run([D, 'ask', '--freehand-bin', MOCK, '--cwd', self.repo, '--output-dir', self.root / 'out', *args], env=env, input=stdin or '',
                   text=True, capture_output=True, timeout=60)
        self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        return r

    def test_ask_returns_the_answer_itself(self):
        r = self.ask('How many failures?', reply='Three failures:\n- a.py:4')
        self.assertTrue(r.stdout.startswith('Three failures:\n- a.py:4\n\n[delegate-'), r.stdout)
        self.assertNotIn('changed', r.stdout)
        id = r.stderr.split()[1]
        # The same answer stays available, and a request can come from standard input.
        again = sp.run([D, 'result', id], env=self.env, text=True, capture_output=True)
        self.assertEqual(again.stdout, r.stdout)
        body = '- first line may look like an option\nsecond line'
        r = self.ask(reply='ok', stdin=body)
        full = json.loads((self.root / 'out' / r.stderr.split()[1] / 'result.json').read_text())
        self.assertIn(body, Path(full['task_path']).read_text())
        self.assertIn('Collect, do not update', Path(full['task_path']).read_text())
        self.assertNotIn('delegate-result', Path(full['task_path']).read_text())
        # Whatever the reply looks like, it is the answer.
        for reply in ('{"summary": 5, "x": [1]}', '```delegate-result\n{broken', 'ünïcode "quoted" ``` text'):
            self.assertTrue(self.ask('q', reply=reply).stdout.startswith(reply))

    def test_ask_reports_problems_plainly(self):
        r = self.ask('MOCK_EDIT')
        self.assertIn('Files changed during this run: file.txt', r.stdout)
        r = self.ask('q', reply='x' * 25000)
        self.assertIn('Answer cut at 20000 of 25000', r.stdout)
        self.assertEqual(Path(r.stdout.rsplit('all of it: ', 1)[1].splitlines()[0]).read_text(), 'x' * 25000)
        self.assertIn('NOT COMPLETED', self.ask('MOCK_FAIL', rc=1).stdout)
        self.assertIn('NOT COMPLETED', self.ask('MOCK_NO_RESULT', rc=1).stdout)
        self.assertIn('without an answer', self.ask('q', reply=' ', rc=1).stdout)
        self.assertIn('empty request', self.ask(rc=2).stderr)
        self.assertIn('use run', self.ask('q', '--require-review', rc=2).stderr)

    def test_ask_waits_its_turn_and_survives_a_deadline(self):
        r = self.ask('MOCK_SLEEP', '--wait-timeout', '3', rc=7)
        id = r.stderr.split()[1]
        self.assertIn('wait ' + id, r.stdout)
        queued = sp.Popen([D, 'ask', '--freehand-bin', MOCK, '--cwd', self.repo, 'next'],
                          env=dict(self.env, MOCK_REPLY='second'), text=True, stdin=sp.DEVNULL, stdout=sp.PIPE, stderr=sp.PIPE)
        self.assertIn('waiting for earlier', queued.stderr.readline())
        stopped = sp.run([D, 'cancel', id], env=self.env, text=True, capture_output=True, timeout=60)
        self.assertIn(id + ' cancelled', stopped.stdout)
        out, err = queued.communicate(timeout=60)
        self.assertEqual(queued.returncode, 0, err)
        self.assertTrue(out.startswith('second'))

    def prove(self, id, findings, *args, rc=0, **extra):
        body = dict(summary='Checked', findings=findings, **extra)
        with patch.dict(self.env, MOCK_REPLY='```delegate-result\n' + json.dumps(body) + '\n```'):
            return self.call('run', '--assert', id, '--freehand-bin', MOCK, *args, rc=rc)

    def test_acceptance_is_proved_in_a_separate_session(self):
        for git in (True, False):
            with self.subTest(git=git):
                if not git:
                    self.repo = self.root / 'plain'
                    self.repo.mkdir()
                    (self.repo / '.gitignore').write_text('build/\n')
                criteria = self.root / 'criteria.md'
                criteria.write_text('# Phase 1\n- C1: Rows are exported\n  including filtered ones\n**C2**: Bad paths fail\n')
                first = self.launch('--acceptance', criteria, task='MOCK_EDIT')
                id = first['task_id']
                self.assertEqual(first['verification_policy']['acceptance'], ['C1', 'C2'])
                self.assertIn('file.txt', first['modified_files'])
                self.assertIn('C1: Rows are exported including filtered ones', Path(first['task_path']).read_text())
                self.assertIn('independent review', self.decide(id, rc=2))
                (self.repo / 'build').mkdir(exist_ok=True)
                if git:
                    (self.repo / '.git/info/exclude').write_text('build/\n')
                (self.repo / 'build/out').write_text(str(time.time()))  # ignored output is not a change

                ok = dict(id='C1', verdict='confirmed', description='Exported 3 of 3', evidence=['run: exit 0'])
                bad = dict(id='c2', verdict='contradicted', description='x' * 900, evidence=['run: exit 0, no error'])
                r = self.prove(id, [ok, bad])
                self.assertEqual(r['assertions'], {'C1': 'confirmed', 'C2': 'contradicted'})
                self.assertEqual([f['id'] for f in r['open']], ['c2'])
                self.assertLess(len(json.dumps(r)), 2500)
                self.assertNotIn('verification_policy', r)
                full = json.loads(Path(r['result_path']).read_text())
                self.assertEqual(len(full['findings'][1]['description']), 900)
                self.assertIn('Bad paths fail', (Path(r['result_path']).parent / 'task.md').read_text())
                self.assertIn('C2 contradicted', self.decide(id, '--review', r['task_id'], rc=2))
                self.decide(id, '--review', r['task_id'], verdict='rejected')

                fixed = self.launch('--correction-of', id, task='MOCK_EDIT')['task_id']
                r = self.prove(fixed, [ok])
                self.assertEqual(r['assertions']['C2'], 'unverified')  # silence is not proof
                self.assertIn('C2 unverified', self.decide(fixed, '--review', r['task_id'], rc=2))
                self.decide(fixed, '--review', r['task_id'], '--checked', 'Ran the bad path; it failed as required')
                self.assertEqual(self.call('result', fixed)['decision']['settled_by_parent'], ['C2 unverified'])

                third = self.launch('--acceptance', criteria)['task_id']
                good = dict(bad, verdict='confirmed')
                r = self.prove(third, [ok, good, dict(bad, id='N1', verdict='new')])
                self.assertIn('N1 new', self.decide(third, '--review', r['task_id'], rc=2))
                r = self.prove(third, [ok, good])
                self.assertEqual(r['open'], [])
                self.decide(third, '--review', r['task_id'])

    def test_assertion_session_must_not_change_the_work(self):
        criteria = self.root / 'criteria.md'
        criteria.write_text('no ids here')
        self.assertIn('unique IDs', self.launch('--acceptance', criteria, rc=2))
        self.assertIn('without --acceptance', self.prove(self.launch('--require-review')['task_id'], [], rc=2))
        criteria.write_text('C1: Works')
        id = self.launch('--acceptance', criteria)['task_id']
        r = self.call('run', '--assert', id, '--freehand-bin', MOCK, '--task', 'MOCK_EDIT', rc=1)
        self.assertIn('changed during review: file.txt', ' '.join(r['unresolved_issues']))
        self.assertIn('stale', self.prove(id, [], rc=2))

    @unittest.skipUnless(fixture.PARSER, 'install the optional hook parser')
    def test_guard_and_audit(self):
        id = self.launch('--require-review')['task_id']
        self.assertIn('pre_bash', self.launch('--review-of', id, rc=2))
        with patch.dict(os.environ, self.env):
            hook.edit(True)
        r = self.launch('--review-of', id, task='MOCK_EDIT', rc=1)
        self.assertIn('read-only', r['unresolved_issues'][0])
        self.assertIn('stale', self.launch('--review-of', id, rc=2))


if __name__ == '__main__':
    unittest.main(verbosity=2)

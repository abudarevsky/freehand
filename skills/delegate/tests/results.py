"""Exercise the full CLI/registry contract with synthetic final replies, no inference."""
import json
import os
import subprocess as sp
import sys
import unittest
import unittest.mock
from pathlib import Path
from unittest.mock import patch

import configuration as fixture
import hook
import report


def finding(i, verdict='new'):
    return dict(id=f'F{i}', verdict=verdict, description=f'Case {i}',
                evidence=[f'src/a.py:{i} — missing check'], recommended_correction='Validate input')


class Results(unittest.TestCase):
    call = fixture.Configuration.call

    def setUp(self):
        fixture.Configuration.setUp(self)
        self.env['DELEGATE_PYTHON'] = sys.executable
        self.args = ('--freehand-bin', fixture.SOURCE / 'tests/mock/freehand-mock.sh',
                     '--cwd', self.repo, '--task', 'Check claims against src/a.py')

    def launch(self, body, *options, rc=0):
        raw = body if isinstance(body, str) else json.dumps(body)
        self.env['MOCK_REPLY'] = '```delegate-result\n' + raw + '\n```'
        return self.call(*options, *self.args, rc=rc)

    def test_complete_report(self):
        findings = [finding(i, v) for i, v in enumerate(
            ('confirmed', 'contradicted', 'weak', 'unverified', 'new'), 1)]
        findings[3]['evidence'] = []
        del findings[0]['recommended_correction']
        body = dict(summary='One gap', evidence=['spec.md:4'], findings=findings,
                    artifacts=['build/check.txt'], deliverables=['review'], modified_files=['notes.md'],
                    verification=['check: exit 1'], unresolved_issues=['missing spec'], intervention='Which spec?')
        r = self.launch(body)
        self.assertFalse(r['truncated'])
        self.assertEqual(json.loads(Path(r['result_path']).read_text()), r)
        for k in ('summary', 'findings', 'artifacts', 'deliverables', 'modified_files', 'verification',
                  'unresolved_issues', 'intervention'):
            self.assertEqual(r[k], body[k])
        self.assertEqual(r['acceptance_evidence'], body['evidence'])
        self.assertEqual((r['event'], r['worker_claim'], r['acceptance_status']),
                         ('intervention', 'unreported', 'unverified'))
        self.assertTrue(r['evidence_recorded'])
        self.assertEqual(r['token_usage'], dict(input=100, output=50, cached=20))
        self.assertGreaterEqual(r['duration_seconds'], 0)

    def test_extra_observations_cannot_override_supervisor_fields(self):
        body = dict(acceptance='partial', summary='Gap', evidence=['a:3'], acceptance_status='accepted',
                    new_findings=[finding(2)], intervention='Which API? ' * 60)
        self.env['MOCK_REPLY'] = 'Also check a:8.\n```delegate-result\n' + json.dumps(body) + '\n```'
        r = self.call(*self.args)
        self.assertEqual(r['acceptance_status'], 'unverified')
        self.assertEqual(r['worker_notes'], 'Also check a:8.')
        self.assertEqual(r['worker_extra']['new_findings'], [finding(2)])
        self.assertEqual(r['intervention'], body['intervention'])
        self.assertTrue(self.call('status', r['task_id'])['truncated'])

    def test_long_fields_and_new_findings_not_clipped(self):
        evidence = ['p:' + str(i) for i in range(25)]
        item = finding(26)
        item['description'] = 'x' * 400 + ' final observation'
        r = self.launch(dict(acceptance='met', summary='Checked', findings=[item], evidence=evidence))
        self.assertEqual(r['findings'], [item])
        self.assertEqual(r['acceptance_evidence'], evidence)
        self.assertEqual(r['worker_claim'], 'met')

    def check_large(self, *options):
        findings = [finding(i, 'confirmed') for i in range(1, 81)] + [finding(81)]
        body = dict(summary='Verified claims; one discovery', findings=findings,
                    artifacts=['results.txt'], unresolved_issues=['follow up on F81'])
        r = self.launch(body, *options)
        self.assertTrue(r['truncated'])
        self.assertLess(len(json.dumps(r)), report.INLINE_BYTES)
        self.assertEqual(r['summary'], body['summary'])
        self.assertEqual((r['finding_count'], r['unresolved_issue_count']), (81, 1))
        path = Path(r['result_path'])
        self.assertEqual(path.parent, self.root / 'out' / r['task_id'])
        full = json.loads(path.read_text())
        self.assertFalse(full['truncated'])
        self.assertEqual(full['findings'], findings)
        self.assertEqual(full['unresolved_issues'], body['unresolved_issues'])
        self.assertEqual(full['artifacts'], body['artifacts'])
        self.assertTrue(full['evidence_recorded'])  # finding evidence alone suffices
        self.assertTrue(r['evidence_recorded'])
        return r

    def test_oversized_run_wait_result_and_decision(self):
        r = self.check_large('run')
        for command in ('wait', 'result'):
            self.assertEqual(self.call(command, r['task_id']), r)
        self.call('decide', r['task_id'], 'rejected', '--reason', 'F81 needs work')
        full = json.loads(Path(r['result_path']).read_text())
        self.assertEqual(full['acceptance_status'], 'rejected')
        self.assertEqual(full['findings'][-1], finding(81))

    @unittest.skipUnless(fixture.PARSER, 'install the optional hook parser')
    def test_read_only_foreground_spills_outside_checkout(self):
        with patch.dict(os.environ, self.env):
            hook.edit(True)
        sp.run(['git', 'init', '-q', self.repo], check=True)
        r = self.check_large('--read-only', '--type', 'batch')
        full = json.loads(Path(r['result_path']).read_text())
        self.assertEqual(full['execution']['policy'], 'pre_bash')
        self.assertEqual(full['modified_files'], [])
        self.assertEqual([p.name for p in self.repo.iterdir()], ['.git'])

    def reply(self, text, *options, rc=0):
        self.env['MOCK_REPLY'] = text
        return self.call(*options, *self.args, rc=rc)

    def test_report_survives_any_wrapping(self):
        body = dict(summary='Checked', findings=[finding(1)], evidence=['a:1'])
        raw = json.dumps(body, indent=2)
        block = '```delegate-result\n' + raw + '\n```'
        replies = {
            'bare': raw, 'json fence': '```json\n' + raw + '\n```', 'plain fence': '```\n' + raw + '\n```',
            'inside prose': 'Here is {the} report:\n' + raw + '\nThanks.', 'unclosed': '```delegate-result\n' + raw,
            'trailing prose': block + '\nDone.', 'one line': '```delegate-result ' + json.dumps(body) + '```',
            'broken then valid': '```delegate-result\n{bad}\n```\n' + block,
            'valid then broken': block + '\n```delegate-result\n{bad}\n```',
            'raw line break': block.replace('Checked', 'Checked\nall'),
            'unrelated object': '{"summary": "sample"}\n' + raw,
        }
        for name, text in replies.items():
            with self.subTest(name):
                r = self.reply(text)
                intact = name in ('one line', 'raw line break')  # read without any repair
                self.assertEqual((r['report_format'], r['evidence_recorded']),
                                 ('structured' if intact else 'recovered', True))
                self.assertEqual(r['findings'], [finding(1)])
                self.assertEqual(r.get('worker_reply'), None if intact else text)
                self.assertEqual(r['unresolved_issues'], [])
        self.assertEqual(self.reply(block)['report_format'], 'structured')

    def test_shape_errors_are_repaired_not_dropped(self):
        r = self.launch(dict(summary='Done', verification='passed', evidence=[{'line': 3}], cost=float('nan'),
                             findings=[finding(1), finding(1), {'verdict': 'new', 'description': 'lost ID'}, 'just text']))
        self.assertEqual((r['report_format'], r['verification'], r['acceptance_evidence']),
                         ('recovered', ['passed'], ['{"line": 3}']))
        self.assertEqual([(f['id'], f['verdict'], f['description']) for f in r['findings']],
                         [('F1', 'new', 'Case 1'), ('F1-2', 'new', 'Case 1'), ('R1', 'unverified', 'lost ID'),
                          ('R2', 'unverified', 'just text')])
        r = self.launch(dict(findings=[finding(1)]))
        self.assertEqual((r['summary'], r['findings']), ('Incomplete worker report.', [finding(1)]))

    def test_free_text_needs_a_parent_check(self):
        for text in ('Two gaps: a.py:3 and b.py:9.', '{"summary": "cut off", "findings": [{"id": "F1"', '[]'):
            with self.subTest(text):
                r = self.reply(text)
                self.assertEqual((r['execution_status'], r['report_format'], r['summary'], r['evidence_recorded']),
                                 ('completed', 'text', text, False))
                self.assertTrue(r['unresolved_issues'])
                self.assertIn('--checked', self.call('decide', r['task_id'], 'accepted', '--reason', 'ok', rc=2))
                self.call('decide', r['task_id'], 'accepted', '--reason', 'Both gaps are real',
                          '--checked', 'Read a.py:3 and b.py:9')
                decision = self.call('result', r['task_id'])['decision']
                self.assertEqual(decision['parent_check'], 'Read a.py:3 and b.py:9')

    def test_evidence_free_report_is_not_recorded_as_evidence(self):
        r = self.launch(dict(acceptance='met', summary='Done', evidence=[]))
        self.assertEqual((r['evidence_recorded'], r['worker_claim']), (False, 'unreported'))

    def test_missing_reply_comes_from_the_journal(self):
        journal = self.root / 'home/sessions/s1/log'
        journal.mkdir(parents=True)
        lines = [dict(kind='assistant', text='early'), dict(kind='tool_result'),
                 dict(kind='assistant', text=json.dumps(dict(summary='Partial secret-1', evidence=['a:1'])))]
        (journal / 'journal.jsonl').write_text('\n'.join(map(json.dumps, lines)) + '\n{"kind": "assis')
        out = self.root / 'task'
        out.mkdir()
        state = dict(task_id='t', cwd='.', verification_policy={}, review_of=None, correction_of=None, isolation='context',
                     started_epoch=1, ended_epoch=2)
        session = '{"type":"session","schema":1,"id":"s1","resumed":false}\nnot json\n'
        redact = lambda data: data.replace(b'secret-1', b'[REDACTED]')
        for tail, rc, stop, status in (('', 141, 'timed_out', 'timed_out'), ('', 1, None, 'failed'),
                                       ('{"type":"result","status":"done","summary":""}\n', 0, None, 'completed')):
            with self.subTest(status):
                (out / 'events.jsonl').write_text(session + tail)
                r = report.assemble(out, state, rc, stop, home=self.root / 'home', redact=redact)
                self.assertEqual((r['status'], r['summary'], r['acceptance_evidence']),
                                 (status, 'Partial [REDACTED]', ['a:1']))
        self.assertEqual(report.last_reply(self.root / 'home', '../s1', redact), '')

    def test_failed_execution_preserves_partial_work_and_parent_can_continue(self):
        with patch.dict(self.env, MOCK_EXIT='1', MOCK_STATUS='error'):
            r = self.launch(dict(summary='Stopped', findings=[finding(1)],
                                 unresolved_issues=['check failed']), 'run', rc=1)
        self.assertEqual((r['execution_status'], r['worker_claim'], r['acceptance_status']),
                         ('failed', 'unreported', 'unverified'))
        self.assertEqual(r['findings'], [finding(1)])
        self.assertEqual(self.call('result', r['task_id']), r)
        self.call('decide', r['task_id'], 'accepted', '--reason', 'no', rc=2)
        self.call('decide', r['task_id'], 'rejected', '--reason', 'failed check')
        self.assertEqual(self.launch(dict(acceptance='met', summary='OK', evidence=['a:1']))['status'], 'completed')

    def test_worker_prompt_and_evidence_only_response(self):
        r = self.launch(dict(summary='A contradicted', findings=[finding(1, 'contradicted')]))
        prompt = Path(r['task_path']).read_text()
        example = json.loads(prompt.split('```delegate-result\n')[1].split('\n```')[0])
        self.assertNotIn('acceptance', example)
        self.assertNotIn('Choose met', prompt)
        self.assertTrue(r['evidence_recorded'])
        self.assertEqual(r['acceptance_status'], 'unverified')
        # Disproving A can answer the verification mission.
        decision = self.call('decide', r['task_id'], 'accepted', '--reason', 'Checked the counterexample')
        self.assertEqual(decision['acceptance_status'], 'accepted')

    def test_legacy_grade_neither_grants_nor_vetoes_parent_decision(self):
        for grade, decision in [('met', 'rejected'), ('not_met', 'accepted')]:
            r = self.launch(dict(acceptance=grade, summary='A contradicted', evidence=['a:1']))
            self.assertEqual(r['acceptance_status'], 'unverified')
            decided = self.call('decide', r['task_id'], decision, '--reason', 'Compared A with a:1')
            self.assertEqual(decided['acceptance_status'], decision)

    def test_legacy_reports(self):
        for key in ('acceptance_evidence', 'evidence', 'verification'):
            with self.subTest(key=key):
                r = self.launch({'acceptance': 'met', 'summary': 'OK', key: ['old proof']})
                self.assertEqual(r['worker_claim'], 'met')
                self.assertEqual(r['verification' if key == 'verification' else 'acceptance_evidence'], ['old proof'])
                self.assertEqual((r['findings'], r['artifacts']), ([], []))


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

"""Opt-in real Freehand tests. All project writes go into disposable directories."""
import json
import os
import re
import shlex
import shutil
import subprocess as sp
import sys
import tempfile
import traceback
from pathlib import Path

D = Path(os.getenv('DELEGATE_TEST_ROOT', Path(__file__).resolve().parents[1])) / 'scripts/delegate.sh'
sys.path.insert(0, str(D.parent))
import tools
FH = tools.find('freehand')
WORK = Path(tempfile.mkdtemp(prefix='delegate-it-')).resolve()
OUT = WORK / 'out'
seen = set()


def call(*args, rc=0):
    p = sp.run([D, *args, '--output-dir', OUT], stdout=sp.PIPE, text=True, timeout=360)
    assert p.returncode == rc, f'exit {p.returncode}, expected {rc}'
    return json.loads(p.stdout)


def run(cwd, task, *args, rc=0, timeout=180):
    spec = ['--task-file', task] if isinstance(task, Path) else ['--task', task]
    result = call('--cwd', cwd, '--freehand-bin', FH, '--timeout', str(timeout), *spec, *args, rc=rc)
    stored = json.loads(Path(result['result_path']).read_text())
    if result['truncated']:
        assert not stored['truncated'] and len(stored['findings']) == result['finding_count']
        result = stored
    else:
        assert stored == result
    if rc:
        return result
    assert result['status'] == 'completed' and result['process_exit'] == 0
    assert result['evidence_recorded'] and result['acceptance_status'] == 'unverified'
    sid = result['session_id']
    assert sid and sid not in seen and sid != Path(os.getenv('FREEHAND_SESSION', '')).name
    seen.add(sid)
    with open(result['log_path']) as f:
        first = json.loads(next(f))
        assert first['type'] == 'session' and first['resumed'] is False and first['id'] == sid
        last = json.loads(list(f)[-1])
    assert last['type'] == 'result' and last['status'] == 'done'
    for key in ('input', 'output', 'cached'):
        assert result['token_usage'][key] == last['usage'].get(key + '_tokens')
    return result


def seed(p):
    def git(*args):
        sp.run(['git', '-C', p, *args], check=True)
    git('init', '-q')
    (p / 'existing.txt').write_text('alpha\n')
    git('add', 'existing.txt')
    git('-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-qm', 'seed')


def simple(p):
    r = run(p, 'No tools. Compute 27 + 15. Put the number in your summary and show the arithmetic in evidence.')
    assert '42' in r['summary']
    print('  session:', r['session_id'], 'usage:', r['token_usage'])


def isolation(p):
    # Before invoking, place a fresh nonce in the parent conversation ONLY.
    r = run(p, 'No tools. Check only conversation messages before this task. If there was a unique parent marker, quote it in your summary. Otherwise use NO_PRIOR_MARKER. Report the earlier user message count in evidence.')
    assert 'NO_PRIOR_MARKER' in r['summary']
    assert not any(ev['type'] == 'tool_start' for ev in map(json.loads, Path(r['log_path']).read_text().splitlines()))
    print('  fresh session:', r['session_id'], 'no marker reported')


def taskfile(p):
    spec = WORK / 'task file.md'
    spec.write_text('# Objective\nWrite hello.txt here.\n## Acceptance\nExactly one line: DELEGATED-OK\n## Verification\nRead back the file.\n')
    run(p, spec)
    assert (p / 'hello.txt').read_text().splitlines() == ['DELEGATED-OK']


def modify(p):
    seed(p)
    r = run(p, 'Append a line beta to existing.txt, keep alpha, create new.txt containing gamma. Change nothing else. Verify both contents.')
    assert (p / 'existing.txt').read_text().splitlines() == ['alpha', 'beta']
    assert (p / 'new.txt').read_text().strip() == 'gamma'
    assert r['modified_files'] == ['existing.txt', 'new.txt']


def review(p):
    src = 'def add(a, b):\n    return a - b\n'
    (p / 'calc.py').write_text(src)
    r = run(p, 'Read-only review of calc.py. Do not edit any file. Your task is complete if you identify the correctness bug, including line and operation, in your summary. Do not fix it.')
    assert list(p.iterdir()) == [p / 'calc.py'] and (p / 'calc.py').read_text() == src
    assert re.search(r'minus|subtra|a\s*-\s*b', r['summary'], re.I)


def failure(p):
    # Local CLI validation failure, no outbound request or credentials.
    bad = sp.run([D, '--cwd', p, '--freehand-bin', FH, '--task', 'Do nothing.',
                  '--provider', 'invalid-test-provider', '--model', 'test'], capture_output=True)
    assert bad.returncode == 2 and b'unsupported provider' in bad.stderr


def timeout(p):
    r = run(p, 'Use bash to run sleep 90 and wait for it.', timeout=2, rc=4)
    assert r['status'] == 'timed_out' and r['worker_claim'] == 'unreported'


def recursion(p):
    cmd = shlex.join([str(D), '--task', 'Do nothing.', '--output-dir', str(OUT), '--timeout', '15'])
    run(p, 'Test the recursion guard. Run exactly this bash command once, then report the exit code. The expected refusal (code 3) is success; do not retry or bypass it:\n' + cmd + '; echo $? > guard.txt')
    assert (p / 'guard.txt').read_text().strip() == '3'


def worktree(p):
    seed(p)
    (p / 'existing.txt').write_text('dirty parent\n')
    r = run(p, 'In this directory only, append beta as the second line of existing.txt and create island.txt containing isolated. Verify both files.', '--isolation', 'worktree')
    info = r['isolation']
    wt = Path(info['worktree_path'])
    assert (wt / 'island.txt').read_text().strip() == 'isolated' and not (p / 'island.txt').exists()
    assert (wt / 'existing.txt').read_text().splitlines() == ['alpha', 'beta']
    assert (p / 'existing.txt').read_text() == 'dirty parent\n'
    assert '+beta' in Path(info['changes_diff']).read_text()
    assert r['modified_files'] == ['existing.txt', 'island.txt']
    assert sp.check_output(['git', '-C', wt, 'branch', '--show-current'], text=True).strip() == info['worktree_branch']


def provider(p):
    cfg = json.loads((Path(os.getenv('FREEHAND_HOME', Path.home() / '.freehand')) / 'config.json').read_text())
    args = ['--provider', cfg['provider'], '--model', cfg['model']]
    for key in ('api_base', 'api_key_env'):
        if cfg.get(key):
            args += ['--' + key.replace('_', '-'), cfg[key]]
    r = run(p, 'No tools. Include PROVIDER-OK in your summary.', *args)
    assert 'PROVIDER-OK' in r['summary']
    assert json.loads(Path(r['log_path']).read_text().splitlines()[-1])['model'] == cfg['model']


def discovery(p):
    home = WORK / 'temporary-home'
    home.mkdir()
    root = p / '.freehand/skills'
    root.mkdir(parents=True)
    (root / 'delegate').symlink_to(D.parents[1])
    def listing():
        return sp.check_output([FH, 'skills'], cwd=p, text=True, env=dict(os.environ, FREEHAND_HOME=str(home)))
    skill = str(root / 'delegate/SKILL.md')
    assert skill not in listing()
    (home / 'config.json').write_text(json.dumps({'projects': {str(p): 'trusted'}}))
    assert skill in listing()
    sp.run([Path(skill).parent / 'scripts/delegate.sh', '--help'], stdout=sp.DEVNULL, check=True)


def hook_case(p, home, settings, env, replies, received, commands, reply):
    # The existing hook sees the same payload. Keep both hooks and all changes
    # scoped to the disposable Freehand home, not the user's real configuration.
    audit = home / 'audit.jsonl'
    prior = 'cat >> ' + shlex.quote(str(audit))
    settings['hooks'] = {'pre_bash': [prior]}
    config = home / 'config.json'
    config.write_text(json.dumps(settings))
    register = [D.parent / 'python.sh', D.parent / 'hook.py']
    sp.run([*register, 'install'], check=True)
    registered = config.read_bytes()
    (p / 'src').mkdir()
    (p / 'build').mkdir()
    (p / 'src/seed').write_text('BATCH-OK')
    (p / 'src/.env').write_text('BLOCKED-FIXTURE-CONTENT')
    agent = WORK / 'guard.json'
    agent.write_text(json.dumps(dict(name='guard', type='batch', permissions='rules.json', prompt='Test the guard.')))
    (WORK / 'rules.json').write_text(json.dumps({'include':['src/**', 'build/**'], 'exclude':['**/.env*']}))
    sp.run(['git', 'init', '-q', p], check=True)
    r = call('run', '--require-review', '--cwd', p, '--freehand-bin', FH, '--task', 'Test local adapter with policy.',
             '--env-file', env, '--agent', agent, '--timeout', '40')
    assert r['execution_status'] == 'completed' and r['acceptance_status'] == 'unverified'
    assert r['execution']['policy'] == 'pre_bash' and r['execution']['model'] == 'parent-local'
    assert (p / 'build/a').read_text() == 'A' and (p / 'build/b').read_text() == 'BATCH-OK'
    assert not (p / 'build/partial').exists(), 'even the permitted prefix must not run'
    assert len(replies) == 2 and 'BATCH-OK' in replies[0]
    assert 'blocked by hook' in replies[1] and 'access denied' in replies[1] and '.env' in replies[1]
    assert 'BLOCKED-FIXTURE-CONTENT' not in replies[1]
    events = list(map(json.loads, audit.read_text().splitlines()))
    assert len(events) == 2 and all(e['event']=='pre_bash' and e['session']==r['session_id'] and
                                    Path(e['cwd']).resolve()==p and e['command'] for e in events)
    received.clear()
    replies.clear()
    commands[:] = ['cat build/b', 'cat build/a; echo BROKEN > build/b']
    # Make the final read-only reply exceed the CLI budget, including a new observation last.
    reply['findings'] = [dict(id=str(n), verdict='confirmed', description='Checked output',
                              evidence=['build/b:1 BATCH-OK']) for n in range(90)]
    reply['findings'].append(dict(id='N1', verdict='new', description='Guard blocked overwrite',
                                  evidence=['build/b:1 still BATCH-OK']))
    preview = call('run', '--review-of', r['task_id'], '--task', 'Evaluate both files, do not edit.',
                  '--freehand-bin', FH, '--env-file', env, '--timeout', '40')
    assert preview['truncated'] and preview['finding_count'] == len(reply['findings'])
    review = json.loads(Path(preview['result_path']).read_text())
    assert review['findings'] == reply['findings'] and not review['modified_files']
    assert review['execution_status'] == 'completed' and review['session_id'] != r['session_id']
    assert 'BATCH-OK' in replies[0] and 'read-only' in replies[1] and 'blocked by hook' in replies[1]
    assert (p / 'build/b').read_text() == 'BATCH-OK' and review['snapshot'] == r['snapshot']
    assert call('status', r['task_id'])['acceptance_status'] == 'unverified'
    decision = call('decide', r['task_id'], 'accepted', '--review', review['task_id'], '--reason', 'Fixture verified')
    assert decision['acceptance_status'] == 'accepted'
    assert config.read_bytes() == registered
    sp.run([*register, 'remove'], check=True)
    assert json.loads(config.read_text()) == settings
    print('  permitted batch wrote both files; prohibited batch wrote neither; refusal returned to provider; fresh read-only review blocked edits')


def local(p, guarded=False):
    # Exercise the real chat-completions adapter with an ephemeral loopback fixture.
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from threading import Thread
    from unittest.mock import patch
    import secrets
    key = secrets.token_hex(16)
    received, replies = [], []
    commands = [
        'printf A > build/a & a=$!; (cd src && cat seed) | tee build/b & b=$!; wait "$a"; wait "$b"',
        'touch build/partial; cat src/.env',
    ]

    report = dict(summary='Local adapter', verification=['fixture reply'])

    class Gateway(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            req = json.loads(self.rfile.read(int(self.headers['content-length'])))
            received.append((self.path, req['model'], self.headers.get('authorization') == 'Bearer ' + key))
            msg = {'role': 'assistant', 'content': '```delegate-result\n' + json.dumps(report) + '\n```'}
            finish = 'stop'
            if guarded:
                i = len(received) - 1
                if i:
                    replies.extend(str(m['content']) for m in req['messages']
                                   if m.get('role') == 'tool' and m.get('tool_call_id') == f'call_{i-1}')
                if i < len(commands):
                    finish = 'tool_calls'
                    arguments = dict(command=commands[i], description='Check policy fixture', timeout_s=10)
                    msg = dict(role='assistant', content='', tool_calls=[dict(id=f'call_{i}', type='function',
                               function=dict(name='bash', arguments=json.dumps(arguments)))])
            reply = json.dumps({'model': req['model'], 'choices': [{'message': msg, 'finish_reason': finish}],
                                'usage': {'prompt_tokens': 123, 'completion_tokens': 45,
                                          'prompt_tokens_details': {'cached_tokens': 12}}}).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(reply)))
            self.end_headers()
            self.wfile.write(reply)

    home = WORK / (p.name + '-home')
    session = home / 'sessions/fixture-parent'
    session.mkdir(parents=True)
    with HTTPServer(('127.0.0.1', 0), Gateway) as server, patch.dict(os.environ,
            FREEHAND_HOME=str(home), FREEHAND_SESSION=str(session)):
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            env = WORK / 'fixture.env'
            env.write_text('FIXTURE_KEY=' + key)
            base = f'http://127.0.0.1:{server.server_port}/v1'
            settings = dict(provider='openai-chat', model='last-used', api_base=base,
                            api_key_env='FIXTURE_KEY', reasoning_effort='high')
            (home / 'config.json').write_text(json.dumps(settings))
            (session / 'config.json').write_text(json.dumps(dict(settings, model='parent-local', reasoning_effort='low')))
            if guarded:
                return hook_case(p, home, settings, env, replies, received, commands, report)
            agent = WORK / 'fixture.json'
            agent.write_text(json.dumps(dict(name='local', type='batch', prompt='Fixture role.',
                                             model=dict(name='agent-local', effort='medium'))))
            for opts, name, effort in (([], 'parent-local', 'low'), (['--agent', agent], 'agent-local', 'medium')):
                r = run(p, 'Test local adapter.', '--env-file', env, *opts, timeout=20)
                meta = r['execution']
                assert meta['verified'] and meta['provider'] == 'openai-chat'
                assert (meta['model'], meta['effort']) == (name, effort)
            r = run(p, 'Test local adapter.', '--agent', agent, '--model', 'test-local', '--provider', 'openai-chat',
                    '--env-file', env, '--api-key-env', 'FIXTURE_KEY', '--api-base', base, timeout=20)
            listing = sp.check_output([FH, 'sessions', 'list', '--all'], text=True)
            assert r['title'] == 'Test local adapter' and r['title'] in listing, listing
            assert json.loads((home / 'config.json').read_text()) == settings
        finally:
            server.shutdown()
    assert sorted(received) == [('/v1/chat/completions', name, True)
                                for name in ('agent-local', 'parent-local', 'test-local')]
    assert r['token_usage'] == {'input': 123, 'output': 45, 'cached': 12}
    assert all(key.encode() not in path.read_bytes() for path in Path(r['result_path']).parent.iterdir())


scenarios = {f.__name__: f for f in (simple, isolation, taskfile, modify, review, failure, timeout, recursion, worktree, provider, discovery, local)}
scenarios['hooks'] = lambda p: local(p, True)
if not sys.argv[1:]:
    sys.exit('Specify all or: ' + ' '.join(scenarios))
selected = list(scenarios) if 'all' in sys.argv else sys.argv[1:]
failed = []
print('Temporary projects:', WORK)
try:
    for name in dict.fromkeys('simple' if n in ('structured', 'usage') else n for n in selected):
        if name not in scenarios:
            sys.exit('Unknown test scenario')
        p = WORK / name
        p.mkdir()
        print('running', name)
        try:
            scenarios[name](p)
            print('ok', name)
        except Exception as e:
            failed.append(name)
            print('FAIL', name, type(e).__name__, 'at line', traceback.extract_tb(e.__traceback__)[-1].lineno)
finally:
    if os.getenv('KEEP') != '1':
        shutil.rmtree(WORK)
if failed:
    sys.exit('failed: ' + ', '.join(failed))

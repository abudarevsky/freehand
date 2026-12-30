"""The answer of a forked session, plus what the supervisor observed itself."""
import json
import os
import re
import subprocess as sp
import tempfile
from contextlib import contextmanager
from pathlib import Path

import selection
import tools

ANSWER = '''
---
Another session forked you to handle the request above. It sees only your final reply.
- Do what is asked. If that is to build, change or fix something, do it fully and check that it works.
  Otherwise leave project files unchanged and put scripts and generated files in a temporary directory.
- Do the intermediate work here: retry what fails for a reason and stop when the request is met.
  Do not start other sessions, commit or push.
- Reply with the answer in the form requested: complete, but without logs or an account of your steps.
  Include what makes it reliable, such as exact values, file:line, or a command and its exit code.
- Say plainly what you could not find, check or finish, and what is an inference. If blocked, return what
  you have and what is missing. Never print credentials.
'''
ANSWER_CHARS = 20000


def git(cwd, *args, timeout=None):
    return sp.run([tools.find('git') or 'git', '--no-optional-locks', '-C', cwd, *args], check=True,
                  stdout=sp.PIPE, stderr=sp.DEVNULL, timeout=timeout).stdout


@contextmanager
def observe(cwd):
    """Yield (root, git command). Outside a repository use a throwaway index that honors .gitignore."""
    try:
        root = Path(os.fsdecode(git(cwd, 'rev-parse', '--show-toplevel')).rstrip('\r\n'))
    except sp.CalledProcessError:
        root = None
    if root:
        yield root, lambda *args: git(root, *args)
        return
    with tempfile.TemporaryDirectory(prefix='delegate-git-') as scratch:
        git(scratch, 'init', '-q', '.')
        yield Path(cwd), lambda *args: git(cwd, '--git-dir', os.path.join(scratch, '.git'), '--work-tree', str(cwd), *args,
                                             timeout=60)  # a huge plain folder must not stall the task


def snapshot(cwd, out, phase):
    """Compare dirty entries, including further edits to already dirty files."""
    try:
        with observe(cwd) as (root, run):
            raw = run('status', '--porcelain=v1', '-z', '--no-renames', '-uall')
    except (OSError, sp.SubprocessError):
        return None
    changes = {}
    for entry in os.fsdecode(raw).split('\0'):
        if not entry:
            continue
        name = entry[3:]
        if out in (root / name).parents:
            continue
        try:
            st = (root / name).lstat()
            stamp = (st.st_size, st.st_mtime_ns, st.st_ino)
        except OSError:
            stamp = None
        changes[name] = (entry[:2], stamp)
    (out / ('git-status-' + phase + '.txt')).write_text(json.dumps(changes))
    return changes


def changes(cwd, out, before):
    after = snapshot(cwd, out, 'after')
    if before is None or after is None:
        return None
    return sorted(n for n in before.keys() | after.keys() if before.get(n) != after.get(n))


def events(path):
    """Session ID, final result, blocking problem and harmless oddities of the event stream."""
    sid, result, problem, stray = None, {}, None, 0
    with path.open('rb') as stream:
        for line in stream:
            if not line.strip():
                continue
            try:
                ev = json.loads(line)
            except (ValueError, RecursionError):
                ev = None
            if not isinstance(ev, dict) or not isinstance(ev.get('type'), str):
                stray += 1
            elif ev['type'] == 'session':
                if sid or ev.get('resumed') is not False or ev.get('schema') != 1:
                    problem = 'Expected a fresh Freehand schema 1 session.'
                sid = ev.get('id') if isinstance(ev.get('id'), str) else None
            elif ev['type'] == 'result':
                stray += bool(result)
                result = ev  # the last one is final
    if not result:
        problem = 'Missing Freehand result event.'
    elif result.get('status') == 'done' and not sid:
        problem = 'Incomplete Freehand session or result.'
    return sid, result, problem, stray


def last_reply(home, sid, redact):
    """The worker's last message, from Freehand's own journal, when the result event lacks it."""
    if not home or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', sid or ''):
        return ''
    found = ''
    try:
        with (Path(home) / 'sessions' / sid / 'log/journal.jsonl').open('rb') as stream:
            for line in stream:
                try:
                    entry = json.loads(line)
                except (ValueError, RecursionError):
                    continue  # an interrupted write
                if isinstance(entry, dict) and entry.get('kind') == 'assistant' and text(entry.get('text')):
                    found = entry['text']
    except OSError:
        return ''
    return redact(found.encode(errors='replace')).decode(errors='replace')


def text(value):
    return isinstance(value, str) and bool(value.strip())


def assemble(out, state, rc, stop=None, files=None, error=None, home=None, redact=bytes):
    """Any reply is the answer, whatever it looks like. Never parse, repair or drop it."""
    sid, event, problem, stray = events(out / 'events.jsonl')
    answer = event.get('summary')
    if answer and not isinstance(answer, str):
        answer = json.dumps(answer, ensure_ascii=False)
    issues = []
    if not text(answer):
        # Timeouts, crashes and empty results can still leave a useful last message.
        answer = last_reply(home, sid, redact)
        if answer:
            issues.append('Taken from the session journal; it may not be the intended final answer.')
    if stray:
        issues.append(f'Ignored {stray} unexpected event stream entries.')
    execution, status = state['execution'], event.get('status')
    if not stop and not problem and status == 'done' and rc == 0:
        problem = selection.verify(execution, home, sid, event.get('model'))
    if not stop and rc and not sid:
        problem = 'Freehand failed to initialize the selected provider/model; check effort and run.log.'
    if not stop and not problem and not text(answer):
        problem = 'The session ended without an answer.'
    problem = error or (None if stop else problem)
    if problem:
        issues.insert(0, problem)
    usage = event.get('usage') if isinstance(event.get('usage'), dict) else {}
    result = dict(
        task_id=state['task_id'], title=state['title'], parent_session=state['parent_session'], session_id=sid,
        status=stop or ('completed' if not problem and rc == 0 and status == 'done' else 'failed'),
        summary=answer, issues=issues, modified_files=files, execution=execution, process_exit=rc,
        session_status=status if isinstance(status, str) else None, working_directory=state['cwd'],
        token_usage={k: usage.get(k + '_tokens') for k in ('input', 'output', 'cached')},
        duration_seconds=max(0, state['ended_epoch'] - state['started_epoch']),
        **{k + '_path': str(out / name) for k, name in dict(
            log='events.jsonl', stderr='run.log', task='task.md', answer='answer.md', result='result.json').items()})
    (out / 'answer.md').write_text(answer, encoding='utf-8')
    return result


def render(result):
    """The answer itself, then one status line. Say so whenever anything is cut, changed or wrong."""
    if result['status'] in ('pending', 'running'):
        return f"[{result['task_id']} still running; continue with: wait {result['task_id']}]"
    answer = result.get('summary') or ''
    notes = []
    if len(answer) > ANSWER_CHARS:
        notes.append(f"Answer cut at {ANSWER_CHARS} of {len(answer)} characters; all of it: "
                     + result.get('answer_path', result['result_path']))
        answer = answer[:ANSWER_CHARS]
    if result['status'] != 'completed':
        notes.append('NOT COMPLETED. Anything above may be partial; check changed files before trying again. Log: '
                     + result.get('stderr_path', result['result_path']))
    notes += result.get('issues', [])
    files = result.get('modified_files') or []
    if files:
        more = f' and {len(files) - 20} more' if len(files) > 20 else ''
        notes.append('Files changed during this run: ' + ', '.join(files[:20]) + more)
    elif 'modified_files' in result and result['modified_files'] is None:
        notes.append('File changes were not checked (no git, or too many files).')
    line = f"[{result['task_id']} {result['status']}, {result.get('duration_seconds', '?')}s]"
    return '\n'.join([*([answer.rstrip(), ''] if answer else []), line, *notes])

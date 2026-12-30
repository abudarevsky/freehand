"""Git observations and the compact, untrusted Freehand 0.1.6 result contract."""
import json
import os
import re
import subprocess as sp
import tempfile
from contextlib import contextmanager
from pathlib import Path

import agents
import selection
import tools

CONTRACT = '''
---
## Delegation result contract (appended by delegate.sh)
Execute only the supplied mission. The parent owns the objective, strategy,
criteria and acceptance. Do not redefine the mission, add criteria, grade your
response or make strategic decisions. Within constraints, choose or switch
permitted tools and methods, group and reorder operations, and retry failed
steps only for a specific reason. Do not delegate, commit, merge, push, discard
existing changes, print credentials or inspect other sessions. Respect read-only
limits and preserve required checks and actual exit codes.

If blocked or interrupted, return available findings, edits and checkpoints.
List missing information, failed or skipped checks and blockers in unresolved_issues.
If a parent decision is needed, add an "intervention" string with the precise
question. Do not wait, poll or start another session.

Process raw output here. Reply with one compact final block, even on failure.
Put the whole reply inside this fenced block, whatever layout the task describes.
If you cannot, reply in plain text rather than leaving anything out.
Cover each requested aspect with observations, discrepancies against supplied
criteria and file:line or artifact evidence, or state the gap. Distinguish facts
from inferences and unverified information. No source dumps, logs or exploration
history. The supervisor saves the reply; do not write a separate report just to
return findings. Use [] where empty and strings in lists except findings.

```delegate-result
{"summary":"short observation","findings":[{"id":"F1","verdict":"new","description":"observed gap","evidence":["path:line — observation"]}],"evidence":["criterion: observed outcome"],"artifacts":["path"],"deliverables":[],"modified_files":[],"verification":[],"unresolved_issues":[]}
```
For verification, check each supplied claim against primary evidence. Preserve
its ID; report confirmed, contradicted, weak or unverified (explain missing
evidence). Include support, counterexamples, omissions and uncertainties. Give
each distinct mission-relevant discovery a fresh ID and verdict new. These
observations concern the subject, not the quality of your response.
'''


ANSWER = '''
---
Another session forked you to get the answer to the request above. It sees only your final reply.
- Do the intermediate work here: run what is needed, retry what fails for a reason, stop when you can answer.
- Collect, do not update. Leave project files unchanged unless the request explicitly asks for a change; put
  scripts and generated files in a temporary directory. Do not commit, push or start other sessions.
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


def changes(cwd, out, before, base, redact):
    after = snapshot(cwd, out, 'after')
    if before is None or after is None:
        return None
    files = sorted(n for n in before.keys() | after.keys() if before.get(n) != after.get(n))
    (out / 'modified-files.txt').write_text(''.join(n + '\n' for n in files), errors='replace')
    if base:
        # Untracked files are listed separately, not added to Git's index.
        try:
            with (out / 'changes.diff').open('wb') as diff, sp.Popen(
                    [tools.find('git') or 'git', '-C', cwd, 'diff', '--no-ext-diff', '--no-textconv', base, '--'],
                    stdout=sp.PIPE, stderr=sp.DEVNULL) as p:
                for line in p.stdout:
                    diff.write(redact(line))
            if p.returncode:
                (out / 'changes.diff').unlink()
        except OSError:
            pass
    return files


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


VERDICTS = ('confirmed', 'contradicted', 'weak', 'unverified', 'new')
LIST_FIELDS = ('findings', 'evidence', 'acceptance_evidence', 'artifacts', 'deliverables',
               'modified_files', 'verification', 'unresolved_issues')
INLINE_BYTES = 8192


def text(value):
    return isinstance(value, str) and bool(value.strip())


TAG = '```delegate-result'


def locate(reply):
    """Find the report object: in its block, in any other fence, or bare. Return object, prose, notes."""
    notes = []

    def pairs(items):
        data = dict(items)
        if len(data) != len(items):
            notes.append('Duplicate keys; the last value was used.')
        return data

    # Raw line breaks inside strings and NaN are common model slips, not reasons to lose a report.
    decoder = json.JSONDecoder(object_pairs_hook=pairs, strict=False, parse_constant=str)

    def decode(start):
        try:
            value, end = decoder.raw_decode(reply, start)
        except (ValueError, RecursionError):
            return None, start
        return (value, end) if isinstance(value, dict) else (None, start)

    def prose(start, end):
        return (reply[:start].strip() + '\n' + re.sub(r'^\s*```', '', reply[end:]).strip()).strip()

    tags = [m.start() for m in re.finditer(re.escape(TAG), reply)]
    for tag in reversed(tags):
        body = re.compile(r'\s*').match(reply, tag + len(TAG)).end()
        value, end = decode(body)
        if value is not None:
            if reply[end:].strip() != '```':
                notes.append('Text or no closing fence after the report block.')
            if TAG in reply[:tag]:
                notes.append('Several report blocks; the last valid one was used.')
            return value, prose(tag, end), notes
    best, start = None, reply.find('{')
    for _ in range(2000):  # bounded: a broken object is retried at every inner brace
        if start < 0:
            break
        value, end = decode(start)
        if value is not None and text(value.get('summary')) and any(isinstance(value.get(k), list) for k in LIST_FIELDS):
            best = value, start, end
        start = reply.find('{', max(end, start + 1))
    if best is None:
        return None, reply.strip(), []
    notes.append('Report found outside its expected block.')
    before = re.sub(r'```\w*\s*$', '', reply[:best[1]])
    after = re.sub(r'^\s*```', '', reply[best[2]:])
    return best[0], (before.strip() + '\n' + after.strip()).strip(), notes


def strings(value):
    """Keep every item as text, whatever type the worker chose."""
    items = value if isinstance(value, list) else [] if value is None else [value]
    items = [v if isinstance(v, str) else json.dumps(v, ensure_ascii=False) for v in items if v is not None]
    return [v for v in items if v.strip()]


def normalize_finding(item, used):
    """Repair the shape only. An unsupported or unlabelled statement becomes unverified."""
    raw = item
    item = dict(item) if isinstance(item, dict) else {'description': item}
    description = item.get('description')
    if not text(description):
        description = json.dumps(raw, ensure_ascii=False)
    item['description'] = description
    item['evidence'] = strings(item.get('evidence'))
    if item.get('verdict') not in VERDICTS or not item['evidence']:
        item['verdict'] = 'unverified'
    base = item['id'] if text(item.get('id')) else str(item['id']) if type(item.get('id')) is int else 'R'
    name, n = base if base != 'R' else 'R1', 1
    while name in used:
        n += 1
        name = f'{base}{n}' if base == 'R' else f'{base}-{n}'
    used.add(name)
    item['id'] = name
    if 'recommended_correction' in item and not text(item['recommended_correction']):
        item['recommended_correction'] = json.dumps(item['recommended_correction'], ensure_ascii=False)
    return item


def parse_report(reply):
    """Never lose a reply. Return the report, its format and what had to be repaired."""
    if not reply.strip():
        return {}, 'none', ['The worker returned no final reply.']
    rep, prose, notes = locate(reply)
    if rep is None:
        return {}, 'text', ['The worker replied in free text; read all of it and check its claims.']
    if not text(rep.get('summary')):
        notes.append('Missing or invalid summary.')
        rep['summary'] = 'Incomplete worker report.'
    # Older prompts requested a self-assessment. Preserve it as metadata only.
    if 'acceptance' in rep and rep['acceptance'] not in ('met', 'partial', 'not_met'):
        notes.append('Invalid legacy acceptance field.')
        del rep['acceptance']
    if rep.get('intervention') is not None and not text(rep['intervention']):
        value = rep.pop('intervention')
        if value:
            notes.append('Repaired intervention.')
            rep['intervention'] = json.dumps(value, ensure_ascii=False)
    for key in LIST_FIELDS:
        original = rep.get(key, [])
        if key == 'findings':
            used = set()
            values = original if isinstance(original, list) else [] if not original else [original]
            rep[key] = [normalize_finding(v, used) for v in values if v]
        else:
            rep[key] = strings(original)
        if original != rep[key]:
            notes.append('Repaired entries in ' + key + '.')
    # Keep out-of-contract observations separate from supervisor-owned fields.
    known = (*LIST_FIELDS, 'acceptance', 'summary', 'intervention')
    rep['extra'] = {k: v for k, v in rep.items() if k not in known}
    rep['notes'] = prose
    return rep, 'recovered' if notes else 'structured', notes


def assemble(out, state, rc, stop=None, files=None, error=None, home=None, redact=bytes):
    sid, event, problem, stray = events(out / 'events.jsonl')
    summary = event.get('summary')
    if summary and not isinstance(summary, str):
        summary = json.dumps(summary, ensure_ascii=False)
    # Timeouts, crashes and empty results can still leave a useful last message.
    recovered = '' if text(summary) else last_reply(home, sid, redact)
    summary = summary if text(summary) else recovered
    answer = bool(state.get('answer'))  # any reply is the answer, even JSON; nothing to parse
    rep, form, notes = ({}, 'answer', []) if answer else parse_report(summary)
    if recovered:
        notes.append('Reply taken from the session journal; it may not be the intended final report.')
    if stray:
        notes.append(f'Ignored {stray} unexpected event stream entries.')
    status = event.get('status')
    execution = state.get('execution')
    if execution and not stop and not problem and status == 'done' and rc == 0:
        problem = selection.verify(execution, home, sid, event.get('model'))
    if execution and not stop and rc and not sid:
        problem = 'Freehand failed to initialize the selected provider/model; check effort and run.log.'
    if answer and not text(summary) and not (problem or stop):
        problem = 'The session ended without an answer.'
    ok = not (problem or error) and rc == 0 and status == 'done'
    usage = event.get('usage')
    usage = usage if isinstance(usage, dict) else {}
    tokens = {}
    for k in ('input', 'output', 'cached'):
        n = usage.get(k + '_tokens')
        tokens[k] = n if type(n) is int and n >= 0 else None
    findings = rep.get('findings', [])
    evidence = rep.get('evidence', []) + rep.get('acceptance_evidence', [])
    verification = rep.get('verification', [])
    supported = bool(evidence or verification) or any(f['evidence'] for f in findings)
    issues = rep.get('unresolved_issues', []).copy()
    if error or (problem and not stop):
        issues.append(error or problem)
    if state.get('policy') is not None and files is None:
        issues.append('No Git snapshot: no post-execution write audit available.')
    if form in ('text', 'none') and (ok or summary):
        issues.append(notes[0])
    if rep and not supported:
        issues.append('No supporting evidence supplied.')
    terminal = stop or ('completed' if ok else 'failed')
    intervention = rep.get('intervention') if text(rep.get('intervention')) else None
    recorded = supported
    claim = rep.get('acceptance', 'unreported') if ok and not stop and recorded else 'unreported'
    result = {
        'execution_status': terminal, 'acceptance_status': 'unverified',
        'verification_policy': state['verification_policy'], 'review_of': state['review_of'],
        'correction_of': state['correction_of'], 'intervention': intervention,
        'event': 'intervention' if intervention and terminal == 'completed' else terminal,
        'execution': execution, 'title': state.get('title'), 'parent_session': state.get('parent_session'),
        'task_id': state['task_id'], 'session_id': sid,
        'status': terminal, 'process_exit': rc,
        'session_status': status if isinstance(status, str) else None,
        'evidence_recorded': recorded, 'worker_claim': claim, 'report_format': form,
        'summary': rep['summary'] if text(rep.get('summary')) else summary or error or problem or terminal,
        'findings': findings, 'artifacts': rep.get('artifacts', []),
        'deliverables': rep.get('deliverables', []), 'acceptance_evidence': evidence,
        'modified_files': files if files is not None else rep.get('modified_files', []),
        'modified_files_source': 'git' if files is not None else 'agent',
        'verification': verification, 'unresolved_issues': issues,
        'working_directory': state['cwd'], 'token_usage': tokens,
        'duration_seconds': max(0, state['ended_epoch'] - state['started_epoch']),
        'isolation': {'mode': state['isolation'], 'worktree_path': state.get('worktree_path'),
                      'worktree_branch': state.get('branch'),
                      'changes_diff': str(out / 'changes.diff') if (out / 'changes.diff').is_file() else None},
        'log_path': str(out / 'events.jsonl'), 'stderr_path': str(out / 'run.log'),
        'task_path': str(out / 'task.md'), 'result_path': str(out / 'result.json'),
        'truncated': False,
    }
    if answer:
        result['answer'] = True
        (out / 'answer.md').write_text(summary if text(summary) else '', encoding='utf-8')
    if notes:
        result['format_notes'] = notes
        if rep:  # the original wording always stays available next to repaired fields
            result['worker_reply'] = summary
    if rep:
        if rep['notes']:
            result['worker_notes'] = rep['notes']
        if rep['extra']:
            result['worker_extra'] = rep['extra']
    if files is not None and rep.get('modified_files') and rep['modified_files'] != files:
        result['reported_modified_files'] = rep['modified_files']
    return result


RANK = {'confirmed': 0, 'weak': 1, 'unverified': 2, 'new': 2, 'contradicted': 3}


def assertions(criteria, findings):
    """One verdict per criterion. Silence is not proof, and the worst of several verdicts counts."""
    verdicts = {}
    for name, _ in criteria:
        found = [f['verdict'] for f in findings if f['id'].casefold() == name.casefold()
                 or re.fullmatch(re.escape(name) + r'-\d+', f['id'], re.I)]
        worst = max(found, key=RANK.get, default='unverified')
        verdicts[name] = 'unverified' if worst == 'new' else worst
    return verdicts


def clip(value, size):
    return value if len(value) <= size else value[:size - 1] + '…'


def digest(result):
    """What the parent needs from an assertion session: verdicts, and details only where proof is open."""
    keys = ('task_id', 'review_of', 'status', 'execution_status', 'acceptance_status', 'event', 'intervention',
            'evidence_recorded', 'report_format', 'result_path', 'duration_seconds')
    view = {k: result[k] for k in keys if result.get(k) is not None}
    view.update(assertions=result['assertions'], summary=clip(result.get('summary', ''), 500), open=[
        dict(id=f['id'], verdict=f['verdict'], description=clip(f['description'], 400),
             evidence=[clip(e, 200) for e in f['evidence'][:2]])
        for f in result.get('findings', []) if f['verdict'] != 'confirmed'][:12],
        unresolved_issues=[clip(i, 200) for i in result.get('unresolved_issues', [])[:8]], digest=True)
    return view


def plain(result):
    """The answer itself, then one status line. Say so whenever anything is cut, changed or wrong."""
    answer = result.get('summary') or ''
    folder = Path(result['result_path']).parent
    notes = []
    if len(answer) > ANSWER_CHARS:
        notes.append(f"Answer cut at {ANSWER_CHARS} of {len(answer)} characters; all of it: {folder / 'answer.md'}")
        answer = answer[:ANSWER_CHARS]
    if result['status'] != 'completed':
        notes.append('NOT COMPLETED. Anything above may be partial; details: ' + result['stderr_path'])
    notes += [issue for issue in result.get('unresolved_issues', []) if issue != answer]
    files = result.get('modified_files', [])
    if files:
        more = f' and {len(files) - 20} more' if len(files) > 20 else ''
        notes.append('Files changed during this run: ' + ', '.join(files[:20]) + more)
    return '\n'.join([answer.rstrip(), '', f"[{result['task_id']} {result['status']}, {result['duration_seconds']}s]", *notes])


def render(result):
    """Bound only CLI output. Registry readers and decisions always use the full report."""
    if isinstance(result, dict) and result.get('answer') and 'result_path' in result:
        return plain(result)
    if isinstance(result, dict) and isinstance(result.get('assertions'), dict):
        result = digest(result)
    elif isinstance(result, dict) and 'acceptance' in (result.get('verification_policy') or {}):
        names = [name for name, _ in result['verification_policy']['acceptance']['criteria']]
        result = dict(result, verification_policy=dict(result['verification_policy'], acceptance=names))
    encoded = json.dumps(result, separators=(',', ':'))  # ASCII, including escaped Unicode
    if (len(encoded) < INLINE_BYTES or not isinstance(result, dict) or not result.get('result_path')
            or result.get('truncated') is not False):
        return encoded
    keys = ('task_id', 'result_path', 'status', 'execution_status', 'acceptance_status',
            'evidence_recorded', 'worker_claim', 'report_format', 'process_exit', 'event', 'token_usage', 'duration_seconds')
    preview = {k: result[k] for k in keys if k in result}
    preview.update(truncated=True, finding_count=len(result.get('findings', [])),
                   unresolved_issue_count=len(result.get('unresolved_issues', [])))
    for key in ('summary', 'intervention'):
        value = result.get(key)
        if value:
            preview[key] = value if len(value) <= 240 else value[:239] + '…'
    encoded = json.dumps(preview, separators=(',', ':'))
    if len(encoded) >= INLINE_BYTES:  # unusually long escaped fields
        preview.pop('token_usage', None)
        preview.pop('intervention', None)
        preview['summary'] = preview.get('summary', '')[:80] + '…'
        encoded = json.dumps(preview, separators=(',', ':'))
    return encoded

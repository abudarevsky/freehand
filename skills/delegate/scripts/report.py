"""Git observations and the compact, untrusted Freehand 0.1.6 result contract."""
import json
import os
import re
import subprocess as sp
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


def git(cwd, *args):
    return sp.run([tools.find('git') or 'git', '--no-optional-locks', '-C', cwd, *args], check=True,
                  stdout=sp.PIPE, stderr=sp.DEVNULL).stdout


def snapshot(cwd, out, phase):
    """Compare dirty entries, including further edits to already dirty files."""
    try:
        raw = git(cwd, 'status', '--porcelain=v1', '-z', '--no-renames', '-uall')
        root = Path(os.fsdecode(git(cwd, 'rev-parse', '--show-toplevel')).rstrip('\r\n'))
    except (OSError, sp.CalledProcessError):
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
    sid, result, problem = None, {}, None
    with path.open('rb') as stream:
        for line in stream:
            if not line.strip():
                continue
            try:
                ev = json.loads(line)
            except (ValueError, RecursionError):
                ev = None
            if not isinstance(ev, dict) or not isinstance(ev.get('type'), str) or result:
                problem = 'Malformed or unexpected Freehand event stream.'
            elif ev['type'] == 'session':
                if sid or ev.get('resumed') is not False or ev.get('schema') != 1:
                    problem = 'Expected a fresh Freehand schema 1 session.'
                sid = ev.get('id') if isinstance(ev.get('id'), str) else None
            elif ev['type'] == 'result':
                result = ev
    if not result:
        problem = 'Missing Freehand result event.'
    elif result.get('status') == 'done' and (not sid or not isinstance(result.get('summary'), str)):
        problem = 'Incomplete Freehand session or result.'
    return sid, result, problem


VERDICTS = ('confirmed', 'contradicted', 'weak', 'unverified', 'new')
LIST_FIELDS = ('findings', 'evidence', 'acceptance_evidence', 'artifacts', 'deliverables',
               'modified_files', 'verification', 'unresolved_issues')
INLINE_BYTES = 8192


def text(value):
    return isinstance(value, str) and bool(value.strip())


def valid_finding(item):
    if not isinstance(item, dict):
        return False
    refs = item.get('evidence')
    return (text(item.get('id')) and item.get('verdict') in VERDICTS and text(item.get('description'))
            and isinstance(refs, list) and all(map(text, refs)) and (refs or item['verdict'] == 'unverified')
            and ('recommended_correction' not in item or text(item['recommended_correction'])))


def parse_report(summary):
    """Recover usable fields even if a sibling field invalidates the report."""
    prefix, tag, body = summary.rpartition('```delegate-result')
    match = re.fullmatch(r'\s*\n(.*?)\n\s*```\s*', body, re.S) if tag else None
    try:
        rep = json.loads(match[1], object_pairs_hook=agents.unique) if match else None
        # json.loads accepts non-finite numbers, which would corrupt the parent JSON.
        json.dumps(rep, allow_nan=False)
    except (ValueError, RecursionError):
        rep = None
    if not isinstance(rep, dict):
        return {}, ['Missing or invalid delegate-result block.']

    errors = []
    if tag in prefix:
        errors.append('Multiple delegate-result blocks.')
    if not text(rep.get('summary')):
        errors.append('Missing or invalid summary.')
    # Older prompts requested a self-assessment. Preserve it as metadata only.
    if 'acceptance' in rep and rep['acceptance'] not in ('met', 'partial', 'not_met'):
        errors.append('Invalid legacy acceptance field.')
    if rep.get('intervention') is not None and not text(rep['intervention']):
        errors.append('Invalid intervention.')
    for key in LIST_FIELDS:
        values = rep.get(key, [])
        valid = valid_finding if key == 'findings' else text
        rep[key] = [v for v in values if valid(v)] if isinstance(values, list) else []
        if values != rep[key]:
            errors.append('Invalid entries in ' + key + '.')
    if len({f['id'] for f in rep['findings']}) != len(rep['findings']):
        errors.append('Duplicate finding IDs.')
    # Keep out-of-contract observations separate from supervisor-owned fields.
    known = (*LIST_FIELDS, 'acceptance', 'summary', 'intervention')
    rep['extra'] = {k: v for k, v in rep.items() if k not in known}
    rep['notes'] = prefix.strip()
    return rep, errors


def assemble(out, state, rc, stop=None, files=None, error=None, home=None):
    sid, event, problem = events(out / 'events.jsonl')
    summary = event.get('summary')
    summary = summary if isinstance(summary, str) else ''
    rep, errors = parse_report(summary)
    status = event.get('status')
    execution = state.get('execution')
    if execution and not stop and not problem and status == 'done' and rc == 0:
        problem = selection.verify(execution, home, sid, event.get('model'))
    if execution and not stop and rc and not sid:
        problem = 'Freehand failed to initialize the selected provider/model; check effort and run.log.'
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
    if errors and (ok or summary):
        issues.extend(errors)
    if rep and not supported:
        issues.append('No supporting evidence supplied.')
    terminal = stop or ('completed' if ok else 'failed')
    intervention = rep.get('intervention') if text(rep.get('intervention')) else None
    recorded = supported and not errors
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
        'evidence_recorded': recorded, 'worker_claim': claim,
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
    if errors and rep:
        # Preserve malformed entries alongside salvaged fields, not just in events.jsonl.
        result['worker_reply'] = summary
        if not text(rep.get('summary')):
            result['summary'] = 'Incomplete worker report.'
    elif rep:
        if rep['notes']:
            result['worker_notes'] = rep['notes']
        if rep['extra']:
            result['worker_extra'] = rep['extra']
    if files is not None and rep.get('modified_files') and rep['modified_files'] != files:
        result['reported_modified_files'] = rep['modified_files']
    return result


def render(result):
    """Bound only CLI output. Registry readers and decisions always use the full report."""
    encoded = json.dumps(result, separators=(',', ':'))  # ASCII, including escaped Unicode
    if (len(encoded) < INLINE_BYTES or not isinstance(result, dict) or not result.get('result_path')
            or result.get('truncated') is not False):
        return encoded
    keys = ('task_id', 'result_path', 'status', 'execution_status', 'acceptance_status',
            'evidence_recorded', 'worker_claim', 'process_exit', 'event', 'token_usage', 'duration_seconds')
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

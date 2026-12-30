"""Parent-owned verification records. No model or child process assigns a decision."""
import hashlib
import os
import re
import stat
import subprocess as sp
import tempfile
import time
from pathlib import Path

import registry
import report
import session


def fingerprint(root):
    """Bind independent evidence to the actual tracked and non-ignored untracked contents."""
    try:
        with report.observe(root) as (_, run):
            names = run('ls-files', '-z', '--cached', '--others', '--exclude-standard')
    except (OSError, sp.SubprocessError):
        raise ValueError('gate and review verification need git and a folder it can list within a minute') from None
    digest = hashlib.sha256()
    for name in sorted(set(names.split(b'\0')) - {b''}):
        path = Path(root) / os.fsdecode(name)
        digest.update(name + b'\0')
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            digest.update(b'deleted\0')
            continue
        digest.update(str(mode).encode() + b'\0')
        if stat.S_ISLNK(mode):
            digest.update(os.fsencode(os.readlink(path)) + b'\0')
        elif stat.S_ISREG(mode):
            content = hashlib.sha256()
            with path.open('rb') as f:
                for block in iter(lambda: f.read(1024 * 1024), b''):
                    content.update(block)
            digest.update(content.digest())
        else:
            raise ValueError('unsupported verification input (submodule or special file): ' + str(path))
    return digest.hexdigest()


def criteria(path):
    """Parent-written criteria, one ID per line: `C1: observable outcome`. Indented lines continue it."""
    found = []
    for line in path.read_text(encoding='utf-8').splitlines():
        match = re.match(r'(?:[-*]\s+|#+\s*)?(?:\*\*)?([A-Za-z]{1,8}-?\d{1,3})(?:\*\*)?\s*[:.)](?:\*\*)?\s+(\S.*)', line)
        if match:
            found.append([match[1], match[2].strip()])
        elif found and line[:1].isspace() and line.strip():
            found[-1][1] += ' ' + line.strip()
    names = [name.casefold() for name, _ in found]
    if not found or len(set(names)) != len(names) or len(found) > 60:
        raise ValueError('acceptance file needs 1–60 lines with unique IDs, such as "C1: observable outcome"')
    return found


def plan(gate, review, acceptance=None):
    policy = {'require_review': review or bool(acceptance)}
    if acceptance:
        policy['acceptance'] = {'criteria': criteria(acceptance.resolve(strict=True))}
    if gate:
        path = gate.resolve(strict=True)
        if not path.is_file():
            raise ValueError('expected a trusted Bash gate file')
        policy['gate'] = dict(path=str(path), sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    return policy


def pending(out, *, reject=False):
    result = registry.current(out)
    if result['execution_status'] not in registry.TERMINAL or result['acceptance_status'] != 'unverified':
        raise ValueError('expected a finished task without a final parent decision')
    if not reject and result['execution_status'] != 'completed':
        raise ValueError('execution did not complete; inspect and reject before corrective work')
    return result


def unchanged(meta, result):
    if fingerprint(meta['checkout']) != result.get('snapshot'):
        raise ValueError('checkout changed since completion; evidence is stale')


def gate(out, meta, seconds):
    result = pending(out)
    spec = meta['verification_policy'].get('gate')
    if not spec:
        raise ValueError('no gate configured')
    # A failed or interrupted rerun must never leave a previous pass current.
    record = dict(status='invalid', exit_code=None, snapshot=result.get('snapshot'), **spec)
    registry.atomic(out / 'gate.json', record)
    unchanged(meta, result)
    path = Path(spec['path'])
    if hashlib.sha256(path.read_bytes()).hexdigest() != spec['sha256']:
        raise ValueError('gate runner changed since launch')
    record['status'] = 'running'
    registry.atomic(out / 'gate.json', record)
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryFile() as log:
        env = dict(os.environ, HOME=tmp, TMPDIR=tmp, TMP=tmp, TEMP=tmp, FREEHAND_DELEGATE_DEPTH='1')
        proc = sp.Popen(['bash', str(path)], cwd=meta['cwd'], env=env, stdin=sp.DEVNULL,
                        stdout=log, stderr=sp.STDOUT)
        try:
            record['exit_code'] = proc.wait(timeout=seconds)
            record['status'] = 'passed' if proc.returncode == 0 else 'failed'
        except sp.TimeoutExpired:
            record['status'] = 'timed_out'
        finally:
            session.stop(proc)
        log.seek(0)
        redact = session.redactor(env, None)
        with (out / 'gate.log').open('wb') as f:
            for line in log:
                f.write(redact(line))
    record['log_path'] = str(out / 'gate.log')
    if fingerprint(meta['checkout']) != result['snapshot']:
        record['status'] = 'checkout_changed'
    registry.atomic(out / 'gate.json', record)
    return record


def decide(out, meta, parent, decision, reason, review, checked=None):
    if not reason.strip() or len(reason) > 1000:
        raise ValueError('provide a concise parent rationale (1–1000 characters)')
    if checked is not None and (not checked.strip() or len(checked) > 1000):
        raise ValueError('describe what the parent checked (1–1000 characters)')
    result = pending(out, reject=decision == 'rejected')
    policy = meta['verification_policy']
    evidence = dict(reason=reason, **({'parent_check': checked} if checked else {}), parent=meta['parent_session'], epoch=int(time.time()))
    if decision == 'accepted':
        if result.get('intervention'):
            raise ValueError('unresolved intervention: inspect the blocker before continuing')
        if result.get('snapshot'):
            unchanged(meta, result)
        if 'gate' in policy:
            check = registry.read(out / 'gate.json') if (out / 'gate.json').is_file() else {}
            if (check.get('status') != 'passed' or check.get('exit_code') != 0 or
                    check.get('snapshot') != result['snapshot'] or check.get('sha256') != policy['gate']['sha256']):
                raise ValueError('passing gate required for this snapshot')
            evidence['gate'] = check
        if policy['require_review'] and not review:
            raise ValueError('independent review required; supply --review ID')
        if not review and 'gate' not in policy and not result.get('evidence_recorded') and not checked:
            raise ValueError('report has no recorded evidence; verify it yourself and pass --checked, or reject it')
    if review:
        other = registry.lookup(review)
        reviewer = registry.metadata(other, parent)
        finding = registry.current(other)
        if (reviewer.get('review_of') != out.name or not (reviewer['read_only'] or reviewer.get('asserting')) or
                finding['execution_status'] != 'completed' or not finding.get('session_id') or
                finding['session_id'] == result.get('session_id') or finding.get('snapshot') != result.get('snapshot')):
            raise ValueError('expected a distinct completed review of this task and snapshot')
        verdicts = finding.get('assertions')
        if decision == 'accepted':
            if not finding.get('evidence_recorded') or finding.get('intervention') or finding['acceptance_status'] == 'rejected':
                raise ValueError('review has unresolved findings or lacks evidence')
            if 'acceptance' in policy and verdicts is None:
                raise ValueError('acceptance criteria need proof: use run --assert ' + out.name)
            unproven = [f'{name} {verdict}' for name, verdict in (verdicts or {}).items() if verdict != 'confirmed']
            if verdicts is not None:  # problems found beyond the criteria also need the parent's judgment
                unproven += [f"{f['id']} {f['verdict']}" for f in finding.get('findings', []) if f['verdict'] != 'confirmed'
                             and re.sub(r'-\d+$', '', f['id']).casefold() not in {n.casefold() for n in verdicts}
                             and f['id'].casefold() not in {n.casefold() for n in verdicts}]
            if (unproven or finding['unresolved_issues']) and not checked:
                raise ValueError('review has unresolved findings: ' + (', '.join(unproven) or 'see unresolved_issues')
                                 + '; reject for correction, or settle each one yourself and pass --checked')
            if unproven:
                evidence['settled_by_parent'] = unproven
        evidence['review'] = review
        if verdicts is not None:
            evidence['assertions'] = verdicts
    result.update(acceptance_status=decision, decision=evidence)
    registry.publish(out, result)
    return registry.brief(result)

"""Parent-owned verification records. No model or child process assigns a decision."""
import hashlib
import os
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
        names = report.git(root, 'ls-files', '-z', '--cached', '--others', '--exclude-standard')
    except (OSError, sp.CalledProcessError):
        raise ValueError('gate and review verification require a Git checkout') from None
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


def plan(gate, review):
    policy = {'require_review': review}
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
        if (reviewer.get('review_of') != out.name or not reviewer['read_only'] or
                finding['execution_status'] != 'completed' or not finding.get('session_id') or
                finding['session_id'] == result.get('session_id') or finding.get('snapshot') != result.get('snapshot')):
            raise ValueError('expected a distinct completed review of this task and snapshot')
        if decision == 'accepted' and (not finding.get('evidence_recorded') or finding.get('intervention') or
                                       finding['unresolved_issues'] or finding['acceptance_status'] == 'rejected'):
            raise ValueError('review has unresolved findings or lacks evidence')
        evidence['review'] = review
    result.update(acceptance_status=decision, decision=evidence)
    registry.publish(out, result)
    return registry.brief(result)

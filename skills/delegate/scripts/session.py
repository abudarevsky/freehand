"""One foreground Freehand call. Keep transcripts on disk and return only the report."""
import hashlib
import json
import os
import re
import signal
import subprocess as sp
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import agents
import report


class Busy(Exception):
    pass


# msvcrt has no shared mode. A reader takes one free byte of this range and an
# exclusive owner takes all of it, so they exclude each other but readers don't.
SLOTS = 64


def lock_range(msvcrt, handle, shared):
    """Lock on Windows and return (offset, length), which must be unlocked."""
    for offset, length in ([(i, 1) for i in range(SLOTS)] if shared else [(0, SLOTS)]):
        handle.seek(offset)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, length)
        except OSError as exc:
            error = exc
            continue
        return offset, length
    raise error


@contextmanager
def exclusive(identity, *, shared=False):
    """Reject accidental overlap immediately. Only declared parallel readers share a lock."""
    locks = Path(os.getenv('FREEHAND_HOME') or Path.home() / '.freehand') / 'delegate/locks'
    locks.mkdir(parents=True, mode=0o700, exist_ok=True)
    key = hashlib.sha256(os.fsencode(identity)).hexdigest()
    with (locks / key).open('a+b') as handle:
        region = None
        try:
            if os.name == 'nt':
                import msvcrt
                region = lock_range(msvcrt, handle, shared)
            else:
                import fcntl
                fcntl.flock(handle, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
        except OSError as exc:
            raise Busy('parent or project already in use, or lock unavailable; do not overlap delegations') from exc
        try:
            yield
        finally:
            if region:  # closing alone releases Windows locks only eventually
                handle.seek(region[0])
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, region[1])


def stop(proc):
    """Best-effort cleanup of this call only, including tools in other process groups."""
    if proc.poll() is not None:
        return
    if os.name == 'nt':
        try:
            sp.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'], capture_output=True, timeout=5)
        except (OSError, sp.TimeoutExpired):
            pass
    else:
        # Freehand gives Bash tools their own process groups. Snapshot ancestry
        # while the Popen child is still ours; never signal an ID from disk.
        try:
            lines = sp.check_output(['ps', '-A', '-o', 'pid=,ppid='], stderr=sp.DEVNULL, timeout=3).splitlines()
            children = {}
            for line in lines:
                pid, parent = map(int, line.split())
                children.setdefault(parent, []).append(pid)
            tree = [proc.pid]
            for pid in tree:
                tree.extend(children.get(pid, []))
            for pid in reversed(tree[1:]):
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        except (OSError, sp.SubprocessError, ValueError):
            pass
    if proc.poll() is None:
        proc.kill()
    proc.wait()


def redactor(env, key_name):
    secrets = set()
    for name, value in env.items():
        # Short or numeric values (MAX_TOKENS=1) would rewrite the event stream itself.
        named = (re.search(r'(API_?KEY|PASSWORD|SECRET|TOKEN|CREDENTIALS?)(_|$)', name, re.I)
                 and len(value) >= 6 and not value.isdigit())
        if value and (name == key_name or named):
            secrets.update((value.encode(), json.dumps(value)[1:-1].encode()))
    secrets = sorted(secrets, key=len, reverse=True)
    key_pattern = re.compile(rb'\bsk-[a-zA-Z0-9_-]{18,}')
    bearer = re.compile(rb'(?i)(bearer\s+)[A-Za-z0-9._~+/-]+=*')

    def redact(data):
        for value in secrets:
            data = data.replace(value, b'[REDACTED]')
        return bearer.sub(rb'\1[REDACTED]', key_pattern.sub(b'[REDACTED]', data))
    return redact


def first_session(stream):
    # Freehand writes a session event before model work. Do not disturb its
    # shared stdout offset or expose any raw event data during recovery.
    try:
        first = os.pread(stream.fileno(), 8192, 0).partition(b'\n')[0]
        if first:
            event = json.loads(first)
            if (isinstance(event, dict) and event.get('type') == 'session' and
                    re.fullmatch(r'[A-Za-z0-9_-]{1,128}', str(event.get('id') or ''))):
                return event['id']
    except (OSError, ValueError):
        pass
    return None


def execute(out, state, argv, env, key_name):
    import registry
    cwd = state['cwd']
    env.pop('FREEHAND_SESSION', None)
    env.pop('OLDPWD', None)
    env['PWD'] = cwd
    home = Path(cwd) / (env.get('FREEHAND_HOME') or Path(env.get('HOME') or Path.home()) / '.freehand')
    redact = redactor(env, key_name)
    rc = reason = error = files = None
    events, log = out / 'events.jsonl', out / 'run.log'
    for path in (events, log):
        path.touch()
    cancelled = False

    def cancel(*_):
        nonlocal cancelled
        cancelled = True

    signal.signal(signal.SIGTERM, cancel)
    signal.signal(signal.SIGINT, cancel)
    try:
        before = report.snapshot(cwd, out, 'before')
        # Temporary streams avoid pipe deadlocks and platform-specific selectors.
        # Persist only the redacted copies as named task artifacts.
        with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr, \
                (out / 'task.md').open('rb') as task:
            if cancelled or (out / 'cancel.request').exists():
                reason = 'cancelled'
            else:
                proc = sp.Popen(argv, cwd=cwd, stdin=task, stdout=stdout, stderr=stderr, env=env)
                deadline = time.monotonic() + (state['timeout'] or float('inf'))
                try:
                    registry.transition(out, 'running', child_pid=proc.pid, title=state['title'])
                    sid = None
                    while proc.poll() is None:
                        if not sid and hasattr(os, 'pread'):
                            sid = first_session(stdout)
                            if sid:
                                registry.transition(out, 'running', child_pid=proc.pid, title=state['title'], session_id=sid)
                        cancelled = cancelled or (out / 'cancel.request').exists()
                        if cancelled or time.monotonic() >= deadline:
                            reason = 'cancelled' if cancelled else 'timed_out'
                            break
                        try:
                            proc.wait(timeout=0.2)
                        except sp.TimeoutExpired:
                            pass
                finally:
                    if proc.poll() is None:
                        stop(proc)
                rc = proc.returncode if proc.returncode >= 0 else 128 - proc.returncode
            for raw, path in ((stdout, events), (stderr, log)):
                raw.seek(0)
                with path.open('wb') as stream:
                    for line in raw:
                        stream.write(redact(line))
        files = report.changes(cwd, out, before, state.get('base'), redact)
        if files and agents.denied(state.get('policy'), files):
            error = 'Git changes observed outside agent path policy; inspect modified-files.txt.'
        elif state['read_only'] and files:
            error = 'Git changes observed during read-only task; inspect before continuing.'
    except (OSError, ValueError, sp.SubprocessError) as exc:
        error = 'Session or audit error: ' + redact(str(exc).encode()).decode(errors='replace')[:240]
    state['ended_epoch'] = int(time.time())
    result = report.assemble(out, state, rc, reason, files, error, home, redact)
    return result

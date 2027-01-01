"""Private task discovery, atomic publication and bounded, non-model waits."""
import json
import os
import re
import tempfile
import time
from pathlib import Path

import session

WAIT_LIMIT = 23 * 3600  # leave headroom below Freehand 0.1.6's 86400s Bash ceiling
TERMINAL = {'completed', 'failed', 'timed_out', 'cancelled'}
CAP = 8
VARIABLE = 'DELEGATE_MAX_PARALLEL'


def atomic(path, value):
    with tempfile.NamedTemporaryFile('w', dir=path.parent, delete=False, encoding='utf-8') as f:
        json.dump(value, f)
        f.write('\n')
    os.replace(f.name, path)


def read(path):
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        raise ValueError('invalid task artifact: ' + path.name)
    return data


def home():
    return Path(os.getenv('FREEHAND_HOME') or Path.home() / '.freehand').resolve() / 'delegate'


def declared(text):
    if not text.isdecimal() or not 1 <= int(text) <= CAP:
        raise ValueError(f'{VARIABLE} must be an integer from 1 to {CAP}')
    return int(text)


def parallel():
    """Capacity is declared by the user, never probed: a server may only queue requests."""
    if os.getenv(VARIABLE):
        return declared(os.environ[VARIABLE])
    path = home() / 'parallel.json'
    return declared(str(read(path).get('max_parallel', 1))) if path.is_file() else 1


def register(out):
    # As in the original registry, never put task contents or launch arguments here.
    entry = home() / 'tasks' / out.name
    entry.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        entry.symlink_to(out, target_is_directory=True)
    except (OSError, NotImplementedError):  # Windows without symlink privileges
        atomic(entry, {'path': str(out)})


def lookup(task_id):
    if not re.fullmatch(r'delegate-\d{8}-\d{6}-[0-9a-f]{16}', task_id):
        raise ValueError('invalid task ID')
    entry = home() / 'tasks' / task_id
    if entry.is_symlink():
        out = entry.resolve()
    elif entry.is_file():
        out = Path(read(entry)['path'])
    else:
        raise ValueError('task not registered in this Freehand home')
    if out.name != task_id or not out.is_absolute() or not out.is_dir():
        raise ValueError('missing task directory')
    return out


def metadata(out, parent):
    source = out / 'task.json'
    data = read(source if source.exists() else out / 'state.json')
    if data.get('task_id') != out.name or not data.get('checkout'):
        raise ValueError('invalid task metadata')
    if (data.get('parent_session') != (Path(parent).name if parent else None) or
            ('parent_path' in data and data['parent_path'] != (str(Path(parent).resolve()) if parent else None))):
        raise ValueError('only the originating parent may manage this task')
    return data


def transition(out, status, **extra):
    atomic(out / 'state.json', dict(task_id=out.name, status=status, worker_pid=os.getpid(), **extra))


def publish(out, result):
    atomic(out / 'result.json', result)  # readers prefer this file, so it is written last and whole


def current(out):
    """The atomic report wins. Never infer liveness by signaling a stored PID."""
    if not (out / 'result.json').is_file():
        try:
            with session.exclusive('lifetime:' + out.name):
                if not (out / 'result.json').is_file():
                    publish(out, dict(read(out / 'state.json'), status='failed', result_path=str(out / 'result.json'),
                                      issues=['Supervisor lost. Check for a running session and partial edits before trying again.']))
        except session.Busy:
            return read(out / 'state.json')
    return read(out / 'result.json')


def recent(parent, limit):
    tasks = []
    entries = (home() / 'tasks').glob('delegate-*')
    for entry in sorted(entries, key=lambda p: p.lstat().st_mtime_ns, reverse=True):
        try:
            out = lookup(entry.name)
            meta = metadata(out, parent)
            tasks.append(dict(task_id=entry.name, status=current(out)['status'], title=meta['title']))
        except (OSError, ValueError, KeyError):
            continue  # other parents or pruned outputs
        if len(tasks) >= limit:
            break
    return tasks


def wait(out, seconds):
    """Reaching the deadline does not stop the session."""
    deadline = time.monotonic() + seconds
    delay = .25
    while True:
        result = current(out)
        remaining = deadline - time.monotonic()
        if result['status'] in TERMINAL or remaining <= 0:
            return result
        time.sleep(min(delay, remaining))
        delay = min(delay * 2, 3)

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


def register(out):
    # As in the original registry, never put task contents or launch arguments here.
    entry = home() / 'tasks' / out.name
    entry.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        entry.symlink_to(out, target_is_directory=True)
    except (OSError, NotImplementedError):  # Windows without symlink privileges
        atomic(entry, {'path': str(out)})


def lookup(task_id, output_dir=None):
    if not re.fullmatch(r'delegate-\d{8}-\d{6}-[0-9a-f]{16}', task_id):
        raise ValueError('invalid task ID')
    entry = home() / 'tasks' / task_id
    if entry.is_symlink():
        out = entry.resolve()
    elif entry.is_file():
        out = Path(read(entry)['path'])
    elif output_dir:
        out = (output_dir / task_id).resolve()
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
    atomic(out / 'state.json', dict(task_id=out.name, status=status, execution_status=status,
                                    acceptance_status='pending', worker_pid=os.getpid(), **extra))


def publish(out, result):
    # Readers prefer the report; the compact state mirror is for recovery tools.
    atomic(out / 'result.json', result)
    atomic(out / 'state.json', brief(result))


def current(out):
    """The atomic report wins. Never infer liveness by signaling a stored PID."""
    if not (out / 'result.json').is_file():
        try:
            with session.exclusive('lifetime:' + out.name):
                if not (out / 'result.json').is_file():
                    state = read(out / 'state.json')
                    failure = dict(state, status='failed', execution_status='failed', acceptance_status='unverified',
                                   evidence_recorded=False, worker_claim='unreported', event='worker_lost', result_path=str(out / 'result.json'),
                                   unresolved_issues=['Supervisor lost. Check child liveness and partial edits before retry.'])
                    publish(out, failure)
        except session.Busy:
            return read(out / 'state.json')
    result = read(out / 'result.json')
    if 'execution_status' not in result:
        # Preserve historical evidence without reinterpreting a worker's claim as a decision.
        status = 'timed_out' if result['status'] == 'timeout' else result['status']
        result.update(status=status, execution_status=status, acceptance_status='unverified',
                      legacy=True, worker_claim=result.pop('acceptance', 'unreported'))
    return result


def brief(result):
    keys = ('task_id', 'title', 'status', 'execution_status', 'acceptance_status', 'event', 'worker_pid',
            'legacy', 'child_pid', 'session_id', 'evidence_recorded', 'worker_claim', 'intervention',
            'result_path', 'review_of', 'correction_of')
    view = {k: result[k] for k in keys if result.get(k) is not None}
    # Keep list/status and the state mirror small without clipping the report itself.
    if len(view.get('intervention', '')) > 500:
        view.update(intervention=view['intervention'][:499] + '…', truncated=True)
    return view


def recent(parent, limit):
    tasks = []
    entries = (home() / 'tasks').glob('delegate-*')
    for entry in sorted(entries, key=lambda p: p.lstat().st_mtime_ns, reverse=True):
        try:
            out = lookup(entry.name)
            meta = metadata(out, parent)
            if 'verification_policy' in meta or (out / 'result.json').is_file():
                tasks.append(dict(brief(current(out)), title=meta['title']))
        except (OSError, ValueError, KeyError):
            continue  # other parents, pruned outputs or pre-upgrade entries
        if len(tasks) >= limit:
            break
    return tasks


def wait(out, seconds):
    """A decision deadline is not a request to stop the worker."""
    deadline = time.monotonic() + seconds
    delay = .25
    while True:
        result = current(out)
        if result['execution_status'] in TERMINAL:
            return result
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return dict(brief(result), event='wait_deadline', message='Worker still active; extend wait or cancel.')
        time.sleep(min(delay, remaining))
        delay = min(delay * 2, 3)

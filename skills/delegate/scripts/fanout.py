"""Run independent read-only tasks a few at a time, inside one parent call."""
import argparse
import json
import os
import sys
import time
from pathlib import Path

import registry
import session
import worker

CAP = 8
VARIABLE = 'DELEGATE_MAX_PARALLEL'


def declared(text):
    """Parse the environment form of the limit."""
    if not text.isdecimal() or not 1 <= int(text) <= CAP:
        raise ValueError(f'{VARIABLE} must be an integer from 1 to {CAP}')
    return int(text)


def limit():
    """Capacity is declared by the user, never probed: a server may only queue requests."""
    if os.getenv(VARIABLE):
        return declared(os.environ[VARIABLE])
    path = registry.home() / 'parallel.json'
    if not path.is_file():
        return 1
    value = registry.read(path).get('max_parallel', 1)
    if type(value) is not int or not 1 <= value <= CAP:
        raise ValueError(f'max_parallel in {path} must be an integer from 1 to {CAP}')
    return value


def summary(task, result):
    view = dict(task_file=task, **{k: result[k] for k in (
        'task_id', 'status', 'intervention', 'result_path', 'evidence_recorded', 'report_format') if result.get(k) is not None})
    for key in ('summary', 'intervention'):
        value = result.get(key)
        if value:
            view[key] = value[:240]
    view['unresolved_issue_count'] = len(result.get('unresolved_issues', []))
    return view


def healthy(result):
    return result['status'] == 'completed' and result.get('evidence_recorded') and not result.get('intervention')


def launch(argv):
    # A finished worker publishes its report just before releasing its slot.
    deadline = time.monotonic() + 10
    while True:
        try:
            return worker.launch(argv, True, None)
        except session.Busy:
            if time.monotonic() >= deadline:
                raise
            time.sleep(.25)


def main(argv):
    p = argparse.ArgumentParser(prog='delegate.sh fan-out', description=__doc__, allow_abbrev=False,
                                epilog='Other launch options (--cwd, --agent, --type, --timeout, ...) apply to every task.')
    p.add_argument('--pilot', required=True, metavar='ID', help='accepted read-only task that proved the contract')
    p.add_argument('--task-file', action='append', required=True, type=Path)
    p.add_argument('--wait-timeout', type=int, default=registry.WAIT_LIMIT)
    args, common = p.parse_known_args(argv)
    if os.getenv('FREEHAND_DELEGATE_DEPTH', '0') != '0' or os.getenv('FREEHAND_DELEGATE_TASK_ID'):
        print('delegate: refusing nested delegation', file=sys.stderr)
        return 3
    slots = limit()
    if slots < 2:
        raise ValueError(f'parallel mode is off; set {VARIABLE} or max_parallel in {registry.home() / "parallel.json"} '
                         'or run the tasks one at a time')
    if args.wait_timeout <= 0:
        p.error('invalid timeout')
    queue = [str(f.resolve(strict=True)) for f in args.task_file]
    if len(set(queue)) != len(queue):
        p.error('duplicate task file')
    deadline = time.monotonic() + args.wait_timeout
    running, done, stopped, delay = {}, [], None, .25
    while running or queue and not stopped:
        while queue and not stopped and len(running) < slots:
            task = queue[0]
            try:
                started = launch(['start', '--parallel-pilot', args.pilot, '--read-only',
                                  '--task-file', task, *common])
            except (OSError, ValueError, session.Busy) as exc:
                stopped = 'launch failed: ' + str(exc)[:240]
                break
            queue.pop(0)
            running[started['task_id']] = task
        finished = False
        for task_id in list(running):
            result = registry.current(registry.lookup(task_id))
            if result['execution_status'] not in registry.TERMINAL:
                continue
            done.append(summary(running.pop(task_id), result))
            finished = True
            if not healthy(result):
                stopped = stopped or 'a report failed or needs a decision: ' + task_id
        if time.monotonic() >= deadline:
            break
        if running and not finished:
            time.sleep(min(delay, max(0, deadline - time.monotonic())))
            delay = min(delay * 2, 3)
    active = [dict(task_id=i, task_file=t) for i, t in running.items()]
    event = 'wait_deadline' if active else 'stopped' if stopped else 'completed'
    print(json.dumps(dict(event=event, reason=stopped, finished=done, running=active, not_started=queue),
                     separators=(',', ':')))
    return 7 if active else 1 if stopped else 0

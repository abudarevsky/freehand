"""Ask a fresh Freehand session. Commands: ask, list, wait, cancel, result, check-access."""
import argparse
import os
import re
import secrets
import subprocess as sp
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import agents
import hook
import report
import registry
import worker
import selection
import session
import tools

COMMANDS = ('ask', 'list', 'wait', 'cancel', 'result', 'check-access')


def parse(argv):
    cmd = argv[0] if argv else ''
    p = argparse.ArgumentParser(prog='delegate.sh ' + (cmd if cmd in COMMANDS else ''), description=__doc__, allow_abbrev=False)
    if cmd not in COMMANDS:
        p.add_argument('command', choices=COMMANDS)
        p.parse_args(argv[:1])
    p.set_defaults(cmd=cmd)
    if cmd != 'ask':
        if cmd == 'list':
            p.add_argument('--limit', type=int, default=20)
        else:
            p.add_argument('task_id')
        if cmd == 'check-access':
            p.add_argument('paths', nargs='+')
        if cmd in ('wait', 'cancel'):
            p.add_argument('--timeout', type=int, default=30 if cmd == 'cancel' else registry.WAIT_LIMIT)
        args = p.parse_args(argv[1:])
        if not 1 <= getattr(args, 'limit', 1) <= 100 or getattr(args, 'timeout', 1) <= 0:
            p.error('expected a positive timeout or list limit (1–100)')
        return args
    src = p.add_mutually_exclusive_group()
    src.add_argument('task', nargs='?', metavar='REQUEST', help='what to find out or do; omit it to read standard input')
    src.add_argument('--task-file', type=Path, help='read the request from a file')
    src.add_argument('--piped', help=argparse.SUPPRESS)  # standard input, handed to the detached worker
    p.add_argument('--cwd', type=Path, default=Path.cwd())
    p.add_argument('--read-only', action='store_true', help='enforce text inspection only: no writes, builds or scripts')
    p.add_argument('--title', help='short session title (default: taken from the request)')
    p.add_argument('--wait-timeout', type=int, default=registry.WAIT_LIMIT, help='stop waiting after SECONDS; the session continues')
    p.add_argument('--timeout', type=int, default=0, help='stop the session after SECONDS (0 = unlimited)')
    p.add_argument('--agent', type=Path, help='JSON role or Markdown with YAML front matter')
    for flag in ('model', 'provider', 'api-base', 'api-key-env', 'effort'):
        p.add_argument('--' + flag, help='override the agent or parent session')
    p.add_argument('--env', action='append', default=[], metavar='KEY=VALUE')
    p.add_argument('--env-file', type=Path, action='append', default=[])
    p.add_argument('--freehand-bin', type=Path)
    p.add_argument('--output-dir', type=Path, default=Path(tempfile.gettempdir()) / 'freehand-delegate')
    args = p.parse_args(argv[1:])
    if args.task is None and args.task_file is None:
        if args.piped is None:
            args.piped = '' if sys.stdin.isatty() else sys.stdin.read()
        args.task = args.piped
    if args.task is not None and not args.task.strip():
        p.error('empty request')
    if args.timeout < 0 or args.wait_timeout <= 0:
        p.error('invalid timeout')
    return args


def command(a, options):
    binary = a.freehand_bin or tools.find('freehand')
    if not binary or not Path(binary).is_file() or not os.access(binary, os.X_OK):
        raise ValueError('no freehand executable found; use --freehand-bin')
    argv = [str(Path(binary).absolute()), '-p', '-', '--json']
    for key, value in options.items():
        argv += ['--' + key.replace('_', '-'), value]
    env = os.environ.copy()
    entries = []
    for path in a.env_file:
        entries += [s for s in path.read_text(encoding='utf-8').splitlines() if s and not s.startswith('#')]
    for pair in entries + a.env:
        key, sep, value = pair.partition('=')
        if not sep or not re.fullmatch('[a-zA-Z_][a-zA-Z_0-9]*', key) or '\x00' in value:
            raise ValueError('invalid environment assignment (expected KEY=VALUE)')
        env[key] = value
    env['FREEHAND_DELEGATE_DEPTH'] = '1'
    return argv, env


def project(cwd):
    try:
        return Path(os.fsdecode(report.git(cwd, 'rev-parse', '--show-toplevel')).rstrip('\r\n')).resolve()
    except (OSError, sp.CalledProcessError):
        return cwd


def task_title(a, task, redact):
    """Use the same short label for Delegate records and Freehand's first prompt line."""
    title = ' '.join((a.title or '').split())
    if not title:
        for line in task.splitlines():
            line = line.strip().strip('#* ').strip()
            line = re.sub(r'^(?:(?:delegated? )?task|mission|objective|goal|title)\s*:\s*', '', line, flags=re.I)
            if not line or line.casefold().rstrip(':') in {
                    'task', 'delegate task', 'delegated task', 'mission', 'objective', 'goal', 'title',
                    'instructions', 'context', 'scope'}:
                continue
            if line.startswith(('```', '---', '<!--')):
                continue
            title = re.split(r'(?<=[.!?])\s+', line, maxsplit=1)[0].rstrip('.')
            break
        if not title:
            title = a.task_file.stem if a.task_file else 'Untitled assignment'
    title = redact(title.encode()).decode()
    title = ' '.join(''.join(c if c.isprintable() else ' ' for c in title).split()) or 'Untitled assignment'
    if len(title) > 80:
        cut = title.rfind(' ', 40, 80)
        title = title[:cut if cut > 0 else 79].rstrip(' ,;:-') + '…'
    return title


def run(a, parent, cwd, root, ready):
    agent = agents.load(a.agent.resolve(strict=True)) if a.agent else {}
    if a.read_only:
        agent.setdefault('policy', {})
    options = selection.resolve(a, agent, parent)
    argv, env = command(a, options)
    execution = dict(verified=False, model=options['model'], provider=options['provider'], effort=options.get('effort'),
                     agent=agent.get('name'), policy='pre_bash' if 'policy' in agent else None)
    hook.preflight(env, agent.get('policy'), cwd)
    task = a.task_file.read_text(encoding='utf-8') if a.task_file else a.task
    if not task.strip() or '\x00' in task:
        raise ValueError('empty or invalid request')
    title = task_title(a, task, session.redactor(env, options.get('api_key_env')))
    task_id = time.strftime('delegate-%Y%m%d-%H%M%S-') + secrets.token_hex(8)
    env['FREEHAND_DELEGATE_TASK_ID'] = task_id
    out = a.output_dir.resolve() / task_id
    out.mkdir(parents=True, mode=0o700)
    if 'policy' in agent:
        hook.bind(env, agent['policy'], root, out, read_only=a.read_only)
    prompt = agents.compose(task, agent, root, a.read_only, title)
    (out / 'task.md').write_text(prompt + '\n' + report.ANSWER, encoding='utf-8')
    state = dict(task_id=task_id, cwd=str(cwd), timeout=a.timeout, started_epoch=int(time.time()), title=title,
                 parent_session=Path(parent).name if parent else None,
                 parent_path=str(Path(parent).resolve()) if parent else None,
                 read_only=a.read_only, execution=execution, policy=agent.get('policy'), checkout=str(root))
    with session.exclusive('lifetime:' + task_id):
        registry.atomic(out / 'task.json', state)
        registry.transition(out, 'pending', title=title)
        registry.register(out)
        ready(out)
        registry.publish(out, session.execute(out, state, argv, env, options.get('api_key_env')))


@contextmanager
def reserve(parent, root, read_only):
    """One session at a time. Read-only ones may overlap, up to the capacity the user declared."""
    identity = 'parent:' + (parent or 'standalone')
    slots = registry.parallel() if read_only else 1
    if slots < 2:
        with session.exclusive(identity), session.exclusive(root):
            yield
        return
    with session.exclusive(identity, shared=True), session.exclusive(root, shared=True):
        for slot in range(slots):
            lock = session.exclusive(f'slot:{identity}:{slot}')
            try:
                lock.__enter__()
            except session.Busy:
                continue
            try:
                yield
            finally:
                lock.__exit__(None, None, None)
            return
        raise session.Busy('all parallel slots are in use')


def child(a, ready):
    """Runs detached, so an interrupted caller never loses the session."""
    parent = os.environ.pop('FREEHAND_SESSION', None)
    for var in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR'):
        os.environ.pop(var, None)
    cwd = a.cwd.resolve(strict=True)
    if not cwd.is_dir():
        raise ValueError('invalid working directory')
    root = project(cwd)
    with reserve(parent, root, a.read_only):
        run(a, parent, cwd, root, ready)


def ask(argv, a):
    """One request, one answer. Queue behind other work instead of failing."""
    if a.piped is not None:
        argv = [*argv, '--piped=' + a.piped]
    deadline = time.monotonic() + a.wait_timeout
    waiting = False
    while True:
        try:
            task_id = worker.launch(argv)
            break
        except session.Busy:
            if time.monotonic() >= deadline:
                raise
            if not waiting:
                print('delegate: waiting for earlier delegated work to finish', file=sys.stderr, flush=True)
            waiting = True
            time.sleep(min(2, max(0, deadline - time.monotonic())))
    print(f'delegate: {task_id} started; if this call is interrupted, run: wait {task_id}', file=sys.stderr, flush=True)
    return show(registry.wait(registry.lookup(task_id), max(0, deadline - time.monotonic())))


def show(result):
    print(report.render(result))
    return {'completed': 0, 'timed_out': 4, 'cancelled': 5, 'pending': 7, 'running': 7}.get(result['status'], 1)


def main(argv):
    os.umask(0o077)
    if os.getenv('FREEHAND_DELEGATE_DEPTH', '0') != '0' or os.getenv('FREEHAND_DELEGATE_TASK_ID'):
        print('delegate: refusing nested delegation', file=sys.stderr)
        return 3
    a = parse(argv)
    if a.cmd == 'ask':
        return ask(argv, a)
    parent = os.getenv('FREEHAND_SESSION')
    if a.cmd == 'list':
        for task in registry.recent(parent, a.limit):
            print(task['task_id'], task['status'], task.get('title', ''))
        return 0
    out = registry.lookup(a.task_id)
    meta = registry.metadata(out, parent)
    if a.cmd == 'check-access':
        allowed = agents.check_paths(meta, a.paths)
        for name, ok in allowed.items():
            print('allowed' if ok else 'denied', name)
        return 0 if all(allowed.values()) else 1
    if a.cmd == 'result':
        return show(registry.current(out))
    if a.cmd == 'cancel' and registry.current(out)['status'] not in registry.TERMINAL:
        (out / 'cancel.request').touch()
    return show(registry.wait(out, a.timeout))


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit('delegate: interrupted; the session may still be running. Use list, then wait ID.')
    except session.Busy as exc:
        print('delegate:', exc, file=sys.stderr)
        sys.exit(6)
    except (OSError, ValueError) as exc:
        print('delegate:', exc, file=sys.stderr)
        sys.exit(2)

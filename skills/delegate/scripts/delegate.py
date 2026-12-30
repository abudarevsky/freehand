"""Freehand tasks. Commands: ask, run, start, fan-out, list, status, wait, cancel, result, gate, decide, check-access."""
import argparse
import os
import re
import secrets
import subprocess as sp
import sys
import tempfile
import time
from contextlib import contextmanager, nullcontext
from pathlib import Path

import agents
import fanout
import hook
import report
import registry
import verification
import worker
import selection
import session
import tools


def parse(argv):
    commands = ('ask', 'start', 'run', 'list', 'status', 'wait', 'cancel', 'result', 'gate', 'decide', 'check-access')
    cmd = argv[0] if argv and argv[0] in commands else 'foreground'
    if cmd != 'foreground':
        argv = argv[1:]
    p = argparse.ArgumentParser(prog='delegate.sh', description=__doc__, allow_abbrev=False,
                                epilog='Policy query: delegate.sh check-access TASK_ID RELATIVE_FILE... [--output-dir DIR]')
    p.add_argument('--output-dir', type=Path, default=Path(tempfile.gettempdir()) / 'freehand-delegate')
    p.set_defaults(cmd=cmd)
    if cmd not in ('foreground', 'start', 'run', 'ask'):
        if cmd == 'list':
            p.add_argument('--limit', type=int, default=20)
        else:
            p.add_argument('task_id')
        if cmd == 'check-access':
            p.add_argument('paths', nargs='+')
        if cmd in ('wait', 'cancel', 'gate'):
            p.add_argument('--timeout', type=int, default=30 if cmd == 'cancel' else registry.WAIT_LIMIT)
        if cmd == 'decide':
            p.add_argument('decision', choices=('accepted', 'rejected'))
            p.add_argument('--reason', required=True)
            p.add_argument('--review', metavar='ID')
            p.add_argument('--checked', metavar='TEXT', help='what the parent verified itself; accepts a report without evidence')
        args = p.parse_args(argv)
        if not 1 <= getattr(args, 'limit', 1) <= 100 or getattr(args, 'timeout', 1) <= 0:
            p.error('expected a positive deadline or list limit (1–100)')
        return args
    if cmd in ('run', 'ask'):
        p.add_argument('--wait-timeout', type=int, default=registry.WAIT_LIMIT)
    follow = p.add_mutually_exclusive_group()
    follow.add_argument('--review-of', metavar='ID', help='guarded read-only review of the actual checkout')
    follow.add_argument('--assert', dest='asserting', metavar='ID',
                        help='prove the acceptance criteria of a finished task in a fresh session that may build and run it')
    follow.add_argument('--correction-of', metavar='ID', help='correct rejected work, preserving verification requirements')
    p.add_argument('--require-review', action='store_true')
    p.add_argument('--acceptance', type=Path, metavar='FILE',
                   help='parent-written criteria (lines like "C1: outcome"), fixed before work and proved with --assert')
    p.add_argument('--parallel-pilot', metavar='ID', help=argparse.SUPPRESS)  # set by fan-out
    p.add_argument('--gate', type=Path, help='trusted parent-run Bash gate file to pin before execution')
    src = p.add_mutually_exclusive_group()
    if cmd == 'ask':
        src.add_argument('request', nargs='?', help='what to find out; omit it to read standard input')
    src.add_argument('--task')
    src.add_argument('--task-file', type=Path)
    p.add_argument('--cwd', type=Path, default=Path.cwd())
    p.add_argument('--read-only', action='store_true', help='require read-only pre_bash guard and audit Git changes')
    p.add_argument('--title', help='short session title (default: derive from task text)')
    p.add_argument('--isolation', choices=('context', 'worktree'), default='context')
    p.add_argument('--timeout', type=int, default=0, help='hard execution limit in seconds (0 = unlimited)')
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--agent', type=Path, help='JSON agent or Markdown with YAML front matter')
    mode.add_argument('--type', choices=('batch',), help='execution method without an agent')
    for flag in ('model', 'provider', 'api-base', 'api-key-env', 'effort'):
        p.add_argument('--' + flag, help='override agent or parent session selection')
    p.add_argument('--freehand-bin', type=Path)
    p.add_argument('--env', action='append', default=[], metavar='KEY=VALUE')
    p.add_argument('--env-file', type=Path, action='append', default=[])
    args = p.parse_args(argv)
    if cmd == 'ask':
        if (args.review_of or args.asserting or args.correction_of or args.require_review or args.acceptance
                or args.gate or args.isolation != 'context'):
            p.error('ask only returns an answer; use run for tracked implementation work')
        args.task = args.request if args.task is None else args.task
        if args.task is None and args.task_file is None:
            args.task = '' if sys.stdin.isatty() else sys.stdin.read()
            args.piped = ['--task=' + args.task]  # the detached worker has no standard input
        if args.task is not None and not args.task.strip():
            p.error('empty request')
    if args.asserting:
        if args.read_only:
            p.error('assertion sessions build and run the work; use --review-of for a read-only review')
        args.review_of = args.asserting
    elif args.task is None and args.task_file is None:
        p.error('one of the arguments --task --task-file is required')
    if args.review_of or args.correction_of:
        if args.isolation != 'context' or args.gate or args.require_review or args.acceptance:
            p.error('follow-up must use the original checkout and verification requirements')
        if args.review_of and not args.asserting:
            args.read_only = True
    if args.parallel_pilot and (not args.read_only or args.review_of or args.correction_of or args.gate
                                or args.require_review or args.acceptance or args.isolation != 'context'):
        p.error('parallel tasks are independent read-only tasks, without follow-up, gate or worktree')
    if args.timeout < 0 or getattr(args, 'wait_timeout', 1) <= 0:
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
        if a.review_of and not re.match(r'review\b', title, re.I):
            title = 'Review: ' + title
        elif a.correction_of:
            title = 'Correction: ' + title
    title = redact(title.encode()).decode()
    title = ' '.join(''.join(c if c.isprintable() else ' ' for c in title).split()) or 'Untitled assignment'
    if len(title) > 80:
        cut = title.rfind(' ', 40, 80)
        title = title[:cut if cut > 0 else 79].rstrip(' ,;:-') + '…'
    return title


def run(a, parent, cwd, root, policy, ready):
    agent = agents.load(a.agent.resolve(strict=True)) if a.agent else {}
    if a.read_only:
        agent.setdefault('policy', {})
    kind = agent.get('type', a.type)
    options = selection.resolve(a, agent, parent)
    argv, env = command(a, options)
    execution = dict(verified=False, model=options['model'], provider=options['provider'], effort=options.get('effort'),
                     agent=agent.get('name'), agent_path=str(a.agent.resolve()) if a.agent else None,
                     type=kind, policy='pre_bash' if 'policy' in agent else None)
    hook.preflight(env, agent.get('policy'), cwd)
    task = a.task_file.read_text(encoding='utf-8') if a.task_file else a.task or ''
    if not (task.strip() or a.asserting) or '\x00' in task:
        raise ValueError('empty or invalid task')
    title = task_title(a, task, session.redactor(env, options.get('api_key_env')))
    accept = policy.get('acceptance') if not a.review_of else None
    listing = '\n'.join(f'- {name}: {text}' for name, text in (accept or {}).get('criteria', a.criteria))
    if accept:
        task += ('\n\n## Acceptance criteria (fixed by the parent)\n' + listing +
                 '\n\nA separate session will prove each one against the real result. Report any criterion you '
                 'could not meet and any requested part you left out.')
    if a.asserting:
        env['PYTHONDONTWRITEBYTECODE'] = '1'  # do not litter the checkout under test
        env['PYTEST_ADDOPTS'] = (env.get('PYTEST_ADDOPTS', '') + ' -p no:cacheprovider').strip()
        task = ('Prove or disprove each acceptance criterion for ' + a.review_of + ' against the real result in this '
                'checkout. You did not write it; its documentation, tests and reports are claims.\n\n## Criteria\n' + listing +
                '\n\n## Method\nExercise the behavior: build, run the tests and drive the program as a user would, including '
                'a case that should fail. Read only the code you need. Existing tests count only if they check the '
                'criterion through the real result without enabling anything it does not enable itself. Look at '
                'user-visible output, not only its text. Do not change the checkout: put builds, data and scripts in a new temporary '
                'directory outside it. Do not repair anything or decide acceptance.\n\n## Findings\nReturn exactly one '
                'finding per criterion with the criterion ID as its `id`: `confirmed` (you saw it hold), `contradicted` (you '
                'saw it fail), `weak` (partly shown) or `unverified` (say why). Evidence is the command and its '
                'outcome, or file:line. Keep each to two sentences. Add separate `new` findings only for problems '
                'that could lose data, mislead the user or break a stated requirement.' + ('\n\n' + task if task.strip() else ''))
    elif a.review_of:
        task = ('Independent read-only review of ' + a.review_of + '. Challenge claims against the actual files. '
                'Look for counterexamples and omissions. '
                'Cite file:line evidence. List unmet or unverified criteria in unresolved_issues. '
                'Do not repair, run builds or decide acceptance.\n\n' + task)
    task_id = time.strftime('delegate-%Y%m%d-%H%M%S-') + secrets.token_hex(8)
    env['FREEHAND_DELEGATE_TASK_ID'] = task_id
    out = a.output_dir.resolve() / task_id
    extra = {}
    if a.isolation == 'worktree':
        target = out.parent / 'worktrees' / task_id
        target.parent.mkdir(parents=True, exist_ok=True)
        branch = 'delegate/' + task_id
        try:
            base = report.git(cwd, 'rev-parse', '--verify', 'HEAD^{commit}').decode().strip()
            prefix = os.fsdecode(report.git(cwd, 'rev-parse', '--show-prefix')).rstrip('\r\n')
            report.git(cwd, 'worktree', 'add', '-b', branch, target, base)
        except (OSError, sp.CalledProcessError):
            raise ValueError('cannot add worktree; check Git, HEAD and output directory')
        extra = dict(worktree_path=str(target), branch=branch, base=base)
        root, cwd = target.resolve(strict=True), target / prefix
    track = policy['require_review'] or 'gate' in policy or bool(a.review_of)
    if track:
        if out.is_relative_to(root):
            raise ValueError('use an output directory outside the verified checkout')
        if not a.review_of:
            verification.fingerprint(root)  # fail before launch on unsupported inputs
    out.mkdir(parents=True, mode=0o700)
    if 'policy' in agent:
        hook.bind(env, agent['policy'], root, out, read_only=a.read_only)
    prompt = agents.compose(task, agent, kind, root, a.read_only, title)
    (out / 'task.md').write_text(prompt + '\n' + (report.ANSWER if a.cmd == 'ask' else report.CONTRACT), encoding='utf-8')
    state = dict(answer=a.cmd == 'ask', task_id=task_id, cwd=str(cwd), timeout=a.timeout, started_epoch=int(time.time()),
                 isolation=a.isolation, parent_session=Path(parent).name if parent else None, title=title,
                 parent_path=str(Path(parent).resolve()) if parent else None, verification_policy=policy,
                 review_of=a.review_of, correction_of=a.correction_of,
                 read_only=a.read_only, asserting=bool(a.asserting), execution=execution, policy=agent.get('policy'), checkout=str(root), **extra)
    worktree_lock = session.exclusive(root) if a.isolation == 'worktree' else nullcontext()
    with worktree_lock, session.exclusive('lifetime:' + task_id):
        registry.atomic(out / 'task.json', state)
        registry.transition(out, 'pending', title=title)
        registry.register(out)
        if ready:
            ready(out, registry.read(out / 'state.json'))
        result = session.execute(out, state, argv, env, options.get('api_key_env'))
        if track and result['execution_status'] == 'completed':
            try:
                result['snapshot'] = verification.fingerprint(root)
                if a.review_of and result['snapshot'] != a.expected_snapshot:
                    raise ValueError('implementation changed during review: '
                                     + (', '.join(result.get('modified_files', [])[:5]) or 'unknown files'))
            except (OSError, ValueError) as exc:
                result.update(status='failed', execution_status='failed', event='failed')
                result['unresolved_issues'].append(str(exc)[:240])
        if a.asserting:
            result['assertions'] = report.assertions(a.criteria, result.get('findings', []))
        registry.publish(out, result)
        return result


@contextmanager
def reserve(parent, root, pilot, output_dir):
    """One writer-capable task alone, or several read-only tasks up to the declared limit."""
    identity = 'parent:' + (parent or 'standalone')
    if not pilot:
        with session.exclusive(identity), session.exclusive(root):
            yield
        return
    out = registry.lookup(pilot, output_dir)
    meta = registry.metadata(out, parent)
    if (registry.current(out)['acceptance_status'] != 'accepted' or not meta.get('read_only')
            or meta['checkout'] != str(root)):
        raise ValueError('fan-out needs an accepted read-only pilot from this checkout')
    with session.exclusive(identity, shared=True), session.exclusive(root, shared=True):
        for slot in range(fanout.limit()):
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


def manage(a, parent):
    if a.cmd == 'list':
        return registry.recent(parent, a.limit), 0
    out = registry.lookup(a.task_id, a.output_dir if a.cmd == 'check-access' else None)
    meta = registry.metadata(out, parent)
    if 'verification_policy' not in meta and not (a.cmd == 'check-access' and 'policy' in meta):
        if a.cmd not in ('status', 'result') or not (out / 'result.json').is_file():
            raise ValueError('legacy tasks support only historical status and result')
    if a.cmd == 'check-access':
        allowed = agents.check_paths(meta, a.paths)
        return allowed, 0 if all(allowed.values()) else 1
    if a.cmd in ('gate', 'decide'):
        with session.exclusive('parent:' + (parent or 'standalone')), session.exclusive(meta['checkout']):
            if a.cmd == 'gate':
                check = verification.gate(out, meta, a.timeout)
                return check, {'passed': 0, 'timed_out': 4}.get(check['status'], 1)
            return verification.decide(out, meta, parent, a.decision, a.reason, a.review, a.checked), 0
    if a.cmd == 'cancel' and registry.current(out)['execution_status'] not in registry.TERMINAL:
        (out / 'cancel.request').touch()
    if a.cmd in ('wait', 'cancel'):
        result = registry.wait(out, a.timeout)
        return result, 0 if a.cmd == 'cancel' and result['status'] == 'cancelled' else code(result)
    result = registry.current(out)
    if a.cmd == 'status':
        return registry.brief(result), 0
    return result, 0 if result['execution_status'] in registry.TERMINAL else 1


def code(result):
    return {'completed': 0, 'timed_out': 4, 'cancelled': 5}.get(result['status'],
            7 if result.get('event') == 'wait_deadline' else 1)


def ask(argv, seconds):
    """One question, one answer. Queue behind other work instead of failing; never lose a started session."""
    deadline = time.monotonic() + seconds
    waiting = False
    while True:
        try:
            started = worker.launch(argv, True, None)
            break
        except session.Busy:
            if time.monotonic() >= deadline:
                raise
            if not waiting:
                print('delegate: waiting for earlier delegated work to finish', file=sys.stderr, flush=True)
            waiting = True
            time.sleep(min(2, max(0, deadline - time.monotonic())))
    task_id = started['task_id']
    print(f'delegate: {task_id} started; if this call is interrupted, run: wait {task_id}', file=sys.stderr, flush=True)
    result = registry.wait(registry.lookup(task_id), max(0, deadline - time.monotonic()))
    if result['execution_status'] not in registry.TERMINAL:
        print(f'[{task_id} still running; continue with: wait {task_id}]')
    else:
        print(report.render(result))
    return code(result)


def main(a, ready=None, argv=None):
    os.umask(0o077)
    if os.getenv('FREEHAND_DELEGATE_DEPTH', '0') != '0' or os.getenv('FREEHAND_DELEGATE_TASK_ID'):
        print('delegate: refusing nested delegation', file=sys.stderr)
        return 3
    if not ready and a.cmd == 'ask':
        return ask([*argv, *getattr(a, 'piped', [])], a.wait_timeout)
    if not ready and a.cmd in ('start', 'run'):
        result = worker.launch(sys.argv[1:], a.cmd == 'start', getattr(a, 'wait_timeout', None))
        print(report.render(result))
        return 0 if a.cmd == 'start' else code(result)
    parent = os.environ.pop('FREEHAND_SESSION', None)
    for var in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR'):
        os.environ.pop(var, None)
    if a.cmd not in ('foreground', 'start', 'run', 'ask'):
        result, rc = manage(a, parent)
        print(report.render(result))
        return rc
    policy = verification.plan(a.gate, a.require_review, a.acceptance)
    a.criteria = []
    target = a.review_of or a.correction_of
    prior = None
    if target:
        out = registry.lookup(target, a.output_dir)
        prior = registry.metadata(out, parent)
        if 'verification_policy' not in prior:
            raise ValueError('legacy tasks cannot authorize follow-up work')
        a.cwd = Path(prior['cwd'])
    cwd = a.cwd.resolve(strict=True)
    if not cwd.is_dir():
        raise ValueError('invalid working directory')
    root = project(cwd)
    if a.parallel_pilot and a.output_dir.resolve().is_relative_to(root):
        raise ValueError('use an output directory outside the checkout for parallel tasks')
    with reserve(parent, root, a.parallel_pilot, a.output_dir):
        if target:
            if str(root) != prior['checkout'] or prior.get('review_of'):
                raise ValueError('expected original implementation checkout')
            if a.review_of:
                original = verification.pending(out)
                if not original.get('snapshot'):
                    raise ValueError('configure --require-review before implementation')
                verification.unchanged(prior, original)
                a.expected_snapshot = original['snapshot']
                if a.asserting:
                    if 'acceptance' not in prior['verification_policy']:
                        raise ValueError('that task was launched without --acceptance; use --review-of')
                    a.criteria = prior['verification_policy']['acceptance']['criteria']
                    a.title = a.title or 'Prove: ' + (prior.get('title') or out.name)
            else:
                if registry.current(out)['acceptance_status'] != 'rejected':
                    raise ValueError('corrective work requires a rejected task')
                policy = prior['verification_policy']
        result = run(a, parent, cwd, root, policy, ready)
    if not ready:
        print(report.render(result))
    return code(result)


if __name__ == '__main__':
    try:
        argv = sys.argv[1:]
        sys.exit(fanout.main(argv[1:]) if argv[:1] == ['fan-out'] else main(parse(argv), argv=argv))
    except KeyboardInterrupt:
        sys.exit('delegate: interrupted; detached work may still be running. Use list before retrying.')
    except session.Busy as exc:
        print('delegate:', exc, file=sys.stderr)
        sys.exit(6)
    except (OSError, ValueError) as exc:
        print('delegate:', exc, file=sys.stderr)
        sys.exit(2)

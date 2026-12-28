"""Opt-in registration and session-local binding for Freehand 0.1.6 pre_bash."""
import hashlib
import json
import os
import shlex
import subprocess as sp
import sys
import tempfile
from pathlib import Path

import agents
import tools

POLICY = 'DELEGATE_ACCESS_POLICY'
ROOT = 'DELEGATE_PROJECT_ROOT'
DIGEST = 'DELEGATE_POLICY_SHA256'
MARK = ' # freehand-delegate:pre_bash:v1'


def command():
    # Freehand uses a shell for hooks. Do not start Python on ordinary calls,
    # even if the delegated skill has since been moved or uninstalled.
    python = Path(sys.executable).as_posix()  # preserve virtual-environment symlink
    script = Path(__file__).resolve().as_posix()
    return ('if [ -n "${DELEGATE_ACCESS_POLICY+x}${DELEGATE_PROJECT_ROOT+x}${DELEGATE_POLICY_SHA256+x}" ]; '
            f'then exec {shlex.quote(python)} -EsB {shlex.quote(script)}; fi' + MARK)


def settings(env, cwd):
    home = env.get('FREEHAND_HOME') or Path(env.get('HOME') or Path.home()) / '.freehand'
    return Path(cwd) / home / 'config.json'


def entries(path):
    data = json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=agents.unique) if path.exists() else {}
    if not isinstance(data, dict) or not isinstance(data.get('hooks', {}), dict):
        raise ValueError('invalid Freehand settings or hooks')
    raw = data.get('hooks', {}).get('pre_bash', [])
    if not isinstance(raw, (str, dict, list)):
        raise ValueError('invalid Freehand pre_bash hook configuration')
    return data, raw if isinstance(raw, list) else [raw]


def edit(add):
    path = settings(os.environ, Path.cwd())
    if path.is_symlink():
        raise ValueError('refusing to replace a symlinked config.json; manage hooks manually')
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with (path.parent / 'config.lock').open('a+b') as lock:
        if os.name == 'nt':
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        data, previous = entries(path)
        keep = [item for item in previous if not (isinstance(item, str) and item.endswith(MARK))]
        if add:
            keep.append(command())
        if previous == keep:
            return
        hooks = data.setdefault('hooks', {})
        if keep:
            hooks['pre_bash'] = keep
        else:
            del hooks['pre_bash']
            if not hooks:
                del data['hooks']
        with tempfile.NamedTemporaryFile('w', dir=path.parent, delete=False, encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write('\n')
        os.replace(f.name, path)


def preflight(env, policy, cwd):
    # Reserved variables cannot leak in from a caller, --env or --env-file.
    for name in (POLICY, ROOT, DIGEST):
        env.pop(name, None)
    if policy is None:
        return
    if env.get('FREEHAND_HOME') and not Path(env['FREEHAND_HOME']).is_absolute():
        raise ValueError('policy requires an absolute FREEHAND_HOME')
    if command() not in entries(settings(env, cwd))[1]:
        raise ValueError('policy requires this skill’s pre_bash hook; run scripts/python.sh scripts/hook.py install')
    from guard import parser
    parser()
    try:
        agents.denied(policy, ['.delegate-check'])  # exercise Git before starting Freehand
    except sp.SubprocessError:
        raise ValueError('Git could not evaluate the requested policy') from None


def bind(env, policy, root, out, read_only=False):
    snapshot = out / 'policy.json'
    body = json.dumps(policy, sort_keys=True).encode()
    snapshot.write_bytes(body)
    mode = b'read-only\0' if read_only else b''
    env.update({POLICY: str(snapshot), ROOT: str(root.resolve(strict=True)), DIGEST: hashlib.sha256(mode + body).hexdigest()})


def check(env, stream):
    if not any(k in env for k in (ROOT, POLICY, DIGEST)):
        return
    from guard import validate
    if not all(env.get(k) for k in (ROOT, POLICY, DIGEST)):
        raise ValueError('incomplete session policy; relaunch from the parent')
    path, root = Path(env[POLICY]), Path(env[ROOT])
    if not path.is_absolute() or not root.is_absolute() or not root.is_dir():
        raise ValueError('invalid policy or project root')
    body = path.read_bytes()
    read_only = hashlib.sha256(b'read-only\0' + body).hexdigest() == env[DIGEST]
    if not read_only and hashlib.sha256(body).hexdigest() != env[DIGEST]:
        raise ValueError('policy snapshot changed; request a fresh task')
    policy = agents.parse_policy(body.decode('utf-8'), is_json=True)
    event = json.load(stream)
    if (not isinstance(event, dict) or event.get('event') != 'pre_bash' or not event.get('session') or
            not isinstance(event.get('command'), str) or not isinstance(event.get('cwd'), str)):
        raise ValueError('invalid Freehand pre_bash event')
    validate(event['command'], Path(event['cwd']), root, policy, read_only=read_only)


if __name__ == '__main__':
    try:
        if len(sys.argv) == 1:
            try:
                check(os.environ, sys.stdin.buffer)
            except (TypeError, AttributeError, IndexError):
                raise ValueError('cannot validate this Bash syntax; use simple literal commands') from None
        elif sys.argv[1:] in (['install'], ['remove']):
            install = sys.argv[1] == 'install'
            if install:
                from guard import parser
                try:
                    parser()
                except ValueError:
                    tools.install_parser()
                    parser()
            edit(install)
            print('Delegate pre_bash hook ' + ('registered' if install else 'removed'))
        else:
            sys.exit('usage: hook.py install|remove')
    except (OSError, KeyError, ValueError, RuntimeError, sp.SubprocessError) as exc:
        print('Delegate policy:', str(exc)[:240], file=sys.stderr)
        sys.exit(1)

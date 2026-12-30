"""Check prerequisites and install the delegate skill using Freehand’s Python when available."""
import argparse
import os
import shutil
import subprocess as sp
import sys
import tempfile
import time
from pathlib import Path

if sys.version_info < (3, 9):
    sys.exit('delegate: Python 3.9+ required')
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'scripts'))
import fanout
import hook
import registry
import tools


def probe(binary, *args, **kwargs):
    if not binary:
        return ''
    try:
        done = sp.run([binary, *args], text=True, capture_output=True, timeout=10, **kwargs)
        return done.stdout.strip() if done.returncode == 0 else ''
    except (OSError, sp.TimeoutExpired):
        return ''


def interpreter(cli):
    # Resolve the CLI symlink, NOT the interpreter symlink: the latter would
    # escape the virtual environment. Never execute arbitrary shebang arguments.
    binary = Path(cli).resolve()
    candidates = []
    with binary.open('rb') as f:
        first = f.readline(1024)
    if first.startswith(b'#!'):
        exe = Path(os.fsdecode(first[2:].strip()))
        if exe.is_absolute() and exe.name.lower().startswith('python'):
            candidates.append(exe)
    candidates.extend(binary.with_name(name) for name in ('python', 'python3', 'python.exe'))
    if not os.getenv('DELEGATE_PYTHON'):
        for path in candidates:
            if path.is_file() and probe(path, '-IB', '-c',
                    'import sys,freehand.cli; assert sys.version_info >= (3,9); print("ok")') == 'ok':
                return str(path), 'Freehand environment'
    return sys.executable, 'explicit or standalone fallback'


def detect():
    cli = tools.find('freehand', configured=False)
    help_text = probe(cli, '--help')
    if not all(flag in help_text for flag in ('--print', '--json', '--provider', '--model', '--effort')):
        sys.exit('delegate: compatible Freehand CLI required; set FREEHAND_BIN to its executable')
    python, kind = interpreter(cli)
    paths = {'python': python, 'freehand': cli}
    print(f'Python ({kind}): {python}\nFreehand: {cli}')
    for name in ('git', 'bash'):
        binary = tools.find(name, configured=False)
        if probe(binary, '--version'):
            paths[name] = binary
        print(f'{name}: {paths.get(name, "unavailable (optional)")}')
    if 'git' not in paths:
        print('No Git: policies, worktrees and change audits unavailable.')
    if 'bash' not in paths:
        print('Use the Python entry point directly. Freehand may need Bash for shell tools.')
    return paths


def yaml_available(python, packages):
    return probe(python, '-IB', '-c', 'import sys; sys.path.insert(0,sys.argv[1]); '
                 'import yaml; print(yaml.safe_load("test"))', packages) == 'test'


def install_yaml(python, runtime):
    # Optional, confined to this skill. No changes to the Freehand environment.
    packages = runtime / 'packages'
    with tempfile.TemporaryDirectory(dir=runtime) as tmp:
        stage = Path(tmp) / 'packages'
        if shutil.which('uv'):
            cmd = ['uv', 'pip', 'install', '--python', python]
        else:
            cmd = [python, '-Im', 'pip', 'install']
        sp.run([*cmd, '--target', stage, '--only-binary=:all:', 'PyYAML>=6,<7'], check=True)
        if not yaml_available(python, stage):
            sys.exit('delegate: installed PyYAML did not pass its parser check')
        if packages.exists():
            packages.rename(Path(tmp) / 'old')
        stage.rename(packages)


def configure(dest, paths, with_yaml):
    runtime = dest / 'scripts/.runtime'
    runtime.mkdir(exist_ok=True)
    if with_yaml and not yaml_available(paths['python'], runtime / 'packages'):
        install_yaml(paths['python'], runtime)
    for name in ('python', 'freehand', 'git'):
        path = runtime / name
        if name in paths:
            value = os.path.abspath(paths[name])
            if '\n' in value or '\r' in value:
                raise ValueError('tool paths cannot contain newlines')
            with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=runtime, delete=False) as f:
                f.write(value + '\n')
            os.replace(f.name, path)
        else:
            path.unlink(missing_ok=True)


def print_formats(paths, target):
    yaml = yaml_available(paths['python'], target / 'scripts/.runtime/packages')
    print('Agents: JSON' + (', Markdown/YAML' if yaml else ' only (use --with-yaml for Markdown/YAML)'))


def install_parallel(target):
    """The companion skill is instructions only; it runs the scripts of its sibling."""
    source = ROOT.with_name('delegate-parallel')
    dest = target.with_name('delegate-parallel')
    if source.resolve() == dest.resolve():
        return
    if target.name != 'delegate' or not source.is_dir() or dest.exists() or dest.is_symlink():
        print('delegate-parallel: not installed (needs a sibling source and a free "delegate" sibling)')
        return
    shutil.copytree(source, dest)


def retire(target):
    """Move the installed skills out of the skills directory; nothing is deleted."""
    tasks = registry.home() / 'tasks'
    for entry in tasks.glob('delegate-*') if tasks.is_dir() else ():
        try:
            state = registry.current(registry.lookup(entry.name))['execution_status']
        except (OSError, ValueError, KeyError):
            continue  # pruned or unreadable records are not running
        if state not in registry.TERMINAL:
            raise ValueError(f'{entry.name} is still running; wait for it or cancel it before upgrading')
    backup = registry.home() / 'backups' / f'{time.strftime("%Y%m%d-%H%M%S")}-{os.getpid()}'
    backup.mkdir(parents=True, mode=0o700)
    moved = []
    names = [target] + ([target.with_name('delegate-parallel')] if target.name == 'delegate' else [])
    for old in names:
        if old.exists():
            shutil.move(str(old), str(backup / old.name))
            moved.append((backup / old.name, old))
    print(f'Previous version moved to {backup}')
    return moved


def guard(target, python, wanted):
    """Register the pre_bash hook that read-only, reviewed and policy-bound tasks require."""
    script = target / 'scripts/hook.py'
    if wanted:
        done = sp.run([python, '-EsB', str(script), 'install'])
        if done.returncode == 0:
            return True
        print('WARNING: the skill is installed, but its guard is NOT.', file=sys.stderr)
    else:
        print('WARNING: guard hook not registered.', file=sys.stderr)
    print('--read-only, --review-of, permissions and delegate-parallel will refuse to run.\n'
          f'Register it with: "{target}/scripts/python.sh" "{script}" install', file=sys.stderr)
    return not wanted


def guard_status():
    try:
        found = any(isinstance(h, str) and h.endswith(hook.MARK)
                    for h in hook.entries(hook.settings(os.environ, Path.cwd()))[1])
    except (OSError, ValueError) as exc:
        return f'unknown ({exc})'
    return 'registered' if found else 'not registered (installing registers it)'


def save_limit(workers):
    """Persist the value given at installation; it applies to every install of this user."""
    path = registry.home() / 'parallel.json'
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    registry.atomic(path, {'max_parallel': workers})
    print(f'Parallel workers: {workers}, saved in {path}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument('--project', type=Path, help='install under this project’s .freehand/skills')
    choice.add_argument('--dest', type=Path, help='exact destination skill directory')
    parser.add_argument('--check', action='store_true', help='probe only, without installing')
    parser.add_argument('--with-yaml', action='store_true', help='install optional PyYAML into this skill only')
    parser.add_argument('--upgrade', action='store_true', help='replace an installed copy, keeping a backup')
    parser.add_argument('--no-hook', action='store_true', help='do not register the pre_bash guard in Freehand settings')
    args = parser.parse_args()
    requested = os.getenv(fanout.VARIABLE)
    workers = fanout.declared(requested) if requested else None  # reject before installing
    paths = detect()
    home = args.project / '.freehand' if args.project else Path(os.getenv('FREEHAND_HOME') or Path.home() / '.freehand')
    target = (args.dest or home / 'skills/delegate').absolute()
    if args.check:
        print_formats(paths, target)
        print('Guard hook: ' + guard_status())
        return
    if target.resolve() == ROOT:
        # An existing link to this source is already installed. No copy needed.
        configure(ROOT, paths, args.with_yaml)
    elif target.is_symlink() or target.exists() and not args.upgrade:
        sys.exit(f'delegate: refusing to overwrite {target}; use --upgrade (not for links), move it aside or choose --dest')
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            staged = Path(tmp) / 'delegate'
            staged.mkdir()
            for name in ('SKILL.md', 'README.md', 'install.py', 'install.sh'):
                shutil.copy2(ROOT / name, staged / name)
            for name in ('scripts', 'types', 'references'):
                shutil.copytree(ROOT / name, staged / name, ignore=shutil.ignore_patterns('.runtime', '__pycache__'))
            runtime = target / 'scripts/.runtime'
            configure(staged, paths, args.with_yaml or (runtime / 'packages').is_dir())
            for parser_copy in (runtime / 'parser', ROOT / 'scripts/.runtime/parser'):
                if parser_copy.is_dir():  # already downloaded; no package index needed
                    shutil.copytree(parser_copy, staged / 'scripts/.runtime/parser')
                    break
            moved = retire(target) if target.exists() else []
            try:
                staged.rename(target)
            except OSError:
                for saved, old in moved:
                    shutil.move(str(saved), str(old))
                raise
    install_parallel(target)
    if workers:
        save_limit(workers)
    print_formats(paths, target)
    # Registration is user-wide, so a project or custom copy never takes it over by itself.
    default = target == (registry.home().parent / 'skills/delegate')
    ready = guard(target, paths['python'], default and not args.no_hook)
    print(f'Configured {target}. Verify with freehand skills, then open a fresh conversation.')
    if not ready:
        sys.exit(1)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, sp.CalledProcessError) as exc:
        sys.exit('delegate: ' + str(exc))

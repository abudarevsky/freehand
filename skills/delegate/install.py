"""Install delegate and build-foundation using Freehand’s Python when available."""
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
        print('No Git: path policies and change detection unavailable.')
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


def retire(targets):
    """Move the installed skills out of the skills directory; nothing is deleted."""
    tasks = registry.home() / 'tasks'
    for entry in tasks.glob('delegate-*') if tasks.is_dir() else ():
        try:
            state = registry.current(registry.lookup(entry.name))['status']
        except (OSError, ValueError, KeyError):
            continue  # pruned or unreadable records are not running
        if state not in registry.TERMINAL:
            raise ValueError(f'{entry.name} is still running; wait for it or cancel it before upgrading')
    backup = registry.home() / 'backups' / f'{time.strftime("%Y%m%d-%H%M%S")}-{os.getpid()}'
    backup.mkdir(parents=True, mode=0o700)
    moved = []
    try:
        for old in targets:
            if old.exists():
                saved = backup / old.name
                shutil.move(str(old), str(saved))
                moved.append((saved, old))
    except OSError:
        for saved, old in reversed(moved):
            shutil.move(str(saved), str(old))
        raise
    print(f'Previous version moved to {backup}')
    return moved


def install(target, paths, args):
    # --dest is an exact single-skill destination; never write a sibling there.
    sources = {target: ROOT}
    if args.dest is None:
        sources[target.with_name('build-foundation')] = ROOT.with_name('build-foundation')
    copies = {}
    for dest, source in sources.items():
        if not (source / 'SKILL.md').is_file():
            sys.exit(f'delegate: missing {source / "SKILL.md"}; install from the full package or use --dest for delegate only')
        if dest.resolve() == source:  # already installed directly or by a link
            continue
        if dest.is_symlink() or (dest.exists() and not args.upgrade):
            sys.exit(f'delegate: refusing to overwrite {dest}; use --upgrade (not for links), move it aside or choose --dest')
        copies[dest] = source

    if target not in copies:
        configure(ROOT, paths, args.with_yaml)
    if not copies:
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        # Prepare the full set before moving any installed version aside.
        for dest, source in copies.items():
            staged = Path(tmp) / dest.name
            staged.mkdir()
            for name in ('SKILL.md', 'README.md'):
                shutil.copy2(source / name, staged / name)
            if dest != target:
                continue
            for name in ('install.py', 'install.sh'):
                shutil.copy2(ROOT / name, staged / name)
            shutil.copytree(ROOT / 'scripts', staged / 'scripts', ignore=shutil.ignore_patterns('.runtime', '__pycache__'))
            runtime = target / 'scripts/.runtime'
            configure(staged, paths, args.with_yaml or (runtime / 'packages').is_dir())
            for parser_copy in (runtime / 'parser', ROOT / 'scripts/.runtime/parser'):
                if parser_copy.is_dir():  # already downloaded; no package index needed
                    shutil.copytree(parser_copy, staged / 'scripts/.runtime/parser')
                    break
        existing = [dest for dest in copies if dest.exists()]
        if args.dest is None and target in existing:
            existing.append(target.with_name('delegate-parallel'))  # obsolete skill
        moved = retire(existing) if existing else []
        installed = []
        try:
            for dest in copies:
                (Path(tmp) / dest.name).rename(dest)
                installed.append(dest)
        except OSError:
            for dest in reversed(installed):
                dest.rename(Path(tmp) / dest.name)
            for saved, old in reversed(moved):
                shutil.move(str(saved), str(old))
            raise


def guard(target, python, wanted):
    """Register the pre_bash hook that read-only and policy-bound requests require."""
    script = target / 'scripts/hook.py'
    if wanted:
        done = sp.run([python, '-EsB', str(script), 'install'])
        if done.returncode == 0:
            return True
        print('WARNING: the skill is installed, but its guard is NOT.', file=sys.stderr)
    else:
        print('WARNING: guard hook not registered.', file=sys.stderr)
    print('--read-only and agent permissions will refuse to run.\n'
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
    print(f'Parallel read-only requests: {workers}, saved in {path}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument('--project', type=Path, help='install under this project’s .freehand/skills')
    choice.add_argument('--dest', type=Path, help='exact destination for delegate only')
    parser.add_argument('--check', action='store_true', help='probe only, without installing')
    parser.add_argument('--with-yaml', action='store_true', help='install optional PyYAML into this skill only')
    parser.add_argument('--upgrade', action='store_true', help='replace an installed copy, keeping a backup')
    parser.add_argument('--no-hook', action='store_true', help='do not register the pre_bash guard in Freehand settings')
    args = parser.parse_args()
    requested = os.getenv(registry.VARIABLE)
    workers = registry.declared(requested) if requested else None  # reject before installing
    paths = detect()
    home = args.project / '.freehand' if args.project else Path(os.getenv('FREEHAND_HOME') or Path.home() / '.freehand')
    target = (args.dest or home / 'skills/delegate').absolute()
    if args.check:
        print_formats(paths, target)
        print('Guard hook: ' + guard_status())
        return
    install(target, paths, args)
    if args.dest is None:
        print(f'Installed {target.with_name("build-foundation")}')
    if workers:
        save_limit(workers)
    print_formats(paths, target)
    # Registration is user-wide, so a project or custom copy never takes it over by itself.
    default = args.project is None and args.dest is None
    ready = guard(target, paths['python'], default and not args.no_hook)
    print(f'Configured {target}. Verify with freehand skills, then open a fresh conversation.')
    if not ready:
        sys.exit(1)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, sp.CalledProcessError) as exc:
        sys.exit('delegate: ' + str(exc))

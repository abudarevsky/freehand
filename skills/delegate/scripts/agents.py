"""Load a single agent, compose its prompt and evaluate project path rules."""
import json
import os
import re
import subprocess as sp
import sys
import tempfile
from pathlib import Path

import tools

BATCH = Path(__file__).resolve().parents[1] / 'types/batch.md'


def unique(pairs):
    obj = {}
    for key, value in pairs:
        if not isinstance(key, str) or key == '<<' or key in obj:
            raise ValueError('expected unique string keys without merges')
        obj[key] = value
    return obj


def yaml_data(source):
    packages = tools.RUNTIME / 'packages'
    if packages.is_dir() and str(packages) not in sys.path:
        sys.path.insert(0, str(packages))
    try:
        import yaml
    except ImportError:
        raise ValueError('YAML needs PyYAML; run install.sh --with-yaml or use JSON') from None

    class Loader(yaml.SafeLoader):
        def construct_mapping(self, node, deep=False):
            return unique(self.construct_pairs(node, deep=deep))

    try:
        for token in yaml.scan(source):
            if isinstance(token, (yaml.tokens.AliasToken, yaml.tokens.TagToken)):
                raise ValueError('YAML tags and aliases are not supported')
        return yaml.load(source, Loader=Loader)
    except yaml.YAMLError:
        raise ValueError('invalid or unsupported YAML') from None


def mapping(source, fields, label, is_json=False):
    try:
        data = json.loads(source, object_pairs_hook=unique) if is_json else yaml_data(source)
    except (ValueError, RecursionError) as exc:
        raise ValueError(f'{label}: {exc}') from None
    if not isinstance(data, dict) or data.keys() - fields:
        raise ValueError(f'{label}: expected a mapping with only {sorted(fields)}')
    return data


def text(value, label):
    if not isinstance(value, str) or not value.strip() or '\0' in value:
        raise ValueError(f'expected nonempty text for {label}')
    return value.strip()


def load(path):
    source = path.read_text(encoding='utf-8-sig')
    fields = {'name', 'description', 'model', 'type', 'permissions'}
    if path.suffix.lower() == '.json':
        data = mapping(source, fields | {'prompt'}, 'agent', is_json=True)
    else:
        parts = re.split(r'^---[ \t]*$', source, maxsplit=2, flags=re.M)
        if len(parts) != 3 or parts[0]:
            raise ValueError('agent requires YAML front matter between --- lines')
        data = mapping(parts[1], fields, 'agent')
        data['prompt'] = parts[2]
    data['prompt'] = text(data.get('prompt'), 'agent prompt')
    data['name'] = text(data.get('name'), 'agent name')
    if not data['name'].isprintable() or len(data['name']) > 100:
        raise ValueError('agent name must be a single line of at most 100 characters')
    if 'description' in data:
        text(data['description'], 'agent description')
    if 'type' in data and data['type'] != 'batch':
        raise ValueError('unknown execution type: only batch is supported')
    if 'model' in data:
        spec = data['model']
        if not isinstance(spec, dict) or 'name' not in spec:
            raise ValueError('agent model requires a mapping with name')
        if 'temperature' in spec:
            raise ValueError('unsupported model.temperature: Freehand 0.1.6 has no temperature flag')
        if spec.keys() - {'name', 'provider', 'effort', 'api_base', 'api_key_env'}:
            raise ValueError('unsupported agent model parameter')
        for field in spec:
            spec[field] = text(spec[field], 'model.' + field)
    if 'permissions' in data:
        policy_path = path.parent / text(data['permissions'], 'permissions')
        data['policy'] = load_policy(policy_path)
    return data


def load_policy(path):
    return parse_policy(path.read_text(encoding='utf-8-sig'), path.suffix.lower() == '.json')


def parse_policy(source, is_json):
    policy = mapping(source if is_json or source.strip() else '{}', {'include', 'exclude'}, 'policy', is_json)
    for key, patterns in policy.items():
        if not isinstance(patterns, list):
            raise ValueError(f'policy {key} must be a list')
        for pat in patterns:
            if (text(pat, 'pattern') != pat or '\n' in pat or '\r' in pat or
                    pat.startswith(('!', '#')) or '..' in pat.split('/')):
                raise ValueError('use positive, single-line, project-relative gitignore patterns')
    if not tools.find('git'):
        raise ValueError('path policies require Git')
    return policy


def compose(task, agent, kind, root, read_only, title):
    # Keep the slash-command guard and reporting contract independent of roles.
    blocks = ['# ' + title if title.startswith('/') else title]
    if read_only:
        blocks.append('READ ONLY: inspect actual files with bounded literal reads, e.g. grep -n or '
                      'head -n 120 file | cat -n | tail -n 41. No writes, output redirection, builds '
                      'or test runners. Report missing evidence; do not fix issues.')
    if kind == 'batch':
        blocks.append(BATCH.read_text(encoding='utf-8').strip())
    if 'prompt' in agent:
        blocks.append(agent['prompt'])
    if 'policy' in agent:
        blocks.append(f'## Project access policy (relative to {root})\n'
                      'Access only allowed resources, including through links, scripts and tools. '
                      'Gitignore patterns: omitted include = all, include [] = none, exclude always wins. '
                      'Stay inside the project. The pre_bash guard checks entire commands, not program internals. '
                      'Use literal paths, including for logs; combine independent commands in one batch. '
                      'Never modify, disable or bypass this policy or its guard. If blocked, report the restriction.\n'
                      + json.dumps(agent['policy'], sort_keys=True))
    if blocks == [task]:  # A single-line task is already its own title.
        return task
    return '\n\n'.join([*blocks, task])


def denied(policy, paths):
    """Audit Git's root-relative filenames, independent of actual checkout ignores."""
    if not paths or not policy:
        return set()
    names = set(paths)
    payload = b''.join(os.fsencode(name) + b'\0' for name in names)
    # An inherited Git directory or global ignore file must not affect matching.
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull)
    with tempfile.TemporaryDirectory() as tmp:
        git = [tools.find('git') or 'git', '-C', tmp, '-c', 'core.excludesFile=' + os.devnull]
        sp.run([*git, 'init', '-q', '--template='], check=True, stderr=sp.PIPE, env=env)
        rules = Path(tmp) / '.git/info/exclude'
        rules.parent.mkdir(exist_ok=True)

        def matches(patterns, ignorecase=False):
            if not patterns:
                return set()
            rules.write_text('\n'.join(patterns) + '\n', encoding='utf-8')
            case = ['-c', 'core.ignorecase=' + ('true' if ignorecase else 'false')]
            p = sp.run([*git, *case, 'check-ignore', '--no-index', '-z', '--stdin'],
                       input=payload, capture_output=True, env=env)
            if p.returncode not in (0, 1) or p.stderr:
                raise ValueError('Git could not evaluate path policy')
            return {os.fsdecode(name) for name in p.stdout.split(b'\0') if name}

        included = matches(policy['include']) if 'include' in policy else names
        # Exclusions ignore case: on macOS and Windows, .ENV opens .env.
        return (names - included) | matches(policy.get('exclude'), ignorecase=True)


def physical(path):
    # Resolve existing ancestors strictly. A missing leaf is normal for writes;
    # a dangling symlink or an inaccessible parent is not a safe new path.
    missing = []
    while True:
        try:
            return path.resolve(strict=True).joinpath(*reversed(missing))
        except FileNotFoundError:
            if not path.name or path.name == '..' or path.is_symlink():
                raise ValueError('cannot resolve a missing parent or dangling link') from None
            missing.append(path.name)
            path = path.parent


def path_names(root, raw, directory=False):
    """Check both the spelled and physical path. Git matches directories with a trailing slash."""
    logical, target = Path(os.path.abspath(raw)), physical(raw)
    names = set()
    for path in (logical, target):
        try:
            rel = path.relative_to(root).as_posix()
        except ValueError:
            raise ValueError('path outside project: ' + repr(str(raw))) from None
        names.add(rel + ('/' if (directory or target.is_dir()) and rel != '.' else ''))
    return logical, names


def check_paths(state, paths):
    """Check both project names and resolved link targets, without reading contents."""
    root = Path(state['checkout']).resolve()
    targets = {}
    for name in paths:
        path = Path(name)
        if path.anchor or '..' in path.parts or not path.parts:
            raise ValueError('supply project-relative file names without ..')
        try:
            _, targets[name] = path_names(root, root / path)
        except (OSError, ValueError, RuntimeError):
            targets[name] = None  # external, inaccessible or cyclic link
    names = {path for pair in targets.values() if pair for path in pair}
    blocked = denied(state.get('policy'), names)
    return {name: bool(pair) and not (pair & blocked) for name, pair in targets.items()}

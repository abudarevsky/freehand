"""Conservative static checks on a whole Bash invocation. Never execute its text."""
import os
import re
import sys
from pathlib import Path

import agents
import tools


# The guard, its parser and the launcher. A delegate must never rewrite them.
SKILL = Path(__file__).resolve().parents[1]
TREE_LIMIT = 20000


def recursive(name, args):
    """Whether this command reads, copies or removes what is inside a directory operand."""
    flags = set()
    for arg in args:
        if arg == '--':
            break
        if arg.startswith('-'):
            flags.update(arg[1:])
    if name == 'grep':
        return bool(flags & set('rR'))
    if name == 'cp':
        return bool(flags & set('aRr'))
    if name == 'rm':
        return bool(flags & set('Rr'))
    return name in ('rg', 'diff', 'mv')


def parser():
    packages = tools.RUNTIME / 'parser'
    if packages.is_dir() and str(packages) not in sys.path:
        sys.path.insert(0, str(packages))
    try:
        import bashlex
        return bashlex
    except ImportError:
        raise ValueError('missing bashlex; run scripts/python.sh scripts/hook.py install') from None


# Only switches known not to embed filenames. Unknown syntax/options fail closed.
FILE_FLAGS = {
    'cat': 'AbEnsTuv', 'wc': 'clLmw', 'tee': 'ai', 'touch': 'acm',
    'ls': '1aAdFhlRrtS', 'cp': 'afHinprRvLP', 'mv': 'finv', 'rm': 'dfirRv',
    'mkdir': 'pv', 'rmdir': 'pv', 'head': 'qv', 'tail': 'qv', 'sort': 'bdfhinruV',
    'diff': 'abBiqrsuw', 'grep': 'abcEFhiIlLnqrsRvwWx', 'rg': 'cilnqsvwF',
    'stat': 'L', 'du': 'ahks', 'file': 'biL', 'readlink': 'efn', 'realpath': 'e',
    'sha256sum': 'bt', 'md5sum': 'bt', 'cmp': 's', 'cut': 's',
}


def operands(name, args):
    """Return literal file operands, distinguishing search text and counts."""
    result = []
    options = True
    it = iter(args)
    for arg in it:
        if options and arg == '--':
            options = False
        elif options and arg.startswith('-') and arg != '-':
            if name in ('head', 'tail') and arg in ('-n', '-c'):
                if not next(it, '').lstrip('+-').isdigit():
                    raise ValueError('use a literal line or byte count')
            elif name in ('head', 'tail') and re.fullmatch(r'-(?:[nc])?\d+', arg):
                continue
            elif name == 'cut' and arg in ('-d', '-f', '-b', '-c'):
                next(it, None)
            elif not set(arg[1:]) <= set(FILE_FLAGS[name]):
                raise ValueError(f'unsupported {name} option; use simple switches and literal paths')
        else:
            result.append(arg)
    if name in ('grep', 'rg'):
        result = result[1:]  # pattern, not a path
    if not result and (name in ('ls', 'du', 'rg') or name == 'grep' and recursive(name, args)):
        result = ['.']
    return result


def native(name, args):
    """Recognize common literal build/test invocations, not arbitrary tool DSLs."""
    paths = []
    it = iter(args)
    for arg in it:
        if arg in ('-j', '--parallel', '-n'):
            if not re.fullmatch(r'\d+|auto', next(it, '')):
                raise ValueError('supply a literal parallelism count')
        elif re.fullmatch(r'-[jn]\d+|--parallel=\d+', arg):
            continue
        elif name == 'ctest' and arg in ('--output-on-failure', '--verbose', '-V', '-N'):
            continue
        elif name == 'ctest' and arg.startswith('--test-dir='):
            paths.append(arg.partition('=')[2])
        elif (name, arg) in (('ctest', '--test-dir'), ('cmake', '--build'), ('make', '-C')):
            paths.append(next(it, ''))
        elif name == 'pytest' and arg in ('-q', '-v', '-x'):
            continue
        elif name == 'pytest' and not arg.startswith('-'):
            paths.append(arg)
        else:
            raise ValueError(f'unsupported {name} argument; specify literal inputs and parallelism')
    if name != 'pytest' and len(paths) > 1:
        raise ValueError('use one build or test directory')
    return paths or ['.']


class Inspection:
    def __init__(self, source, root, read_only, restricted=False):
        self.restricted = restricted
        self.entries = 0
        self.read_only = read_only
        self.source = source
        self.root = root
        self.paths = set()

    def path(self, cwd, word, directory=False):
        if not word or '\x00' in word:
            raise ValueError('expected a literal path')
        logical, names = agents.path_names(self.root, cwd / word, directory)
        self.paths.update(names)
        return logical

    def writable(self, cwd, path, tree=False):
        """Refuse changes to this skill; tree also covers removing or moving a parent of it."""
        for target in (Path(os.path.abspath(cwd / path)), agents.physical(cwd / path)):
            for skill in (SKILL, SKILL.with_name(SKILL.name + '-parallel')):
                if target == skill or skill in target.parents or tree and target in skill.parents:
                    raise ValueError('access denied: the delegate skills and their guard are not writable')

    def tree(self, top):
        """Every file a recursive command could reach, checked like a named operand."""
        def fail(error):
            raise ValueError('cannot inspect directory; name files instead')

        for folder, dirs, files in os.walk(top, onerror=fail):
            links = [d for d in dirs if (Path(folder) / d).is_symlink()]
            if links:
                raise ValueError('directory contains a directory link; name files instead')
            for entry in files:
                self.entries += 1
                if self.entries > TREE_LIMIT:
                    raise ValueError('directory too large to verify; narrow the path')
                path = Path(folder) / entry
                self.path(path.parent, path.name)
                yield path.relative_to(top)

    def literal(self, word, status=False, pattern=False):
        raw = self.source[slice(*word.pos)]
        # A quoted search pattern is never expanded by Bash and never names a file.
        if pattern and re.fullmatch('\'[^\']*\'|"[^"$`\\\\!]*"', raw):
            return raw[1:-1]
        # Only non-path arguments of wait/printf/echo/exit may use simple
        # variables. This keeps PID/exit-code collection in one invocation.
        if status and re.fullmatch(r'"?\$(?:[!?]|[a-zA-Z_]\w*)"?', raw):
            return word.word
        if (word.parts or any(char in raw for char in '$`*?[{}') or raw.startswith('~')
                or '\\\n' in raw):
            raise ValueError('indeterminate expansion; use literal paths, not variables, substitutions or globs')
        return word.word

    def redirect(self, node, cwd):
        if node.type in ('>&', '<&') and (isinstance(node.output, int) or node.output == '-'):
            return  # descriptor duplication, e.g. 2>&1
        if self.read_only and node.type != '<':
            raise ValueError('read-only review: file output is prohibited')
        if node.type not in ('<', '>', '>>', '>|', '<>', '&>', '&>>', '>&') or getattr(node.output, 'kind', '') != 'word':
            raise ValueError('unsupported redirection; use literal input and output filenames')
        target = self.literal(node.output)
        self.path(cwd, target)
        if node.type != '<':
            self.writable(cwd, target)

    def simple(self, node, cwd):
        words = []
        for part in node.parts:
            if part.kind == 'redirect':
                self.redirect(part, cwd)
            elif part.kind == 'word':
                words.append(part)
            elif part.kind != 'assignment' or not re.fullmatch(r'[A-Za-z_]\w*=(?:\d+|\$[!?])',
                                                               self.source[slice(*part.pos)]):
                raise ValueError('only literal numeric and PID/status assignments are supported')
        if not words:
            return cwd
        name = '[' if self.source[slice(*words[0].pos)] == '[' else self.literal(words[0])
        search = None
        if name in ('grep', 'rg'):
            options = True
            for i, word in enumerate(words[1:]):
                raw = self.source[slice(*word.pos)]
                if options and raw == '--':
                    options = False
                elif not (options and word.word.startswith('-') and word.word != '-'):
                    search = i
                    break
        args = [self.literal(w, name in ('wait', 'printf', 'echo', 'exit'), pattern=i == search)
                for i, w in enumerate(words[1:])]
        if self.read_only and name in ('cp', 'mv', 'mkdir', 'rm', 'rmdir', 'tee', 'touch',
                                       'ctest', 'cmake', 'make', 'pytest'):
            raise ValueError('read-only review: writes and build/test runners are prohibited')
        if name == 'cd':
            if args[:1] == ['--']:
                args = args[1:]
            if len(args) != 1 or args[0].startswith('-'):
                raise ValueError('use cd with one literal directory')
            target = self.path(cwd, args[0], directory=True)
            if not target.is_dir():
                raise ValueError('cd destination must already exist')
            return target
        if name in (':', 'true', 'false', 'pwd', 'echo', 'printf', 'wait', 'exit', 'sleep', 'tr'):
            return cwd
        if name == 'set' and args in (['-e'], ['-o', 'pipefail'], ['-euo', 'pipefail']):
            return cwd
        if name in ('test', '['):
            if name == '[' and args[-1:] == [']']:
                args.pop()
            if args[:1] == ['!']:
                args = args[1:]
            if len(args) != 2 or args[0] not in ('-e', '-f', '-d', '-r', '-s', '-w', '-x', '-L'):
                raise ValueError('only simple file tests are supported')
            self.path(cwd, args[1])
            return cwd
        if name in FILE_FLAGS:
            files = operands(name, args)
        elif name in ('ctest', 'cmake', 'make', 'pytest'):
            files = native(name, args)
        else:
            raise ValueError('unverified command ' + repr(name) + '; use a supported utility with literal paths')
        paths = [self.path(cwd, f, directory=name == 'mkdir') for f in files]
        copying = name in ('cp', 'mv') and len(paths) > 1
        if name in ('mkdir', 'rm', 'rmdir', 'tee', 'touch', 'mv'):
            for path in paths:
                self.writable(cwd, path, tree=name in ('rm', 'mv'))
        if copying:
            self.writable(cwd, paths[-1])
            if paths[-1].is_dir():
                for source in paths[:-1]:
                    self.path(paths[-1], source.name)  # implicit destination basename
                    self.writable(paths[-1], source.name)
        # Without path rules only the protected skill matters, which was checked above.
        if (self.restricted or name in ('cp', 'mv')) and recursive(name, args):
            for i, top in enumerate(paths):
                if not top.is_dir() or copying and i == len(paths) - 1:
                    continue
                for relative in self.tree(top):
                    if copying:  # the names that will appear at the destination
                        for base in (paths[-1], paths[-1] / top.name):
                            self.writable(base, relative)
                            self.path(base.parent, str(Path(base.name) / relative))
        return cwd

    def walk(self, node, dirs):
        """Return possible directories on success and failure, without running Bash."""
        if len(dirs) > 32:
            raise ValueError('too many possible working directories; scope cd in subshells')
        if node.kind == 'command':
            return {self.simple(node, cwd) for cwd in dirs}, dirs  # failed cd keeps cwd
        if node.kind == 'pipeline':
            for part in node.parts:
                if part.kind != 'pipe':
                    self.walk(part, dirs)  # each pipeline stage has its own scope
            return dirs, dirs
        if node.kind == 'compound' and node.list[0].kind == 'reservedword' and node.list[0].word in ('(', '{'):
            for redirect in node.redirects:
                for cwd in dirs:
                    self.redirect(redirect, cwd)
            inner = self.walk(node.list[1], dirs)
            return (dirs, dirs) if node.list[0].word == '(' else inner
        if node.kind == 'list':
            # '&' backgrounds the entire AND/OR chain, not just its last command.
            start, ok, fail, op = dirs, dirs, dirs, ';'
            for part in node.parts:
                if part.kind == 'operator':
                    op = part.op
                    if op == '&':
                        ok = fail = start
                elif op == '&&':
                    ok, failed = self.walk(part, ok)
                    fail = fail | failed
                elif op == '||':
                    passed, fail = self.walk(part, fail)
                    ok = ok | passed
                elif op in (';', '&', '\n'):
                    start = ok | fail
                    ok, fail = self.walk(part, start)
                else:
                    raise ValueError('unsupported command operator')
            return ok, fail
        raise ValueError('unsupported Bash construct; use simple literal commands or subshells')


def validate(source, cwd, root, policy, read_only=False):
    if not source.strip() or '\x00' in source or not cwd.is_absolute() or not cwd.is_dir():
        raise ValueError('missing command or working directory')
    root = root.resolve(strict=True)
    cwd = cwd.resolve(strict=True)
    if not cwd.is_relative_to(root):
        raise ValueError('working directory outside project')
    bashlex = parser()
    try:
        nodes = bashlex.parse(source)
    except Exception:
        raise ValueError('cannot parse Bash safely; use simple commands with literal paths') from None
    if not nodes:
        raise ValueError('no Bash command to validate')
    restricted = bool(policy) and bool('include' in policy or policy.get('exclude'))
    check = Inspection(source, root, read_only, restricted)
    dirs = {cwd}
    for node in nodes:
        ok, fail = check.walk(node, dirs)
        dirs = ok | fail
    denied = agents.denied(policy, check.paths)
    if denied:
        raise ValueError('access denied: ' + repr(sorted(denied)[0]) + '; choose a permitted project path')

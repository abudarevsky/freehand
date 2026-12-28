"""Executable paths are data, never sourced shell code."""
import os
import shutil
import sys
from pathlib import Path

RUNTIME = Path(__file__).resolve().parent / '.runtime'


def find(name, *, configured=True):
    if name == 'freehand' and os.getenv('FREEHAND_BIN'):
        return shutil.which(os.environ['FREEHAND_BIN'])
    pin = RUNTIME / name
    if configured and pin.is_file():
        path = pin.read_text(encoding='utf-8').strip()
        if path and shutil.which(path):
            return path
    found = shutil.which(name)
    if found or name != 'freehand':
        return found
    # Optional fallbacks for installs that don't expose the CLI on PATH.
    candidates = [Path.home() / '.local/bin/freehand']
    if sys.platform == 'darwin':
        candidates.append(Path('/Applications/Freehand.app/Contents/Resources/freehand/freehand'))
    return next((str(p) for p in candidates if p.is_file() and os.access(p, os.X_OK)), None)


def install_parser():
    """Only called by the explicit hook installer, never on a tool call."""
    import subprocess as sp
    import tempfile
    RUNTIME.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=RUNTIME) as tmp:
        stage = Path(tmp) / 'parser'
        cmd = (['uv', 'pip', 'install', '--python', sys.executable] if shutil.which('uv')
               else [sys.executable, '-Im', 'pip', 'install'])
        sp.run([*cmd, '--target', stage, '--only-binary=:all:', 'bashlex==0.18'], check=True)
        stage.rename(RUNTIME / 'parser')

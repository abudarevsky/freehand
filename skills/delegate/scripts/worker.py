"""Detached entry point. Receive launch arguments privately, acknowledge only after reservation."""
import json
import os
import subprocess as sp
import sys
from pathlib import Path

import session


def launch(argv):
    """Start a session that outlives this call and return its ID."""
    flags = (dict(creationflags=sp.DETACHED_PROCESS | sp.CREATE_NEW_PROCESS_GROUP) if os.name == 'nt'
             else dict(start_new_session=True))
    child = sp.Popen([sys.executable, '-EsBu', Path(__file__).resolve()], stdin=sp.PIPE,
                     stdout=sp.PIPE, stderr=sp.DEVNULL, **flags)
    with child.stdin:
        child.stdin.write(json.dumps(argv).encode())
    with child.stdout:
        line = child.stdout.readline()
    if not line:
        raise ValueError('worker did not acknowledge launch; check list before trying again')
    message = json.loads(line)
    if 'error' in message:
        child.wait()
        raise (session.Busy if message.get('busy') else ValueError)(message['error'])
    return message['task_id']


if __name__ == '__main__':
    import delegate

    def ready(out):
        print(json.dumps(dict(task_id=out.name)), flush=True)
        # Never retain the caller's pipe while executing Freehand.
        sys.stdout.close()

    try:
        delegate.child(delegate.parse(json.load(sys.stdin)), ready)
    except Exception as exc:
        if not sys.stdout.closed:
            print(json.dumps(dict(error=str(exc)[:400], busy=isinstance(exc, session.Busy))))
        sys.exit(1)

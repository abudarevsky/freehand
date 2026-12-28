"""Detached entry point. Receive launch arguments privately, acknowledge only after reservation."""
import json
import os
import subprocess as sp
import sys
import threading
from pathlib import Path

import registry
import session


def launch(argv, start_only, wait_seconds):
    flags = (dict(creationflags=sp.DETACHED_PROCESS | sp.CREATE_NEW_PROCESS_GROUP) if os.name == 'nt'
             else dict(start_new_session=True))
    child = sp.Popen([sys.executable, '-EsBu', Path(__file__).resolve()], stdin=sp.PIPE,
                     stdout=sp.PIPE, stderr=sp.DEVNULL, **flags)
    with child.stdin:
        child.stdin.write(json.dumps(argv).encode())
    with child.stdout:
        line = child.stdout.readline()
    if not line:
        raise ValueError('worker did not acknowledge launch; check list before retrying')
    message = json.loads(line)
    if 'error' in message:
        child.wait()
        raise (session.Busy if message.get('busy') else ValueError)(message['error'])
    out = Path(message.pop('directory'))
    if start_only:
        return message
    # One bounded OS wait, no output, status calls or parent turns on progress.
    # Popen.wait(timeout=...) busy-polls on POSIX; let a blocking waitpid
    # wake this single caller, with a timed join for its decision deadline.
    waiter = threading.Thread(target=child.wait, daemon=True)
    waiter.start()
    waiter.join(wait_seconds)
    return registry.wait(out, 0)


if __name__ == '__main__':
    import delegate

    def ready(out, state):
        print(json.dumps(dict(registry.brief(state), directory=str(out))), flush=True)
        # Never retain the caller's pipe while executing Freehand.
        sys.stdout.close()

    try:
        args = delegate.parse(json.load(sys.stdin))
        delegate.main(args, ready)
    except Exception as exc:
        if not sys.stdout.closed:
            print(json.dumps(dict(error=str(exc)[:400], busy=isinstance(exc, session.Busy))))
        sys.exit(1)

"""Start a program, require it to stay up, then stop it. Used by the workflows.

    python launch_check.py [--seconds N] [--error-log PATH]... -- COMMAND [ARG]...

The check fails when the program exits on its own before the time is up, or when
one of the given error logs was written while it ran. Airport Canvas reports an
exception raised in a callback by writing gui_error.log and carrying on, so a
window that is still open is not enough to call the start clean.
"""
import argparse
import os
from pathlib import Path
import signal
import subprocess
import sys
import time


def stop(process):
    """End the program together with the recovery watchdog it started."""
    if os.name == 'nt':
        subprocess.run(['taskkill', '/F', '/T', '/PID', str(process.pid)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--seconds', type=float, default=40)
    parser.add_argument('--error-log', action='append', default=[], type=Path)
    parser.add_argument('command', nargs='+')
    args = parser.parse_args()
    command = list(args.command)
    if Path(command[0]).is_file():
        # A relative path with forward slashes is not a safe way to name a program on Windows.
        command[0] = str(Path(command[0]).resolve())
    started = time.time()
    options = {} if os.name == 'nt' else {'start_new_session': True}
    process = subprocess.Popen(command, **options)
    try:
        code = process.wait(timeout=args.seconds)
    except subprocess.TimeoutExpired:
        code = None
    finally:
        stop(process)
    problems = []
    if code is not None:
        problems.append(f'The program exited by itself after {time.time() - started:.0f} s with code {code}.')
    for log in args.error_log:
        # One second of slack: some file systems round modification times down.
        if log.is_file() and log.stat().st_mtime >= started - 1:
            problems.append(f'{log} was written during the run:\n{log.read_text(encoding="utf-8", errors="replace")}')
    if problems:
        print('\n'.join(problems), flush=True)
        return 1
    print(f'Still running after {args.seconds:.0f} s and no error log was written.', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())

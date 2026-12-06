"""Temporary Windows idle-sleep inhibition; never changes the power plan.

Run with --until UTC_ISO. Create build/autonomy/stop-keep-awake to stop early.
The deadline is absolute so restarts cannot extend the authorised window.
"""
import argparse
import ctypes
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--until', required=True)
    args = parser.parse_args()
    deadline = datetime.fromisoformat(args.until.replace('Z', '+00:00'))
    if deadline.tzinfo is None:
        raise ValueError('Deadline must include timezone')
    if os.name != 'nt':
        raise RuntimeError('This helper is Windows-only')
    import msvcrt
    directory = ROOT/'build/autonomy'
    directory.mkdir(parents=True, exist_ok=True)
    with (directory/'keep-awake.lock').open('a+b') as lock:
        lock.seek(0)
        if not lock.read(1):
            lock.write(b'0'); lock.flush()
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise SystemExit('Another keep-awake helper already holds the lock')
        api = ctypes.WinDLL('kernel32', use_last_error=True).SetThreadExecutionState
        api.argtypes = [ctypes.c_uint32]
        api.restype = ctypes.c_uint32
        state = {'pid': os.getpid(), 'startedUtc': datetime.now(timezone.utc).isoformat(),
                 'expiresUtc': deadline.isoformat(), 'displayRequired': False}
        def publish(status):
            state.update(status=status, lastPulseUtc=datetime.now(timezone.utc).isoformat())
            temp = directory/'keep-awake.tmp'
            temp.write_text(json.dumps(state, indent=2)+'\n', encoding='utf-8')
            temp.replace(directory/'keep-awake.json')
        try:
            while datetime.now(timezone.utc) < deadline:
                if (directory/'stop-keep-awake').exists():
                    publish('stopped by request')
                    return
                if not api(0x80000001):
                    raise ctypes.WinError(ctypes.get_last_error())
                publish('active')
                time.sleep(min(30, max(0, (deadline-datetime.now(timezone.utc)).total_seconds())))
            publish('expired')
        except Exception as exc:
            state['error'] = str(exc)
            publish('failed')
            raise
        finally:
            api(0x80000000)


if __name__ == '__main__':
    main()

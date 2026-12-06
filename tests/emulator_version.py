"""Reject unverified engines before reporting Cortex-M4/M7 execution results."""
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
REVISION='2bf1098e0defd95dd28553e78f853412e0507958'


def engine_info():
    from unicorn.unicorn_py3.unicorn import uclib
    dll=Path(uclib._name).resolve()
    stamp=ROOT/'tmp/testdeps/unicorn/arm-pascal-engine.json'
    if not stamp.exists():
        raise RuntimeError('Run python tools/build_test_emulator.py: released Unicorn 2.1.4 corrupts Thumb IT blocks with memory hooks')
    info=json.loads(stamp.read_text())
    if info['upstreamRevision']!=REVISION or hashlib.sha256(dll.read_bytes()).hexdigest()!=info['dllSha256']:
        raise RuntimeError('Loaded Unicorn engine differs from the verified pinned build')
    return info

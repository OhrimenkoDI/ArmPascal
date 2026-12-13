"""Recompute the H743 SD comparison from raw DWT samples. No hardware required."""
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import statistics
import struct

REPORT = Path(__file__).resolve().parents[1]/'reports/weact-sd-compare-20261213.json'


def summarize(records):
    groups = defaultdict(list)
    assert len(records) == 3
    for run in records:
        flat = [value for row in run['trials'] for key in ('write', 'read') for value in row[key]]
        assert hashlib.sha256(struct.pack('<4096I', *flat)).hexdigest() == run['cyclesSha256']
        assert len(run['trials']) == 16
        for trial, row in enumerate(run['trials']):
            mode = 'sequential' if trial % 8 < 4 else 'random'
            legacy = (trial % 4 in (1, 2)) != (trial >= 8)
            driver = 'RoketPas' if legacy else 'WeAct'
            for action in ('write', 'read'):
                values = row[action]
                assert len(values) == 128 and min(values) > 0
                groups[f'{mode}_{action}_{driver}'].extend(values)
    result = {}
    for key, values in groups.items():
        n = len(values)
        assert n == 1536
        result[key] = dict(
            samples=n, KiBps=round(0.5 * n * 64000000 / sum(values), 2),
            medianUs=round(statistics.median(values) / 64, 2),
            p99Us=round(sorted(values)[(n * 99 + 99) // 100 - 1] / 64, 2),
            maxUs=round(max(values) / 64, 2),
            over5ms=sum(v > 320000 for v in values),
            over10ms=sum(v > 640000 for v in values))
    return result


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Assertions required')
    data = json.loads(REPORT.read_bytes())
    assert data['coreHz'] == 64000000 and data['blockBytes'] == 512
    actual = summarize(data['runs'])
    assert actual == data['summary']
    for name, result in sorted(actual.items()):
        print(name, result['samples'], result['KiBps'], 'KiB/s')

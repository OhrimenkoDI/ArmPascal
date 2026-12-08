"""Verify bounded I2C1 controller writes and failure handling on F401 Thumb."""

from datetime import datetime, timezone
from itertools import groupby
import json
from pathlib import Path

import apc
from compat.targets import TARGETS
from emulator_version import engine_info
import run_dma_config as config
import run_i2c1_f401 as init
from run_systick_legacy import sha


ROOT = apc.ROOT
WORK = ROOT/'build/i2c1-f401/write'
NAME = 'I2C1WriteProbe'
I2C_CLOCK = config.alias(0x40023840, 21)
CR1, CR2, DR, SR1, SR2 = [init.I2C+offset for offset in (0, 4, 16, 20, 24)]
PAYLOAD = (0x2C, 0x05, 0x08, 0, 0, 0x02, 0x08)
LIMIT = 32768


def read(address, value):
    return ('read', address, 4, value)


def write(address, value):
    return ('write', address, 4, value)


def cases():
    gate = [read(I2C_CLOCK, 1)]
    ready = [*gate, read(CR1, 1), read(CR2, 16)]
    start = [*ready, read(SR2, 0), write(CR1, 0x101)]
    address = [*start, read(SR1, 0), read(SR1, 1), write(DR, 0xA6)]
    addressed = [*address, read(SR1, 0), read(SR1, 2), read(SR2, 7)]
    finish = [read(SR2, 7), read(CR1, 1), write(CR1, 0x201)]
    stopped = [*finish, read(CR1, 0x201), read(CR1, 1)]
    bytes_sent = [event for value in PAYLOAD for event in (read(SR1, 0), read(SR1, 0x80), write(DR, value))]
    transfer = [*addressed, *bytes_sent, read(SR1, 0x80), read(SR1, 0x84)]
    return [
        ('seven-bytes', [*transfer, *stopped], 0),
        ('clock-disabled', [read(I2C_CLOCK, 0)], 1),
        ('peripheral-disabled', [*gate, read(CR1, 0)], 1),
        ('dma-enabled', [*gate, read(CR1, 1), read(CR2, 0x810)], 1),
        ('bus-busy', [*ready, read(SR2, 2)], 2),
        ('stop-still-pending', [*gate, read(CR1, 0x201)], 2),
        ('address-nack', [*address, read(SR1, 0x400), write(SR1, 0xDB00), *stopped], 3),
        ('last-data-nack', [*addressed, *bytes_sent, read(SR1, 0x484), write(SR1, 0xDB00), *stopped], 3),
        ('arbitration-lost', [*address, read(SR1, 0x200), write(SR1, 0xDD00)], 4),
        ('bus-error-before-start', [*start, read(SR1, 0x100), write(SR1, 0xDE00), read(SR2, 0)], 5),
        ('spurious-berr', [*addressed, read(SR1, 0x100), write(SR1, 0xDE00), *bytes_sent,
                          read(SR1, 0x84), *stopped], 0),
        ('start-timeout', [*start, *([read(SR1, 0)]*LIMIT), read(SR2, 0)], 6),
        ('data-timeout', [*addressed, *([read(SR1, 0)]*LIMIT), *stopped], 6),
        ('stop-timeout', [*transfer, *finish, *([read(CR1, 0x201)]*LIMIT)], 6),
    ]


def main():
    source = config.write(WORK/'inputs'/f'{NAME}.mpas', f'''program {NAME};
var Buffer: array[0..6] of Byte;
    Results: array[0..3] of DWord;
begin
  Buffer[0]:=$2C; Buffer[1]:=$05; Buffer[2]:=$08; Buffer[3]:=0;
  Buffer[4]:=0; Buffer[5]:=$02; Buffer[6]:=$08;
  Results[0]:=Ord(APCI2C1Write(0, @Buffer[0], 7));
  Results[1]:=Ord(APCI2C1Write($53, @Buffer[0], 0));
  Results[2]:=Ord(APCI2C1Write($53, @Buffer[0], 7));
  Results[3]:=$600D0099; while true do;
end.
''')
    tracked = [Path(__file__), ROOT/'tests/run_dma_config.py', ROOT/'compat/libraries.py',
               ROOT/'libraries/stm32/MikroI2C1F401.pas']
    report = {'status': 'running', 'createdUtc': datetime.now(timezone.utc).isoformat(),
              'hardwareAccessed': False, 'emulator': engine_info(), 'images': [],
              'compilerSha256': sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
              'probeSha256': sha(source), 'payload': PAYLOAD,
              'sourceHashes': {path.relative_to(ROOT).as_posix(): sha(path) for path in tracked}}
    try:
        for target in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
            for profile in ('debug', 'release'):
                out = WORK/target/profile
                built = apc.build(source, [], out, profile, target=target, libraries=[init.LIBRARY])
                checks = []
                for case, events, status in cases():
                    values, execution = config.observe(out, TARGETS[target], events, image_name=NAME, result_count=3)
                    assert values == [1, 1, status], (case, values)
                    checks.append({'case': case, 'result': status, 'execution': execution,
                                   'mmioRuns': [(*event, sum(1 for _ in group)) for event, group in groupby(events)]})
                report['images'].append({'target': target, 'profile': profile, 'binSha256': built['sha256'],
                                         'disasmSha256': sha(out/f'{NAME}.disasm.txt'), 'checks': checks})
        report['status'] = 'passed'
    except Exception as exc:
        report.update(status='failed', failure=repr(exc))
        raise
    finally:
        (ROOT/'reports/i2c1-f401-write-validation.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print(len(report['images']), 'I2C1 writer images passed,', sum(len(x['checks']) for x in report['images']), 'scenarios')


if __name__ == '__main__':
    main()

"""Build the frozen ServoEEPROM storage unit and read modeled Flash records."""

import json
import re
import shutil
import struct

import apc
from compat.corpus import verify_snapshot
from compat.targets import TARGETS
from run_dma_config import write
from run_record_layout import observe


ROOT = apc.ROOT
WORK = ROOT / 'build/servo-flash-addresses'
SERVO = ROOT / 'legacy-snapshots/autonomy-20261206/ServoEEPROM'
NAME = 'ServoStorageProbe'
MARKER = 0x600D0072
FIX = 'servo-flash-addresses'
SECTOR_BYTES = 128 * 1024
MAGIC = 0x46343031
MASK = 0xFFFFFFFF


def record(sequence, value, *, corrupt=False, committed=True):
    checksum = ((sequence ^ 0xA5C31F27) + (value ^ 0x5A3CE0D8)) & MASK
    checksum = (((checksum << 7) | (checksum >> 25)) & MASK) ^ 0x9E3779B9
    return struct.pack('<IIII', sequence, value, checksum ^ int(corrupt),
                       MAGIC if committed else MASK)


CASES = (
    ('erased', {}, [0, 0, 1, 0xCAFEBABE]),
    ('valid-torn-corrupt', {
        0: record(2, 0x01020304), 1: record(5, 0x01234567), 2: record(4, 0xFFFFFFFF),
        3: record(99, 0xFFFFFFFF, corrupt=True),
        4: record(100, 0xFFFFFFFF, committed=False),
        8191: record(7, 0x89ABCDEF),
    }, [1, 4, 0, 0x89ABCDEF]),
    ('unsigned-sequence', {
        0: record(0x80000000, 0xAABBCCDD),
        1: record(0x7FFFFFFF, 0x11223344),
        2: record(7, 0x22334455),
    }, [1, 3, 0, 0xAABBCCDD]),
    ('sequence-wrap', {
        0: record(0xFFFFFFFF, 0xAABBCCDD),
        1: record(1, 0x11223344),
    }, [1, 2, 0, 0xAABBCCDD]),
)


def probe_source(work):
    return write(work / 'inputs' / (NAME + '.mpas'), f"""
program {NAME};
uses uFlash;
var
  Results: array[0..4] of dword;
  StoredValue: TFlashData;
  WriteRequested: dword;
begin
  StoredValue[0] := $BE;
  StoredValue[1] := $BA;
  StoredValue[2] := $FE;
  StoredValue[3] := $CA;
  if WriteRequested <> 0 then begin
    if FlashWrite(StoredValue) then Results[0] := 2;
  end else if FlashRead(StoredValue) then Results[0] := 1;
  Results[1] := FlashValidCopies;
  Results[2] := FlashLastError;
  memcpy(@Results[3], @StoredValue[0], 4);
  Results[4] := ${MARKER:X};
  while true do;
end.
""")


def main():
    verify_snapshot(SERVO)
    source = probe_source(WORK)
    images = []
    units = [SERVO / 'uFlash.mpas', SERVO / 'uMCUConfig.mpas']
    for name in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
        target = TARGETS[name]
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            build = apc.build(source, units, out, profile, target=name, fixes=(FIX,))
            asm = (out / (NAME + '.disasm.txt')).read_text(encoding='ascii')
            writer = re.search(r'<UFLASH_\$\$_FLASHPROGRAMDWORD[^>]+>:\n(.*?)(?:\n\n|\Z)',
                               asm, re.I | re.S)[1]
            assert re.search(r'\bstr(?:\.\w+)?\s', writer)
            image = (out / (NAME + '.bin')).read_bytes()
            sector_offset = target.flash_bytes - SECTOR_BYTES
            assert len(image) < sector_offset
            results = {}
            for case, slots, expected in CASES:
                sector = bytearray(b'\xff' * SECTOR_BYTES)
                for index, data in slots.items():
                    sector[index * 16:index * 16 + 16] = data
                fixture = out / case
                fixture.mkdir(exist_ok=True)
                (fixture / (NAME + '.bin')).write_bytes(image.ljust(sector_offset, b'\xff') + sector)
                shutil.copyfile(out / (NAME + '.symbols.txt'), fixture / (NAME + '.symbols.txt'))
                values, trace = observe(fixture, NAME, len(expected), MARKER, target,
                                        instruction_limit=6000000)
                assert values == expected, (name, profile, case, values)
                results[case] = dict(values=values, instructions=trace['executedInstructions'])
            images.append(dict(target=name, profile=profile, imageSha256=build['sha256'],
                               cases=results))
    verify_snapshot(SERVO)
    report = dict(status='passed', images=images, sourceFix=FIX, hardwareAccessed=False)
    (ROOT / 'reports/servo-flash-read.json').write_text(
        json.dumps(report, indent=2) + '\n', encoding='utf-8', newline='\n'
    )
    print(f'{len(images)} ARM images, {len(images) * len(CASES)} modeled storage scenarios passed.')


if __name__ == '__main__':
    main()

"""Trace bounded F401 USB transmit preparation, FIFO writes and endpoint status."""

import json
import struct

import apc
from compat.targets import TARGETS
from run_dma_config import MARKER, observe, write


ROOT = apc.ROOT
WORK = ROOT / 'build/usb-f401-tx'
NAME = 'USBFSInProbe'
UNIT = ROOT / 'libraries/usb/ArmUSBF401Core.mpas'
IN0, IN1 = 0x50000900, 0x50000920
OUT0, OUT1 = 0x50000B00, 0x50000B20
FIFO0, FIFO1 = 0x50001000, 0x50002000
ENABLE = 0x80000000
CLEAR_NAK = 0x04000000


def transaction(endpoint, count, control, available):
    if endpoint > 1 or count > 64:
        return [], 0
    base = (IN0, IN1)[endpoint]
    fifo = (FIFO0, FIFO1)[endpoint]
    reads = [('read', base, 4, control)]
    if control & ENABLE:
        return reads, 0
    words = (count + 3) // 4
    if words:
        reads.append(('read', base + 0x18, 4, available))
        if available < words:
            return reads, 0
    if not endpoint:
        control &= ~0x200000
    reads += [('write', base + 0x10, 4, 0x80000 | count),
              ('read', base, 4, control),
              ('write', base, 4, control | ENABLE | CLEAR_NAK)]
    payload = bytes((i * 13 + 19) & 255 for i in range(count)) + b'\0' * (-count % 4)
    reads.extend(('write', fifo, 4, value) for value, in struct.iter_unpack('<I', payload))
    return reads, 1


CASES = (
    (0, 0, 0, 32),
    (0, 8, 0, 32),
    (1, 16, ENABLE, 32),
    (1, 64, 0, 15),
    (0, 65, 0, 32),
    (2, 1, 0, 32),
) + tuple((1, count, 0x00488040, 32) for count in range(65))


def main():
    events, expected, statements = [], [], []
    for index, (endpoint, count, control, available) in enumerate(CASES):
        reads, value = transaction(endpoint, count, control, available)
        events.extend(reads)
        expected.append(value)
        statements.append(f'  Results[{index}] := ord(USBF401WriteIN({endpoint}, {count}, Payload)) and 1;')
    events.extend((
        ('read', IN0 + 8, 4, 9), ('write', IN0 + 8, 4, 1),
        ('read', IN1 + 8, 4, 0),
        ('read', OUT0 + 8, 4, 0x19), ('write', OUT0 + 8, 4, 9),
        ('read', OUT1 + 8, 4, 0x18),
    ))
    expected.extend((1, 0, 9, 0))
    statements.extend((
        f'  Results[{len(CASES)}] := ord(USBF401TakeIN(0)) and 1;',
        f'  Results[{len(CASES) + 1}] := ord(USBF401TakeIN(1)) and 1;',
        f'  Results[{len(CASES) + 2}] := USBF401TakeOUT(0);',
        f'  Results[{len(CASES) + 3}] := USBF401TakeOUT(1);',
    ))
    source = write(WORK / 'inputs' / (NAME + '.mpas'), f"""
program {NAME};
uses ArmUSBF401Core;
var
  Results: array[0..{len(expected)}] of dword;
  Payload: TUSBF401Payload;
  I: byte;
begin
  for I := 0 to 63 do Payload[I] := byte((I * 13 + 19) and 255);
{chr(10).join(statements)}
  Results[{len(expected)}] := ${MARKER:X};
  while true do;
end.
""")
    images = []
    for name in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            build = apc.build(source, [UNIT], out, profile, target=name, libraries=('delay-f401',))
            observed, _ = observe(out, TARGETS[name], events, image_name=NAME, result_count=len(expected))
            assert observed == expected, (name, profile, observed)
            images.append(dict(target=name, profile=profile, imageSha256=build['sha256']))
    (ROOT / 'reports/usb-f401-tx.json').write_text(
        json.dumps(dict(status='passed', images=images, transactionsPerImage=len(expected),
                        mmioEventsPerImage=len(events), hardwareAccessed=False), indent=2) + '\n',
        encoding='utf-8', newline='\n'
    )
    print(f'{len(images)} ARM images passed {len(expected)} transactions and {len(events)} MMIO events each.')


if __name__ == '__main__':
    main()

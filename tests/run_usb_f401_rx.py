"""Trace F401 OTG FS RX status and FIFO reads and compare every payload byte."""

import json
import re
import struct

import apc
from compat.frontend import CompatibilityError, translate
from compat.targets import TARGETS
from run_dma_config import MARKER, observe, write


ROOT = apc.ROOT
WORK = ROOT / 'build/usb-f401-rx'
NAME = 'USBFSRxProbe'
GINTSTS = 0x50000014
GRXSTSP = 0x50000020
FIFO = 0x50001000


def transaction(kind, endpoint, count, pid, outcome, *, gintsts=0x10, drain=False):
    reads = [('read', GINTSTS, 4, gintsts)]
    expected = [outcome, 0x5A, 0x7D, 0x55AA] + [0xA5] * 64
    if gintsts != 0x10:
        return reads, expected
    raw = (kind << 17) | (pid << 15) | (count << 4) | endpoint | (0xB << 21)
    reads.append(('read', GRXSTSP, 4, raw))
    payload = bytes((i * 13 + 19 + endpoint * 17 + count) & 255 for i in range(count))
    if drain:
        padded = payload + b'\xf1' * (-len(payload) % 4)
        reads.extend(('read', FIFO, 4, value) for value, in struct.iter_unpack('<I', padded))
    if 1 <= outcome <= 6:
        expected[1:4] = [endpoint, pid, count]
        if outcome in (2, 6):
            expected[4:4 + count] = payload
    return reads, expected


CASES = (
    (0, 0, 0, 0, 0, dict(gintsts=0)),
    (0, 0, 0, 0, 8, dict(gintsts=0x11)),
    (1, 0, 0, 0, 1, {}),
    (3, 3, 0, 2, 3, {}),
    (4, 0, 0, 0, 4, {}),
    (4, 1, 0, 0, 7, {}),
    (6, 0, 8, 0, 6, dict(drain=True)),
    (6, 0, 7, 0, 7, dict(drain=True)),
    (6, 1, 8, 0, 7, dict(drain=True)),
    (2, 1, 3, 1, 7, dict(drain=True)),
    (2, 15, 2, 0, 7, dict(drain=True)),
    (2, 1, 65, 2, 7, dict(drain=True)),
    (2, 1, 1023, 0, 7, dict(drain=True)),
    (2, 1, 1024, 0, 8, {}),
    (3, 0, 1, 0, 8, {}),
    (7, 0, 0, 0, 8, {}),
) + tuple((2, count % 4, count, (count % 2) * 2, 2, dict(drain=True))
          for count in range(65))


def invalid_mappings():
    cases = [('dword', 0x50000014, 'STM32F767ZI'), ('byte', 0x50000014, 'STM32F401CC'),
             ('word', 0x50001000, 'STM32F401RC'), ('dword', 0x50000016, 'STM32F401RE'),
             ('dword', 0x50040000, 'STM32F401CC')]
    for kind, address, target in cases:
        source = (f'program Probe; var RegisterValue: {kind}; absolute ${address:08X}; '
                  'volatile; sfr; begin end.')
        try:
            translate(source, target=target)
        except CompatibilityError as error:
            assert error.code == 'MP005', (target, kind, address, error)
        else:
            raise AssertionError((target, kind, address))
    return len(cases)


def main():
    reads, values = [], []
    for kind, endpoint, count, pid, outcome, options in CASES:
        events, expected = transaction(kind, endpoint, count, pid, outcome, **options)
        reads.extend(events)
        values.extend(expected)
    source = write(WORK / 'inputs' / (NAME + '.mpas'), f"""
program {NAME};
uses ArmUSBF401Rx;
var
  Results: array[0..{len(values)}] of dword;
  Packet: TUSBF401RxPacket;
  I, J, Offset: word;
begin
  Offset := 0;
  for I := 1 to {len(CASES)} do begin
    Packet.Endpoint := $5A;
    Packet.DataPID := $7D;
    Packet.Count := $55AA;
    for J := 0 to 63 do Packet.Payload[J] := $A5;
    Results[Offset] := USBF401PollRx(Packet);
    Results[Offset + 1] := Packet.Endpoint;
    Results[Offset + 2] := Packet.DataPID;
    Results[Offset + 3] := Packet.Count;
    for J := 0 to 63 do Results[Offset + 4 + J] := Packet.Payload[J];
    inc(Offset, 68);
  end;
  Results[Offset] := ${MARKER:X};
  while true do;
end.
""")
    unit = ROOT / 'libraries/usb/ArmUSBF401Rx.mpas'
    images = []
    for name in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            build = apc.build(source, [unit], out, profile, target=name)
            actual, _ = observe(out, TARGETS[name], reads, image_name=NAME, result_count=len(values))
            if actual != values:
                position = next(i for i, (a, b) in enumerate(zip(actual, values)) if a != b)
                raise AssertionError((name, profile, position // 68, position % 68,
                                      actual[position], values[position]))
            asm = (out / (NAME + '.disasm.txt')).read_text(encoding='ascii')
            routine = re.search(r'<ARMUSBF401RX_\$\$_USBF401POLLRX[^>]*>:\n(.*?)(?:\n\n|\Z)',
                                asm, re.I | re.S)[1]
            assert all(f'{address:08x}' in routine.lower() for address in (GINTSTS, GRXSTSP, FIFO))
            images.append(dict(target=name, profile=profile, imageSha256=build['sha256']))
    report = dict(status='passed', images=images, transactionsPerImage=len(CASES),
                  mmioReadsPerImage=len(reads), resultsPerImage=len(values),
                  rejectedMappings=invalid_mappings(), hardwareAccessed=False)
    (ROOT / 'reports/usb-f401-rx.json').write_text(
        json.dumps(report, indent=2) + '\n', encoding='utf-8', newline='\n'
    )
    print(f'{len(images)} images passed, {len(CASES)} transactions per image, {len(reads)} MMIO reads.')


if __name__ == '__main__':
    main()

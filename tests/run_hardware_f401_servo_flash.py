"""Verify ServoEEPROM on the authorized F401 and restore its original Flash."""

from datetime import datetime, timezone
import hashlib
import json
import re
import struct
import time

import serial
from serial.tools import list_ports

import f401_flash_runner as bench
import f401_ram_runner as ram
from compat.corpus import verify_snapshot
from run_dma_config import write
from run_servo_flash_read import FIX, ROOT, SECTOR_BYTES, SERVO, record
from run_servo_flash_write import NATIVE_SHA256


BASE = 0x08000000
BYTES = 0x40000
SECTOR = BASE + BYTES - SECTOR_BYTES
VALUE = 0xC4A5E93D
MARKER = 0x600D0073
WORK = ROOT / 'build/servo-flash-hardware'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def usb_reference():
    deadline = time.monotonic() + 25
    last_error = None
    while time.monotonic() < deadline:
        for port in list_ports.comports():
            if (port.vid, port.pid) != (0x2DBC, 0x0402):
                continue
            try:
                with serial.Serial(port.device, 115200, timeout=1, write_timeout=1) as stream:
                    stream.reset_input_buffer()
                    stream.write(b'help\r\n')
                    reply = stream.readline()
                    if b'servo get' in reply:
                        return dict(port=port.device, reply=reply.decode('ascii').strip())
            except serial.SerialException as exc:
                last_error = exc
        time.sleep(0.5)
    raise RuntimeError('Reference ServoEEPROM did not answer over USB CDC') from last_error


def probe(work, stage, old_value, old_count):
    action = ('SlotValue := $%08X; memcpy(@Contents[0], @SlotValue, 4); '
               'if FlashWrite(Contents) then Results[3] := 1' % VALUE
              if stage == 'append' else 'if FlashErase() then Results[3] := 1')
    source = write(work / stage / 'source/ServoPhysical.mpas', f"""
program ServoPhysical;
uses uFlash;
var
  Results: array[0..8] of dword;
  Contents: TFlashData;
  SlotValue: dword;
begin
  if FlashRead(Contents) then Results[0] := 1;
  Results[1] := FlashValidCopies;
  memcpy(@SlotValue, @Contents[0], 4);
  Results[2] := SlotValue;
  if (Results[0] = 1) and (FlashValidCopies = {old_count}) and
     (SlotValue = ${old_value:08X}) then begin
    {action};
    Results[4] := FlashLastError;
    if FlashRead(Contents) then Results[5] := 1;
    Results[6] := FlashValidCopies;
    Results[7] := FlashLastError;
  end;
  Results[8] := ${MARKER:X};
  while true do;
end.
""")
    return ram.build(source, [SERVO / 'uFlash.mpas', SERVO / 'uMCUConfig.mpas'],
                     work / stage / 'sram', 'release', fixes=(FIX,))


def run_probe(work, stage, artifact, expected):
    image, symbols, _ = artifact
    location, = [value for symbol, value in symbols.items() if symbol.endswith('_$$_RESULTS')]
    actual, info = ram.run(image, symbols, location, len(expected), work / stage / 'run',
                           run_ms=4000 if stage == 'erase' else 1500)
    faults, _ = bench.read_stable(work / stage / 'run', 'faults', 0xE000ED28, 8, bytes(8))
    assert faults == bytes(8) and actual == expected, (stage, actual, expected)
    # The loader operates only in SRAM. The tested application writes the EEPROM sector.
    return dict(imageSha256=info['imageSha256'], resultSha256=info['resultSha256'],
                resultReadbackCrossToolMatched=info['resultReadbackCrossToolMatched'],
                cfsr=0, hfsr=0, flashChangedByProbe=True)


def restore(work, original):
    current, _ = bench.read_stable(work, 'restore-current', BASE, BYTES)
    restored = None
    if current != original:
        sector_only = current[:BYTES - SECTOR_BYTES] == original[:BYTES - SECTOR_BYTES]
        address = SECTOR if sector_only else BASE
        offset = address - BASE
        source = original[offset:]
        # Shorten trailing erased space on sector restore. If erase is needed,
        # CubeProgrammer erases the touched sector before programming.
        length = (len(source.rstrip(b'\xff')) + 3) & ~3 if sector_only else len(source)
        assert length > 0
        data = work / 'restore.bin'
        data.write_bytes(source[:length])
        skip = ('--skipErase',) if all((a & b) == b for a, b in zip(current[offset:], source)) else ()
        bench.identity(bench.call(work, 'restore-identity', '-r32', '0xE0042000', 4,
                                  '-r16', '0x1FFF7A22', 2))
        text = bench.call(work, 'restore-program', '-halt', *skip, '-d', data, hex(address), '-v')
        assert re.search(r'(verification.*success|verified successfully)', text, re.I), text
        restored = dict(address=address, bytes=length, skipErase=bool(skip))
    _, reads = bench.read_stable(work, 'restored', BASE, BYTES, original)
    bench.call(work, 'restart-reference', '-rst', '-run')
    return dict(program=restored, reads=reads, sha256=digest(original))


def main():
    verify_snapshot(SERVO)
    work = WORK / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    reference = (ROOT / 'build/servo-eeprom-usb-bench/20261208T152312Z/ServoEEPROM.bin').read_bytes()
    assert digest(reference) == NATIVE_SHA256
    identity = bench.identity(bench.call(work, 'identity', '-r32', '0xE0042000', 4,
                                         '-r16', '0x1FFF7A22', 2))
    try:
        original, reads = bench.read_stable(work, 'original', BASE, BYTES)
        assert original[:len(reference)] == reference
        prefix, sector = original[:BYTES - SECTOR_BYTES], original[-SECTOR_BYTES:]
        slots = [sector[i:i + 16] for i in range(0, SECTOR_BYTES, 16)]
        records = []
        for slot in slots:
            sequence, value, _, _ = struct.unpack('<IIII', slot)
            if slot == record(sequence, value):
                records.append((sequence, value))
        sequence, previous_value = max(records)
        assert 0 < sequence < 0xFFFFFFFF and previous_value != VALUE
        index = next(i for i, slot in enumerate(slots) if slot[:4] == b'\xff' * 4)
        assert slots[index] == b'\xff' * 16
        expected_sector = bytearray(sector)
        expected_sector[index * 16:(index + 1) * 16] = record(sequence + 1, VALUE)
        phases = [
            ('append', probe(work, 'append', previous_value, len(records)),
             [1, len(records), previous_value, 1, 0, 1, len(records) + 1, 0, MARKER],
             prefix + expected_sector),
            ('erase', probe(work, 'erase', VALUE, len(records) + 1),
             [1, len(records) + 1, VALUE, 1, 0, 0, 0, 1, MARKER],
             prefix + b'\xff' * SECTOR_BYTES),
        ]
        bench.read_stable(work, 'before-write-sector', SECTOR, SECTOR_BYTES, sector)
    except Exception:
        bench.call(work, 'resume-start-guard', '-run')
        raise
    completed = []
    try:
        for stage, artifact, expected, flash in phases:
            probe_info = run_probe(work, stage, artifact, expected)
            _, after = bench.read_stable(work, 'after-' + stage, BASE, BYTES, flash)
            completed.append(dict(stage=stage, probe=probe_info, readback=after))
    finally:
        restoration = restore(work, original)
    usb_reference()
    # The stock PWMInit alternates 1850/1150 us and appends the new PWM value.
    boot_value = 0x5653047E if previous_value == 0x5653073A else 0x5653073A
    boot_sector = bytearray(sector)
    boot_sector[index * 16:(index + 1) * 16] = record(sequence + 1, boot_value)
    try:
        _, boot_reads = bench.read_stable(work, 'stock-boot', BASE, BYTES, prefix + boot_sector)
    finally:
        bench.call(work, 'resume-after-boot-verification', '-run')
    usb = usb_reference()
    verify_snapshot(SERVO)
    report = dict(status='passed', identity=identity, probeSerial=ram.SERIAL,
                  sectorAddress=SECTOR, appendedSlot=index, originalReads=reads,
                  phases=completed, restoration=restoration, referenceUsb=usb, stockBootReads=boot_reads,
                  logs=work.relative_to(ROOT).as_posix())
    (ROOT / 'reports/servo-flash-hardware.json').write_text(
        json.dumps(report, indent=2) + '\n', encoding='utf-8', newline='\n'
    )
    print('Physical append and erase verified; firmware and EEPROM restored.')
    print(usb)


if __name__ == '__main__':
    main()

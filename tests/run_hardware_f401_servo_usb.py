"""Flash and verify the full ARM Pascal ServoEEPROM on the authorized F401."""

import argparse
import hashlib
import json
import re
import struct
import time
from pathlib import Path

import serial
from serial.tools import list_ports

import f401_flash_runner as bench
from build_servo_f401_usb import ROOT, WORK


BASE = 0x08000000
SIZE = 0x40000
EEPROM_OFFSET = 0x20000
USB_ID = (0x2DBC, 0x0402)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def usb_commands(timeout=25):
    deadline = time.monotonic() + timeout
    last_error = None
    while time.monotonic() < deadline:
        for port in list_ports.comports():
            if (port.vid, port.pid) != USB_ID:
                continue
            try:
                with serial.Serial(port.device, 115200, timeout=1, write_timeout=1) as stream:
                    replies = {}
                    for command in ('help', 'servo get'):
                        stream.reset_input_buffer()
                        stream.write(command.encode('ascii') + b'\r')
                        replies[command] = stream.readline().decode('ascii', errors='replace').strip()
                    if ('servo get' in replies['help'] and
                            re.fullmatch(r'SERVO CH1=(1150|1850) us', replies['servo get'])):
                        return dict(port=port.device, hwid=port.hwid, replies=replies)
                    last_error = replies
            except serial.SerialException as exc:
                last_error = str(exc)
        time.sleep(0.5)
    raise RuntimeError(f'ServoEEPROM CDC commands did not complete: {last_error}')


def diagnostics(folder, symbols, *, halted=False):
    entries = [symbol for symbol in symbols if any(symbol.endswith('_$$_' + name) for name in (
        'COREREADY', 'USBFSRESETS', 'USBFSENUMERATIONS', 'USBFSSETUPS',
        'USBFSRXFAULTS', 'USBFSLASTREQUEST', 'CONTROLONWIRE', 'SETUPWAITING'))]
    addresses = {
        'RCC_CR': 0x40023800, 'RCC_PLLCFGR': 0x40023804, 'RCC_CFGR': 0x40023808,
        'GINTSTS': 0x50000014, 'GINTMSK': 0x50000018, 'DCFG': 0x50000800,
        'DCTL': 0x50000804, 'DSTS': 0x50000808, 'DAINT': 0x50000818,
        'DIEPCTL0': 0x50000900, 'DIEPINT0': 0x50000908, 'DIEPTSIZ0': 0x50000910,
        'DOEPCTL0': 0x50000B00, 'DOEPINT0': 0x50000B08, 'DOEPTSIZ0': 0x50000B10,
        'CFSR': 0xE000ED28, 'HFSR': 0xE000ED2C,
    }
    addresses.update({key.split('_$$_')[-1]: symbols[key] for key in entries})
    options = [arg for address in addresses.values() for arg in ('-r32', hex(address), 4)]
    if halted:
        try:
            log = bench.call(folder, 'registers-failure', '-halt', *options, '-coreReg', 'PC', 'XPSR')
        finally:
            bench.call(folder, 'resume', '-run')
    else:
        log = bench.call(folder, 'registers-live', *options)
    values = {int(address, 16): int(value, 16) for address, value in re.findall(
        r'(0x[0-9a-f]{8})\s*:\s*([0-9a-f]{8})', log, re.I)}
    return {name: values[address] for name, address in addresses.items() if address in values}


def backup(folder):
    assert (folder / 'preflight.json').is_file(), folder
    first = (folder / 'original-1.bin').read_bytes()
    assert len(first) == SIZE and (folder / 'original-2.bin').read_bytes() == first
    return first


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path, help='Hardware directory with its two verified original backups')
    parser.add_argument('attempt', help='New label for this firmware attempt')
    parser.add_argument('--verify-only', action='store_true', help='Use verified program captures and check the running USB device')
    args = parser.parse_args()
    base = args.folder.resolve()
    assert base.is_relative_to(WORK / 'hardware')
    assert re.fullmatch(r'[A-Za-z0-9-]+', args.attempt)
    saved = backup(base)
    folder = base / args.attempt
    if args.verify_only:
        assert folder.is_dir()
    else:
        folder.mkdir(exist_ok=False)
    release = WORK / 'release'
    image = release / 'ServoEEPROM.bin'
    binary = image.read_bytes()
    sp, entry = struct.unpack_from('<II', binary)
    assert sp == 0x20010000 and entry & 1 and BASE <= entry - 1 < BASE + len(binary)
    assert 404 < len(binary) < EEPROM_OFFSET
    metadata = json.loads((release / 'build-result.json').read_bytes())
    assert metadata['target'] == 'STM32F401CC' and metadata['sha256'] == sha(binary)
    symbols = {parts[2]: int(parts[0], 16)
               for line in (release / 'ServoEEPROM.symbols.txt').read_text().splitlines()
               if len(parts := line.split()) == 3}
    if args.verify_only:
        identity = bench.identity((folder / 'identity.log').read_text(encoding='utf-8'))
        eeprom = (folder / 'eeprom-before-1.bin').read_bytes()
        assert len(eeprom) == SIZE - EEPROM_OFFSET and eeprom == (folder / 'eeprom-before-2.bin').read_bytes()
        program_reads = []
        for index in (1, 2):
            recorded = folder / f'program-prefix-{index}.bin'
            assert recorded.read_bytes() == binary
            program_reads.append(dict(file=recorded.name, sha256=sha(binary), bytes=len(binary),
                                      matchesExpected=True))
        eeprom_reads = [dict(file=f'eeprom-before-{index}.bin', sha256=sha(eeprom), bytes=len(eeprom))
                        for index in (1, 2)]
    else:
        identity = bench.identity(bench.call(folder, 'identity', '-r32', '0xE0042000', 4,
                                             '-r16', '0x1FFF7A22', 2))
        eeprom, eeprom_reads = bench.read_stable(folder, 'eeprom-before', BASE + EEPROM_OFFSET,
                                                SIZE - EEPROM_OFFSET)
        log = bench.call(folder, 'program', '-halt', '-d', image, hex(BASE), '-v')
        assert re.search(r'(verification.*success|verified successfully)', log, re.I), log
        _, program_reads = bench.read_stable(folder, 'program-prefix', BASE, len(binary), binary)
        bench.call(folder, 'start', '-rst', '-run')
    try:
        usb_before = usb_commands()
    except Exception:
        registers = diagnostics(folder, symbols, halted=True)
        print('USB diagnostic:', {key: hex(value) for key, value in registers.items()}, flush=True)
        print('Serial ports:', [port.hwid for port in list_ports.comports()], flush=True)
        raise
    registers = diagnostics(folder, symbols)
    assert registers['CFSR'] == registers['HFSR'] == 0, registers
    assert registers['USBFSENUMERATIONS'] != 0 and registers['USBFSSETUPS'] != 0, registers
    assert registers['USBFSRXFAULTS'] == 0, registers
    usb = usb_commands()
    assert usb['hwid'] == usb_before['hwid'] and usb['replies'] == usb_before['replies']
    out = dict(status='passed', probeSerial=bench.SERIAL, identity=identity, imageBytes=len(binary),
               imageSha256=sha(binary), stockBackupSha256=sha(saved), eepromBeforeSha256=sha(eeprom),
               programReads=program_reads, eepromBeforeReads=eeprom_reads, usb=usb, usbBeforeDiagnostics=usb_before,
               registers=registers, logs=folder.relative_to(ROOT).as_posix())
    (ROOT / 'reports/servo-f401-otg-hardware.json').write_text(
        json.dumps(out, indent=2) + '\n', encoding='utf-8', newline='\n')
    print(usb, flush=True)


if __name__ == '__main__':
    main()

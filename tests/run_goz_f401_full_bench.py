"""Run the complete GozStend release from SRAM and check SWD and COM telemetry."""

import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import struct
import subprocess
import time
from unittest.mock import patch

import serial

import apc
import f401_flash_runner as cube
import f401_ram_runner as ram
import run_goz_f401_full as full
from run_goz_f401_bench import WORK, restore


REQUEST = bytes.fromhex('24 52 3c 00 00 00')
REPLY = bytes.fromhex('24 52 3e 0c 00 00 00 00 00 00 00 00 00 00 00 00 00 0c')
BAUD = 250000
FLASH_BASE = 0x08000000
CODE_BYTES = 0xC000


def exchange(port, attempts=4):
    observed = bytearray()
    for _ in range(attempts):
        port.reset_input_buffer()
        port.write(REQUEST)
        port.flush()
        response = port.read(128)
        observed.extend(response)
        if REPLY in response:
            return bytes(observed)
    raise RuntimeError(f'No valid read-only reply from {port.port}: {observed.hex(" ")}')


def openocd(folder, label, sn, commands, *, work_area=0):
    config = folder/(label+'.cfg')
    config.write_text('\n'.join([
        'gdb_port disabled', 'tcl_port disabled', 'telnet_port disabled',
        f'set WORKAREASIZE {work_area:#x}', 'source [find interface/stlink-dap.cfg]',
        'transport select dapdirect_swd', 'adapter serial '+sn,
        'source [find target/stm32f4x.cfg]', 'adapter speed 1000',
        'reset_config none', 'cortex_m reset_config sysresetreq', 'init', 'halt',
        'if {([mrw 0xE0042000] & 0xFFF) != 0x423 || [mrh 0x1FFF7A22] != 256} {error "Wrong F401 device"}',
        *commands, 'shutdown', '',
    ]), encoding='ascii')
    tools = apc.backend().tools({'root': full.ROOT}, debug=True)
    run = subprocess.run([tools['openocd'], '-s', tools['openocdScripts'], '-f', str(config)],
                         cwd=folder, capture_output=True, timeout=45)
    log = (run.stdout + run.stderr).decode('utf-8', errors='replace')
    (folder/(label+'.log')).write_text(log, encoding='utf-8')
    if run.returncode or re.search(r'^Error\s*:', log, re.M | re.I):
        raise RuntimeError(log[-6000:])
    return log


def snapshot(folder, sn, symbols, index, flash_dump=None, *, fpu='SOFT'):
    axes = [symbols[f'U_$UADXL345SOFT_$$_ACC{axis}'] for axis in ('X', 'Y', 'Z', 'VIB')]
    raw_axes = ' '.join(f'[mrh {address:#x}]' for address in axes)
    capture = [
        'echo [capture "reg pc"]',
        'echo [capture "reg r0"]',
        f'echo [format "APC_AXES %04x %04x %04x %04x" {raw_axes}]',
        'echo [format "APC_STATE %08x %08x %08x %08x %08x" [mrw 0xE000ED28] '
        '[mrw 0xE000ED2C] [mrw 0xE000ED08] [mrw 0x40023808] [mrw 0x40011008]]',
        'echo [format "APC_FPU %08x %08x" [mrw 0xE000ED88] [mrw 0xE000EF34]]',
        'echo [format "APC_CCR %d %d %d %d" [mrw 0x40000434] [mrw 0x40000438] '
        '[mrw 0x4000043C] [mrw 0x40000440]]',
    ]
    log = openocd(folder, f'sample-{index}', sn, [*capture, *([flash_dump] if flash_dump else []), 'resume'])
    match = re.search(r'APC_AXES ([0-9a-f]{4}(?: [0-9a-f]{4}){3})', log, re.I)
    state = re.search(r'APC_STATE ([0-9a-f]{8}(?: [0-9a-f]{8}){4})', log, re.I)
    pwm = re.search(r'APC_CCR (\d+(?: \d+){3})', log)
    active_fpu = re.search(r'APC_FPU ([0-9a-f]{8}) ([0-9a-f]{8})', log, re.I)
    assert match and state and pwm and active_fpu, log
    cfsr, hfsr, vtor, cfgr, brr = [int(value, 16) for value in state[1].split()]
    values = [int(value, 16) for value in match[1].split()]
    axes = list(struct.unpack('<4h', struct.pack('<4H', *values)))
    assert cfsr == hfsr == 0 and vtor == 0x20000000, (cfsr, hfsr, vtor)
    assert cfgr & 0xFCFF == 0x100A and brr == 336, (cfgr, brr)
    assert pwm[1] == '0 0 0 0', pwm[1]
    cpacr, fpccr = [int(value, 16) for value in active_fpu.groups()]
    if fpu != 'SOFT':
        assert cpacr & 0x00F00000 == 0x00F00000 and fpccr & 0xC0000000 == 0x80000000
    return {'axesXYZVibration': axes, 'cfsr': cfsr, 'hfsr': hfsr, 'vtor': vtor,
            'rccCfgr': cfgr, 'usart1Brr': brr, 'tim3Ccr': [0]*4, 'cpacr': cpacr, 'fpccr': fpccr}


def dump_memory(path, address, size):
    return f'dump_image {ram.tcl_path(path)} {address:#x} {size:#x}'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--probe-serial', required=True)
    parser.add_argument('--port', required=True)
    parser.add_argument('--flash-backup', required=True, type=Path)
    parser.add_argument('--project', type=Path, default=full.goz.SNAPSHOT/'F401.mppar')
    parser.add_argument('--real32', action='store_true', help='Enable the pinned telemetry Real-width fix')
    parser.add_argument('--report', type=Path, help='Write a separate result for this probe')
    args = parser.parse_args()
    if not re.fullmatch(r'[0-9A-Fa-f]{24}', args.probe_serial):
        parser.error('ST-Link serial must contain 24 hexadecimal digits')
    backup = args.flash_backup.resolve(strict=True)
    if not backup.is_relative_to(full.ROOT/'build') or backup.stat().st_size != 0x40000:
        parser.error('Flash backup must be a complete 256 KiB local dump under build/')
    expected_flash = backup.read_bytes()

    folder = WORK/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')/'full'
    folder.mkdir(parents=True)
    fixes = [*full.FIXES, *(['goz-real32'] if args.real32 else [])]
    image, symbols, result = ram.build(args.project, [], folder/'image', 'release', libraries=full.LIBRARIES,
                                       fixes=fixes, target_name=full.TARGET.name, code_bytes=CODE_BYTES)
    data = image.read_bytes()
    stack, entry = struct.unpack_from('<II', data)
    assert stack == 0x20010000 and entry & 1 and 0x20000000 < entry < 0x20000000+len(data)
    assert 404 < len(data) < CODE_BYTES and symbols['_bss_end'] <= 0x2000FC00
    project = result['legacyProject']
    assert len(project['sources']) == 10 and project['excludedUnits'] == []
    before, after = folder/'flash-before.bin', folder/'flash-after.bin'
    loaded = folder/'sram-loaded.bin'
    with serial.Serial(port=None, baudrate=BAUD, timeout=0.25, write_timeout=0.25) as port:
        port.port = args.port
        port.dtr = port.rts = False
        port.open()
        reference_before = exchange(port)
        try:
            openocd(folder, 'flash-before', args.probe_serial,
                    [dump_memory(before, FLASH_BASE, len(expected_flash)), 'resume'])
            if before.read_bytes() != expected_flash:
                raise RuntimeError(f'Flash differs from the provided backup. See {before}')
            openocd(folder, 'load', args.probe_serial, [
                'reset halt', 'load_image '+ram.tcl_path(image)+' 0x20000000 bin',
                dump_memory(loaded, 0x20000000, len(data)),
            ])
            if loaded.read_bytes() != data:
                raise RuntimeError(f'SRAM readback differs from the compiled image. See {loaded}')
            openocd(folder, 'start', args.probe_serial, [
                'reg msp 0x20010000', 'reg psp 0x2000f000', 'reg control 0',
                'reg xpsr 0x01000000', 'reg primask 1', 'reg basepri 0', 'reg faultmask 0',
                f'resume {entry&~1:#x}',
            ])
            samples = []
            for index in range(4):
                time.sleep(0.1)
                final_dump = dump_memory(after, FLASH_BASE, len(expected_flash)) if index == 3 else None
                samples.append(snapshot(folder, args.probe_serial, symbols, index, final_dump, fpu=result['fpu']))
            if after.read_bytes() != expected_flash:
                raise RuntimeError(f'Flash readback changed during the SRAM run. See {after}')
            response = exchange(port)
        finally:
            with patch.object(cube, 'SERIAL', args.probe_serial):
                restore(folder)
        reference_after = exchange(port)
    norms = [round(math.hypot(*row['axesXYZVibration'][:3]), 2) for row in samples]
    assert all(128 < norm < 384 for norm in norms), samples
    assert len({tuple(row['axesXYZVibration'][:3]) for row in samples}) > 1, samples
    report = {'status': 'passed', 'probeSerial': args.probe_serial, 'port': args.port, 'baud': BAUD,
              'request': REQUEST.hex(' '), 'armReply': response.hex(' '),
              'referenceReplyBefore': reference_before.hex(' '), 'referenceReplyAfter': reference_after.hex(' '),
              'fpu': result['fpu'],
              'project': project, 'loadAddress': 0x20000000, 'memoryMode': 'SRAM link and execution',
              'imageSha256': ram.sha(image), 'imageBytes': len(data), 'samples': samples, 'normLSB': norms,
              'flashWritten': False, 'flashVerifiedBeforeAndAfter': True, 'flashSha256': ram.sha(backup),
              'sramVerifiedBeforeExecution': True,
              'logs': folder.relative_to(full.ROOT).as_posix()}
    name = 'goz-f401-full-bench.json' if result['fpu']=='SOFT' else 'goz-f401-fpu-bench.json'
    if args.real32:
        name = 'goz-f401-real32-bench.json'
    path = args.report or full.ROOT/'reports'/name
    path.write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
    print(json.dumps({key: value for key, value in report.items() if key != 'project'}, indent=2))


if __name__ == '__main__':
    main()

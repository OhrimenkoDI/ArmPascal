"""Program a reviewed GozStend Flash build and verify COM, sensor and idle PWM on F401."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import time
from unittest.mock import patch

import serial

import f401_flash_runner as cube
from run_goz_f401_full_bench import BAUD, exchange, openocd
from f401_ram_runner import tcl_path

FLASH = 0x08000000
SIZE = 0x40000
CODEX_GREETING = b'CB protocol: 1\r\nFirmware built with ARM Pascal by Codex\r\n'


def hash_bytes(data):
    return hashlib.sha256(data).hexdigest()


def measure(folder, probe, symbols, sample_index):
    axes = [symbols[f'U_$UADXL345SOFT_$$_ACC{axis}'] for axis in ('X', 'Y', 'Z', 'VIB')]
    addresses = (0xE000ED28, 0xE000ED2C, 0xE000ED08, 0x40023808, 0x40011008,
                 0x40000434, 0x40000438, 0x4000043C, 0x40000440)
    words = ' '.join(f'[mrw {address:#x}]' for address in addresses)
    halves = ' '.join(f'[mrh {address:#x}]' for address in axes)
    log = openocd(folder, f'flash-live-{sample_index}', probe, [
        'echo [format "APC_STATE ' + ' '.join(['%08x'] * len(addresses)) + '" ' + words + ']',
        'echo [format "APC_AXES %04x %04x %04x %04x" ' + halves + ']', 'resume'])
    state = re.search(r'APC_STATE ([0-9a-f]{8}(?: [0-9a-f]{8}){8})', log, re.I)
    samples = re.search(r'APC_AXES ([0-9a-f]{4}(?: [0-9a-f]{4}){3})', log, re.I)
    if not state or not samples:
        raise RuntimeError('Missing live SWD state')
    cfsr, hfsr, vtor, clock, brr, *pwm = map(lambda value: int(value, 16), state[1].split())
    if (cfsr, hfsr, vtor) != (0, 0, FLASH) or clock & 0xFCFF != 0x100A or brr != 336 or any(pwm):
        raise RuntimeError(f'Unexpected runtime state: {state[1]}')
    xyzv = struct.unpack('<4h', struct.pack('<4H', *(int(v, 16) for v in samples[1].split())))
    return {'cfsr':cfsr, 'hfsr':hfsr, 'vtor':vtor, 'rccCfgr':clock,
            'usart1Brr':brr, 'tim3Ccr':pwm, 'axesXYZVibration':xyzv}


def read_codex_greeting(port):
    port.reset_input_buffer()
    port.dtr = True
    payload = bytearray()
    try:
        until = time.monotonic() + 7
        while time.monotonic() < until:
            payload.extend(port.read(256))
            if CODEX_GREETING in payload and b'Developed by' not in payload:
                return bytes(payload)
    finally:
        port.dtr = False
    raise RuntimeError(f'The requested greeting was not received on {port.port}')


def program(folder, image, data, label):
    path = tcl_path(image)
    openocd(folder, label, cube.SERIAL, [
        'reset halt',
        f'flash write_image erase {path} {FLASH:#010x} bin',
        f'verify_image {path} {FLASH:#010x} bin',
    ], work_area=0x2000)
    _, reads = cube.read_stable(folder, label+'-verify', FLASH, len(data), data)
    cube.call(folder, label+'-reset-run', '-rst', '-run')
    return reads


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--probe', required=True)
    parser.add_argument('--port', required=True)
    parser.add_argument('--artifact', type=Path, required=True)
    parser.add_argument('--snapshots', nargs=2, type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--expect-codex-greeting', action='store_true')
    args = parser.parse_args()
    base = cube.ROOT / 'build'
    artifact = args.artifact.resolve()
    folder = args.output.resolve()
    backups = [p.resolve(strict=True) for p in args.snapshots]
    if not re.fullmatch(r'[0-9A-Fa-f]{24}', args.probe) or not all(
           p.is_relative_to(base) for p in (artifact, folder, *backups)):
        parser.error('A pinned ST-Link and local build paths are required')
    if backups[0] == backups[1]:
        parser.error('Two distinct backup files are required')
    before = backups[0].read_bytes()
    if len(before) != SIZE or before != backups[1].read_bytes():
        raise ValueError('The complete pre-test backups must match')
    build = json.loads((artifact/'build-result.json').read_bytes())
    elf = Path(build['elf'])
    image = artifact/(elf.stem + '.bin')
    data = image.read_bytes()
    symbols = {row[2]: int(row[0], 16) for line in
               (artifact/(elf.stem + '.symbols.txt')).read_text().splitlines()
               if len(row := line.split()) == 3}
    if (build['profile'], build['target']) != ('release', 'STM32F401RC'):
        raise ValueError('Expected a GozStend STM32F401RC Release artifact')
    if build['sha256'] != hash_bytes(data) or build['flashBytes'] != len(data):
        raise ValueError('The BIN must match the build information')
    if args.expect_codex_greeting and (CODEX_GREETING not in data or b'Developed by' in data):
        raise ValueError('The selected artifact does not contain the requested greeting')
    project = build['legacyProject']
    if Path(project['sources'][0]).name.lower() != 'f401.mpas' or len(project['sources']) != 10 or project['excludedUnits']:
        raise ValueError('A complete F401.mppar application build is required')
    for axis in ('X', 'Y', 'Z', 'VIB'):
        if f'U_$UADXL345SOFT_$$_ACC{axis}' not in symbols:
            raise ValueError('Missing telemetry symbols')
    cube.validate(image, symbols, symbols['U_$UADXL345SOFT_$$_ACCX'], 1)
    folder.mkdir(parents=True, exist_ok=True)
    report = {'status':'started', 'probe':args.probe, 'port':args.port, 'baud':BAUD,
              'flashBytes':len(data), 'mparmFlashBytes':19616, 'ramStatic':build['staticRamBytes'],
              'sha256':build['sha256'], 'beforeSha256':hash_bytes(before), 'motorCommandsSent':False,
              'bin':str(image), 'backups':[str(p) for p in backups]}
    changed = False
    try:
        with patch.object(cube, 'SERIAL', args.probe), patch.object(cube, 'SWD_KHZ', 1000), serial.Serial(
            port=None, baudrate=BAUD, timeout=0.25, write_timeout=0.25) as port:
            port.port = args.port
            port.dtr = port.rts = False
            port.open()
            report['baselineReply'] = exchange(port).hex(' ')
            report['identity'] = cube.identity(cube.call(folder, 'identity', '-r32', '0xE0042000', 4,
                                                         '-r16', '0x1FFF7A22', 2))
            _, report['preTestReads'] = cube.read_stable(folder, 'flash-live-before', FLASH, len(data),
                                                        before[:len(data)])
            try:
                changed = before[:len(data)] != data
                report['flashWriteAttempted'] = changed
                report['flashWritten'] = False
                if changed:
                    report['readback'] = program(folder, image, data, 'program-release')
                    report['flashWritten'] = True
                else:
                    cube.call(folder, 'start-existing-release', '-rst', '-run')
                if args.expect_codex_greeting:
                    greeting = read_codex_greeting(port)
                    (folder/'greeting-com8.bin').write_bytes(greeting)
                    report['greeting'] = CODEX_GREETING.decode('ascii')
                    report['greetingReadbackSha256'] = hash_bytes(greeting)
                report['samples'] = []
                for i in range(3):
                    time.sleep(0.25)
                    report['samples'].append(measure(folder, args.probe, symbols, i))
                report['releaseReplies'] = [exchange(port).hex(' ') for _ in range(3)]
                report['status'] = 'passed'
            except BaseException as error:
                report['status'] = 'failed'
                report['error'] = str(error)[-1200:]
                if changed:
                    try:
                        current, _ = cube.read_stable(folder, 'flash-check-after-error', FLASH, SIZE)
                        if current != before:
                            program(folder, backups[0], before, 'restore-backup')
                        else:
                            cube.call(folder, 'restart-backup', '-rst', '-run')
                        report['restoredReply'] = exchange(port).hex(' ')
                    except Exception as recovery_error:
                        report['recoveryError'] = str(recovery_error)[-1200:]
                raise
    finally:
        (folder/'result.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
        print(json.dumps(report,indent=2))


if __name__ == '__main__':
    main()

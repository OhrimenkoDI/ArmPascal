"""Run Real and Extended arithmetic from SRAM on the identified NUCLEO-F767ZI."""

from dataclasses import replace
import hashlib
import json
import re
import struct
import subprocess
from unittest.mock import patch

import apc
from compat import armbuild
from compat.targets import get_target
from f401_ram_runner import ram_backend, tcl_path
from f401_flash_runner import CUBE
from run_fpu_modes import EXPECTED, MARKER, PROGRAM
from run_dma_config import write


ROOT = apc.ROOT
WORK = ROOT / 'build/f767-ram-fpu'
NATIVE = get_target('STM32F767ZI')
CODE_SIZE = 0x8000
RAM = replace(NATIVE, flash_base=NATIVE.ram_base, flash_bytes=CODE_SIZE,
              ram_base=NATIVE.ram_base + CODE_SIZE, ram_bytes=NATIVE.ram_bytes - CODE_SIZE,
              ram_region='SRAM data above SRAM code')
SERIAL = '0672FF3035344E5043214925'
DEVICE = 0x451


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(source, profile):
    out = WORK / profile
    backend = ram_backend(apc.backend(), RAM)
    with patch.object(apc, 'backend', return_value=backend), patch.object(armbuild, 'get_target', return_value=RAM):
        result = apc.build(source, [], out, profile, target=NATIVE.name)
    image = out / 'FpuModes.bin'
    data = image.read_bytes()
    sp, pc = struct.unpack_from('<II', data)
    assert result['fpu'] == 'VFPV3_D16' and sha(image) == result['sha256']
    assert RAM.vector_bytes < len(data) <= CODE_SIZE and sp == RAM.stack_top
    assert pc & 1 and RAM.flash_base <= pc - 1 < RAM.flash_base + len(data)
    asm = (out / 'FpuModes.disasm.txt').read_text(encoding='ascii')
    assert all(re.search(rf'\bvmul\.f{bits}\b', asm) for bits in (32, 64))
    symbols = {parts[2]: int(parts[0], 16)
               for line in (out / 'FpuModes.symbols.txt').read_text().splitlines()
               if len(parts := line.split()) == 3}
    address, = (value for key, value in symbols.items() if key.endswith('_$$_RESULTS'))
    assert RAM.ram_base <= address and address + 16 <= symbols['_bss_end'] <= RAM.stack_top - 1024
    return {'profile': profile, 'image': image, 'bytes': len(data), 'sha256': result['sha256'],
            'stack': sp, 'entry': pc, 'resultsAddress': address}


def run(images, folder, *, expected=(*EXPECTED, MARKER), dtcm_guard_check=None):
    tools = apc.backend().tools({'root': ROOT}, debug=True)
    cfg = folder / 'run.cfg'
    start = [
        'gdb_port disabled', 'tcl_port disabled', 'telnet_port disabled',
        'set WORKAREASIZE 0', 'source [find interface/stlink-dap.cfg]',
        'transport select dapdirect_swd', f'adapter serial {SERIAL}',
        'source [find target/stm32f7x.cfg]', 'adapter speed 480',
        'reset_config none', 'init', 'halt',
        'set device_id [mrw 0xE0042000]',
        f'if {{($device_id & 0xFFF) != {DEVICE:#x}}} {{error "Wrong device"}}',
        'echo [format "APC_DEVICE %08x" $device_id]',
    ]
    commands = start.copy()
    for image in images:
        profile = image['profile']
        where = f'{RAM.flash_base:#010x}'
        source = tcl_path(image['image'])
        dest = tcl_path(folder / f'{profile}-results.bin')
        readback = tcl_path(folder / f'{profile}-image-readback.bin')
        commands.append('reset halt')
        if dtcm_guard_check:
            address, expected_dtcm = dtcm_guard_check
            before_dtcm = tcl_path(folder / f'{profile}-dtcm-before.bin')
            commands.extend([
                f'mww {address:#010x} 0xa5a5a5a5 {len(expected_dtcm)//4}',
                f'dump_image {before_dtcm} {address:#010x} {len(expected_dtcm)}',
            ])
        commands.extend([
            f'load_image {source} {where} bin',
            f'dump_image {readback} {where} {image["bytes"]}',
            f'reg msp {image["stack"]:#010x}', 'reg control 0', 'reg xpsr 0x01000000',
            'reg primask 1', 'reg basepri 0', 'reg faultmask 0',
            f'resume {image["entry"] & ~1:#010x}', 'sleep 100', 'halt',
            f'dump_image {dest} {image["resultsAddress"]:#010x} {len(expected)*4}',
            f'echo [format "APC_FAULT_{profile} %08x %08x" [mrw 0xE000ED28] [mrw 0xE000ED2C]]',
        ])
        if dtcm_guard_check:
            after_dtcm = tcl_path(folder / f'{profile}-dtcm-after.bin')
            commands.append(f'dump_image {after_dtcm} {address:#010x} {len(expected_dtcm)}')
    # The original Flash program resumes after the two SRAM tests.
    cfg.write_text('\n'.join([*commands, 'reset run', 'shutdown']) + '\n', encoding='ascii')
    argv = [tools['openocd'], '-s', tools['openocdScripts'], '-f', str(cfg)]
    completed = subprocess.run(argv, capture_output=True, timeout=60)
    log = (completed.stdout + completed.stderr).decode('utf-8', errors='replace')
    (folder / 'openocd.log').write_text(log, encoding='utf-8')
    if completed.returncode:
        # Resume the original program even when OpenOCD exits before reset run.
        subprocess.run([str(CUBE), '-c', 'port=SWD', 'sn=' + SERIAL, 'mode=HOTPLUG', '-rst', '-run'],
                       capture_output=True, timeout=30, check=True)
        raise RuntimeError(log[-6000:])
    device, = re.findall(r'APC_DEVICE ([0-9a-f]{8})', log, flags=re.I)
    assert int(device, 16) & 0xfff == DEVICE
    for image in images:
        profile = image['profile']
        path = folder / f'{profile}-results.bin'
        loaded = folder / f'{profile}-image-readback.bin'
        assert loaded.stat().st_size == image['bytes'] and sha(loaded) == image['sha256']
        values = struct.unpack(f'<{len(expected)}I', path.read_bytes())
        assert values == tuple(expected), (profile, values)
        if dtcm_guard_check:
            initial = folder / f'{profile}-dtcm-before.bin'
            final = folder / f'{profile}-dtcm-after.bin'
            assert initial.read_bytes() == b'\xa5' * len(expected_dtcm), profile
            assert final.read_bytes() == expected_dtcm, profile
            image.update(dtcmBeforeSha256=sha(initial), dtcmAfterSha256=sha(final))
        registers, = re.findall(rf'APC_FAULT_{profile} ([0-9a-f]{{8}}) ([0-9a-f]{{8}})', log, flags=re.I)
        assert [int(value, 16) for value in registers] == [0, 0], (profile, registers)
        image.update(image=image['image'].relative_to(ROOT).as_posix(), values=values,
                     readbackSha256=sha(loaded), resultsSha256=sha(path), cfsr=0, hfsr=0)
    return device


def main():
    folder = WORK / 'hardware'
    backups = [folder / f'flash-before-{index}.bin' for index in (1, 2)]
    assert all(path.stat().st_size == NATIVE.flash_bytes for path in backups)
    flash_sha = sha(backups[0])
    assert sha(backups[1]) == flash_sha
    source = write(WORK / 'inputs/FpuModes.mpas', PROGRAM)
    images = [build(source, profile) for profile in ('release', 'debug')]
    device = run(images, folder)
    after = folder / 'flash-after.bin'
    after.unlink(missing_ok=True)
    finished = subprocess.run([str(CUBE), '-c', 'port=SWD', 'sn=' + SERIAL, 'mode=HOTPLUG', 'freq=1000',
                               '-u', hex(NATIVE.flash_base), hex(NATIVE.flash_bytes), str(after)],
                              capture_output=True, timeout=90, check=True)
    (folder / 'flash-after.log').write_bytes(finished.stdout + finished.stderr)
    assert after.stat().st_size == NATIVE.flash_bytes and sha(after) == flash_sha
    report = {'status': 'passed', 'board': 'NUCLEO-F767ZI', 'probeSerial': SERIAL, 'deviceRegister': device,
              'flashSha256': flash_sha, 'sourceSha256': sha(source), 'fpu': 'VFPV3_D16',
              'codeAddress': RAM.flash_base, 'ramDataAddress': RAM.ram_base, 'images': images,
              'logs': folder.relative_to(ROOT).as_posix()}
    (ROOT / 'reports/f767-ram-fpu.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, indent=2), flush=True)


if __name__ == '__main__':
    main()

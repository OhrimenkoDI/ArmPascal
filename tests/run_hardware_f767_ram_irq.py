"""Run F767 legacy IV/ICS handlers through the production startup on a Nucleo."""

import argparse
import json
from pathlib import Path
import re
import struct
import subprocess
from unittest.mock import patch

import apc
from compat import armbuild
from compat.interrupts import vector_table
from f401_ram_runner import ram_backend, tcl_path
from run_dma_config import write
from run_hardware_f767_ram_fpu import CUBE, NATIVE, RAM, ROOT, SERIAL, sha


WORK = ROOT / 'build/f767-interrupts'
NAME = 'F767IrqProbe'
VECTORS = {'TIM4': 46, 'TIM1_UP_TIM10': 41, 'USART2': 54, 'UART5': 69,
           'DMA1_Stream6': 33, 'DMA1_Stream7': 63, 'ETH': 77, 'SysTick': 15}
MARKER = 0x600D0767
ICSR = 0xE000ED04
ISER = 0xE000E100
ISPR = 0xE000E200


def build(profile):
    handlers = '\n'.join(
        f'procedure Handle_{name}(); iv IVT_INT_{name}; ics ICS_AUTO;\n'
        f'begin Results[{index}] := Read32(${ICSR:08X}) and 511; end;'
        for index, name in enumerate(VECTORS))
    source = write(WORK / 'inputs' / f'{NAME}.mpas', f'''program {NAME};
var Results: array[0..{len(VECTORS)}] of DWord;
{handlers}
begin
  Results[{len(VECTORS)}] := ${MARKER:08X};
  while true do;
end.
''')
    folder = WORK / 'ram' / profile
    backend = ram_backend(apc.backend(), RAM)
    with patch.object(apc, 'backend', return_value=backend), patch.object(armbuild, 'get_target', return_value=RAM):
        result = apc.build(source, [], folder, profile, target=NATIVE.name)
    symbols = {parts[2]: int(parts[0], 16)
               for line in (folder / f'{NAME}.symbols.txt').read_text().splitlines()
               if len(parts := line.split()) == 3}
    image = folder / f'{NAME}.bin'
    binary = image.read_bytes()
    sp, pc = struct.unpack_from('<II', binary)
    assert sha(image) == result['sha256']
    assert RAM.vector_bytes < len(binary) <= RAM.flash_bytes and sp == RAM.stack_top
    assert pc & 1 and RAM.flash_base <= pc - 1 < RAM.flash_base + len(binary)
    table = struct.unpack_from(f'<{16 + RAM.irqs}I', binary)
    assert [row['vectorIndex'] for row in result['interruptBindings']] == list(VECTORS.values())
    for slot in vector_table(NATIVE.name):
        index = slot['vectorIndex']
        label = f'APC_ENTRY_{index}' if index in VECTORS.values() else 'Default_Handler'
        assert table[index] == (0 if slot['stHandler'] == '0' else symbols[label] | 1)
    results, = (value for key, value in symbols.items() if key.endswith('_$$_RESULTS'))
    assert RAM.ram_base <= results < results + 4 * (len(VECTORS) + 1) <= symbols['_bss_end']
    return {'profile': profile, 'image': image, 'bytes': len(binary), 'sha256': result['sha256'],
            'sourceSha256': sha(source), 'entry': pc, 'stack': sp, 'resultsAddress': results}


def run(images, baseline):
    reference = json.loads((baseline / 'reference.json').read_bytes())
    for index in (1, 2):
        image = baseline / f'flash-{index}.bin'
        assert image.stat().st_size == NATIVE.flash_bytes and sha(image) == reference['flashSha256']
    connection = [str(CUBE), '-c', 'port=SWD', 'sn=' + SERIAL, 'mode=HOTPLUG', 'freq=1000']
    directory = WORK / 'hardware'
    directory.mkdir(exist_ok=True)
    cfg = directory / 'probe.cfg'
    commands = [
        'gdb_port disabled', 'tcl_port disabled', 'telnet_port disabled',
        'set WORKAREASIZE 0', 'source [find interface/stlink-dap.cfg]',
        'transport select dapdirect_swd', f'adapter serial {SERIAL}',
        'source [find target/stm32f7x.cfg]', 'adapter speed 480',
        'reset_config none', 'init', 'halt',
        'if {([mrw 0xE0042000] & 0xFFF) != 0x451} {error "Wrong device"}',
    ]
    for row in images:
        profile = row['profile']
        where = f'{RAM.flash_base:#010x}'
        readback = tcl_path(directory / f'{profile}-code.bin')
        result = tcl_path(directory / f'{profile}-results.bin')
        commands.extend([
            'reset halt', f'load_image {tcl_path(row["image"])} {where} bin',
            f'dump_image {readback} {where} {row["bytes"]}',
            f'reg msp {row["stack"]:#010x}', 'reg control 0', 'reg xpsr 0x01000000',
            'reg primask 1', 'reg basepri 0', 'reg faultmask 0',
            f'resume {row["entry"] & ~1:#010x}', 'sleep 100', 'halt',
            f'if {{[mrw {row["resultsAddress"] + 4 * len(VECTORS):#x}] != {MARKER:#x}}} {{error "Probe did not start"}}',
        ])
        for index, vector in enumerate(VECTORS.values()):
            if vector == 15:
                commands.append(f'mww {ICSR:#x} 0x04000000')
            else:
                register = ((vector - 16) // 32) * 4
                bit = 1 << ((vector - 16) % 32)
                commands.extend([f'mww {ISER + register:#x} {bit:#x}', f'mww {ISPR + register:#x} {bit:#x}'])
            address = row['resultsAddress'] + 4 * index
            commands.extend(['resume', 'sleep 25', 'halt',
                             f'if {{[mrw {address:#x}] != {vector}}} {{error "Vector {vector} did not return"}}'])
        commands.extend([
            f'dump_image {result} {row["resultsAddress"]:#010x} {4 * (len(VECTORS) + 1)}',
            f'echo [format "APC_FAULT_{profile} %08x %08x" [mrw 0xE000ED28] [mrw 0xE000ED2C]]',
        ])
    cfg.write_text('\n'.join([*commands, 'reset run', 'shutdown']) + '\n', encoding='ascii')
    tools = apc.backend().tools({'root': ROOT}, debug=True)
    argv = [tools['openocd'], '-s', tools['openocdScripts'], '-f', str(cfg)]
    completed = subprocess.run(argv, capture_output=True, timeout=60)
    log = (completed.stdout + completed.stderr).decode('utf-8', errors='replace')
    (directory / 'openocd.log').write_text(log, encoding='utf-8')
    if completed.returncode:
        subprocess.run([*connection, '-rst', '-run'], capture_output=True, timeout=30, check=True)
        raise RuntimeError(log[-6000:])
    for row in images:
        profile = row['profile']
        code = directory / f'{profile}-code.bin'
        results = directory / f'{profile}-results.bin'
        values = list(struct.unpack(f'<{len(VECTORS)+1}I', results.read_bytes()))
        assert values == [*VECTORS.values(), MARKER], (profile, values)
        assert sha(code) == row['sha256']
        assert re.search(rf'APC_FAULT_{profile} 00000000 00000000', log), log
        row.update(readbackSha256=sha(code), resultsSha256=sha(results), activeVectors=values[:-1], cfsr=0, hfsr=0)
    after = directory / 'reference-after.bin'
    after.unlink(missing_ok=True)
    finished = subprocess.run([*connection, '-u', hex(NATIVE.flash_base), hex(NATIVE.flash_bytes), str(after)],
                              capture_output=True, timeout=90, check=True)
    (directory / 'reference-after.log').write_bytes(finished.stdout + finished.stderr)
    assert after.stat().st_size == NATIVE.flash_bytes and sha(after) == reference['flashSha256']
    return {'probeSerial': SERIAL, 'flashSha256': sha(after), 'logs': directory.relative_to(ROOT).as_posix()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, help='Run hardware using this saved two-read reference directory')
    args = parser.parse_args()
    images = [build(profile) for profile in ('release', 'debug')]
    report = {'status': 'passed', 'vectors': VECTORS, 'images': images, 'hardwareTested': bool(args.baseline)}
    if args.baseline:
        report['hardware'] = run(images, args.baseline)
    for image in images:
        image['image'] = image['image'].relative_to(ROOT).as_posix()
    (ROOT / 'reports/f767-interrupts.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, indent=2), flush=True)


if __name__ == '__main__':
    main()

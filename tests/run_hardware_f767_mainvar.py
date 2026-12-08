"""Execute the fixed MainVar startup probe in SRAM on the identified Nucleo."""
import json
import re
import struct
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import apc
from compat import armbuild
from compat.absolute_ram import WINDOW_START, WINDOW_END
from f401_ram_runner import ram_backend
from run_f767_mainvar_layout import INPUT, INPUT_SHA, MARKER, expected_offsets, make_probe
from run_hardware_f767_ram_fpu import CUBE, NATIVE, RAM, SERIAL, run, sha


ROOT = apc.ROOT
WORK = ROOT / 'build/f767-mainvar-hardware'


def build(source, units, profile, result_words, *, output_root=WORK, libraries=()):
    backend = ram_backend(apc.backend(), RAM)
    with patch.object(apc, 'backend', return_value=backend), patch.object(armbuild, 'get_target', return_value=RAM):
        result = apc.build(source, units, output_root / profile, profile, target=NATIVE.name, libraries=libraries)
    image = Path(result['elf']).with_suffix('.bin')
    data = image.read_bytes()
    sp, pc = struct.unpack_from('<II', data)
    assert sha(image) == result['sha256']
    assert RAM.vector_bytes < len(data) <= RAM.flash_bytes and sp == RAM.stack_top
    assert pc & 1 and RAM.flash_base <= pc - 1 < RAM.flash_base + len(data)
    assembly = image.with_suffix('.disasm.txt')
    assert re.search(r'\bstr\.w\s+r3,\s*\[r1\],\s*#4\b', assembly.read_text(encoding='ascii'))
    symbols = {parts[2]: int(parts[0], 16)
               for line in image.with_suffix('.symbols.txt').read_text().splitlines()
               if len(parts := line.split()) == 3}
    address, = (value for name, value in symbols.items() if name.endswith('_$$_RESULTS'))
    assert RAM.ram_base <= address and address + result_words * 4 <= symbols['_bss_end'] <= sp - 1024
    return {'profile': profile, 'image': image, 'bytes': len(data), 'sha256': sha(image),
            'disasmSha256': sha(assembly), 'stack': sp, 'entry': pc, 'resultsAddress': address}


def read_flash(folder, name, reference_hash):
    path = folder / (name + '.bin')
    proc = subprocess.run([str(CUBE), '-c', 'port=SWD', 'sn=' + SERIAL, 'mode=HOTPLUG', 'freq=1000',
                           '-u', hex(NATIVE.flash_base), hex(NATIVE.flash_bytes), str(path)],
                          capture_output=True, timeout=90)
    (folder / (name + '.log')).write_bytes(proc.stdout + proc.stderr)
    proc.check_returncode()
    assert path.stat().st_size == NATIVE.flash_bytes and sha(path) == reference_hash, name


def ping(folder, name, address):
    proc = subprocess.run(['ping.exe', '-n', '3', '-w', '1000', address], capture_output=True, timeout=15)
    data = proc.stdout + proc.stderr
    (folder / (name + '.log')).write_bytes(data)
    return len(re.findall(rb'TTL=\d+', data, flags=re.I))


def reference_flash():
    reference = json.loads((ROOT / 'reports/goz-window-f767-reference.json').read_bytes())
    original_hash = reference['flashSha256']
    reference_folder = ROOT / reference['logs']
    for index in (1, 2):
        backup = reference_folder / f'flash-{index}.bin'
        assert backup.stat().st_size == NATIVE.flash_bytes and sha(backup) == original_hash
    return original_hash, reference['boardIPv4']


def main():
    source = WORK / 'probe/MainVarFixedHardware.mpas'
    units = [source.with_name(name + '.mpas') for name in ('FixedMainBlock', 'FixedMainAliases')]
    checks = make_probe(source, expected_offsets(), fixed=True, units=units)
    expected = (*checks.values(), MARKER)
    images = [build(source, units, profile, len(expected)) for profile in ('release', 'debug')]

    original_hash, board_ip = reference_flash()
    folder = WORK / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    folder.mkdir(parents=True)
    read_flash(folder, 'flash-before', original_hash)
    before_ping = ping(folder, 'ping-before', board_ip)
    final_dtcm = b'\xa5'*4 + struct.pack('<I', 0xC1102051) + bytes(WINDOW_END-WINDOW_START-4) + b'\xa5'*4
    device = run(images, folder, expected=expected, dtcm_guard_check=(WINDOW_START-4, final_dtcm))
    read_flash(folder, 'flash-after', original_hash)
    after_ping = ping(folder, 'ping-after', board_ip)
    assert sha(INPUT) == INPUT_SHA
    report = {'status': 'passed', 'board': 'NUCLEO-F767ZI', 'probeSerial': SERIAL,
              'deviceRegister': device, 'flashSha256BeforeAndAfter': original_hash,
              'codeAddress': RAM.flash_base, 'ramDataAddress': RAM.ram_base,
              'dtcmAddress': WINDOW_START, 'dtcmBytes': WINDOW_END-WINDOW_START,
              'logs': folder.relative_to(ROOT).as_posix(), 'inputs': {path.name: sha(path) for path in (source, *units)},
              'checksPerProfile': len(checks), 'pingRepliesBefore': before_ping, 'pingRepliesAfter': after_ping,
              'images': images}
    (ROOT / 'reports/f767-mainvar-hardware.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(f'{len(checks)} checks per profile, verified untouched Flash SHA-256, ping {before_ping}/{after_ping}', flush=True)


if __name__ == '__main__':
    main()

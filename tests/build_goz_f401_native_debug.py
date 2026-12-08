"""Rebuild the user's mikroPascal Debug command in an isolated work directory."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess

import apc
from compat.project import read_project
from compare_sizes import IDE, sha


ROOT = apc.ROOT
WORK = ROOT/'build/goz-f401-native-debug'
DEVICE = 'STM32F401RC'
FLAGS = ('-MSF', '-DBG', f'-p{DEVICE}', '-LHF', '-BIN', '-Y', '-DL', '-SSA', '-RA', '-O11111114', '-fo84')
LIBRARIES = ('__Lib_Math', '__Lib_MathDouble', '__Lib_Delays', '__Lib_System_4XX',
             '__Lib_GPIO_32F401x_Defs', '__Lib_GPIO_32F4x1', '__Lib_String', '__Lib_Conversions',
             '__Lib_Trigon', '__Lib_Button', '__Lib_I2C_32F4x1_123', '__Lib_UART_126')
ROUTINES = ('_ADXL34SottInit', '_ADXL34Realtime', '_Delay_1ms', '__Lib_System_4XX_InitialSetUpRCCRCC2')


def copy_checked(source, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, dest)
    checksum = sha(dest)
    assert checksum == sha(source)
    return checksum


def stage_compiler(local):
    files = [IDE/'mPARM.exe', *sorted(IDE.glob('*.dll')),
             *(IDE/'Defs'/f'{DEVICE}.{ext}' for ext in ('mpas', 'mlk', 'emcl'))]
    uses = IDE/'Uses'/'ST M4'
    # The explicitly named .emcl files import other installed units, e.g.
    # __RCC_typedef. Let mPARM resolve these inside the copied ST M4 library.
    files.extend(path for path in sorted(uses.iterdir()) if path.suffix.lower() in ('.mpas', '.emcl'))
    return {str(path.relative_to(IDE)): copy_checked(path, local/path.relative_to(IDE)) for path in files}


def listing_regions(listing, image, out, objdump):
    text = listing.read_text(encoding='cp1251')
    regions = {}
    for symbol in ROUTINES:
        start = text.index(f'\n{symbol}:')
        end = text.index('\n; end of ', start)
        instructions = re.findall(r'^0x([\dA-Fa-f]+)\s+0x([\dA-Fa-f]{4,8})\s', text[start:end], re.M)
        base = int(instructions[0][0], 16)
        data = bytearray()
        for address, word in instructions:
            assert int(address, 16) == base + len(data), (symbol, address)
            for index in range(0, len(word), 4):
                data.extend(struct.pack('<H', int(word[index:index+4], 16)))
        assert image[base:base+len(data)] == data, symbol
        command = [str(objdump), '-D', '-b', 'binary', '-m', 'arm', '-M', 'force-thumb',
                   f'--start-address={base}', f'--stop-address={base+len(data)}', str(out/'F401.bin')]
        path = out/f'{symbol}.objdump.txt'
        path.write_bytes(subprocess.check_output(command))
        regions[symbol] = {'address': base, 'bytes': len(data), 'sha256': sha(path),
                           'path': path.relative_to(ROOT).as_posix()}
    return regions


def build(archive, filenames, local, out, objdump, objcopy, references):
    out.mkdir()
    for filename in ['F401.cfg', *filenames]:
        copy_checked(archive/filename, out/filename)
    project = out/'F401.mppar'
    original = (archive/project.name).read_bytes()
    isolated, matches = re.subn(rb'(?m)^\[SEARCH_PATH\]\r?\n.*?(?=^\[)', b'[SEARCH_PATH]\r\nCount=0\r\n', original,
                               flags=re.S)
    assert matches == 1
    project.write_bytes(isolated)
    uses = local/'Uses'/'ST M4'
    search = [local/'Defs', uses, out]
    args = [str(local/'mPARM.exe'), *FLAGS, '-N'+str(project), *['-SP'+str(p)+'\\' for p in search],
            *[name+'.emcl' for name in LIBRARIES], *filenames]
    run = subprocess.run(args, cwd=out, capture_output=True, timeout=90)
    log = (run.stdout + run.stderr).decode('cp1251', errors='replace').replace('\x00', '')
    (out/'compiler.log').write_text(log, encoding='utf-8')
    if run.returncode or 'Project Linked Successfully' not in log:
        raise RuntimeError(log[-9000:])
    for opened in re.findall(r'^133\t[^\t]*\t([^\t\r\n]+)\tCompilation Started', log, re.M):
        path = Path(opened.strip())
        assert not path.is_absolute() or path.is_relative_to(local) or path.is_relative_to(out), path
    for filename in filenames:
        assert sha(out/filename) == sha(archive/filename)
    image = (out/'F401.bin').read_bytes()
    decoded_hex = out/'hex-roundtrip.bin'
    subprocess.run([str(objcopy), '-I', 'ihex', '-O', 'binary', str(out/'F401.hex'), str(decoded_hex)],
                   check=True, capture_output=True)
    assert decoded_hex.read_bytes() == image
    initial_sp, entry = struct.unpack_from('<II', image)
    assert 0x20000000 < initial_sp <= 0x20010000 and entry & 1 and (entry & ~1) < len(image)
    regions = listing_regions(out/'F401.lst', image, out, objdump)
    artifacts = {}
    for extension in ('bin', 'hex', 'dbg', 'lst', 'asm'):
        path = out/f'F401.{extension}'
        assert path.stat().st_size
        artifacts[extension] = {'path': path.relative_to(ROOT).as_posix(), 'sha256': sha(path),
                                'bytes': path.stat().st_size, 'matchesReferenceHash': sha(path) == references.get(path.name)}
    return {'artifacts': artifacts, 'regions': regions, 'derivedProjectSha256': sha(project),
            'compilerLogSha256': sha(out/'compiler.log'), 'hexMatchesBin': True, 'initialSp': initial_sp,
            'resetVector': entry, 'command': args}


def compare_adxl_table(image, listing):
    report_path = ROOT/'reports/goz-f401-adxl-init.json'
    if not report_path.is_file():
        return None
    arm_report = json.loads(report_path.read_bytes())
    release, = [item for item in arm_report['images'] if item['profile'] == 'release']
    arm_bin = ROOT/release['files']['bin']['path']
    arm_symbols = arm_bin.with_suffix('.symbols.txt')
    if not arm_bin.is_file() or not arm_symbols.is_file():
        return None
    assert sha(arm_bin) == release['files']['bin']['sha256']
    symbol = re.search(r'^([0-9a-f]+)\s+\w\s+\S*\$\$_CARPROG$', arm_symbols.read_text(), re.M | re.I)
    arm_address = int(symbol[1], 16)
    symbol = re.search(r'^0x([0-9a-f]+)\s+0x[0-9a-f]+\s+;uADXL345Soft_carProg\+0\s*$',
                       listing.read_text(encoding='cp1251'), re.M | re.I)
    native_address = int(symbol[1], 16)
    arm_offset = arm_address - 0x08000000
    data = image[native_address:native_address+475]
    assert len(data) == 475 and data == arm_bin.read_bytes()[arm_offset:arm_offset+475]
    return {'nativeAddress': native_address, 'armFlashAddress': arm_address, 'bytes': len(data),
            'nativeAndArmIdentical': True, 'armBinSha256': sha(arm_bin)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path, help='Original F401.mppar to copy read-only')
    args = parser.parse_args()
    project = args.project.resolve()
    cfg = read_project(project)
    filenames = cfg['files']
    assert project.name == 'F401.mppar' and cfg['target'] == DEVICE and cfg['clockHz'] == 84000000
    assert len(filenames) == 10 and all(Path(name).name == name and name.lower().endswith('.mpas') for name in filenames)
    assert not cfg['definesFiles']
    evidence = WORK/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    archive = evidence/'inputs'
    names = [project.name, 'F401.cfg', *filenames]
    snapshots = {name: copy_checked(project.parent/name, archive/name) for name in names}
    references = {path.name: sha(path) for ext in ('bin', 'hex', 'dbg', 'lst', 'asm')
                  if (path := project.with_suffix('.'+ext)).is_file()}
    gnu = Path(apc.backend().tools({'root': ROOT})['armGnuBin'])
    results = []
    compiler_inputs = None
    for index in (1, 2):
        compiler = evidence/f'compiler-{index}'
        staged = stage_compiler(compiler)
        if compiler_inputs is None:
            compiler_inputs = staged
        assert staged == compiler_inputs, 'Native compiler inputs changed between builds'
        out = evidence/(f'build-{index}')
        result = build(archive, filenames, compiler, out, gnu/'arm-none-eabi-objdump.exe',
                       gnu/'arm-none-eabi-objcopy.exe', references)
        results.append(result)
    assert results[0]['artifacts']['bin']['sha256'] == results[1]['artifacts']['bin']['sha256']
    first = results[0]['artifacts']
    data = (ROOT/first['bin']['path']).read_bytes()
    listing = ROOT/first['lst']['path']
    ref_listing = project.with_suffix('.lst')
    normalized_matches = None
    if ref_listing.is_file():
        def lines_without_timestamp(path):
            return [line for line in path.read_text(encoding='cp1251').splitlines() if not line.startswith('; Date/Time:')]
        normalized_matches = lines_without_timestamp(listing) == lines_without_timestamp(ref_listing)
    saved_readback = project.with_name('F401-read.bin')
    readback = None
    if saved_readback.is_file():
        references[saved_readback.name] = sha(saved_readback)
        readback = {'savedPath': str(saved_readback), 'sha256': references[saved_readback.name],
                    'matchesBuildPrefix': saved_readback.read_bytes().startswith(data)}
    assert all(sha(project.parent/name) == checksum for name, checksum in {**snapshots, **references}.items())
    report = {'status': 'passed', 'project': str(project), 'runPath': evidence.relative_to(ROOT).as_posix(),
              'flags': FLAGS, 'sourceHashes': snapshots, 'referenceHashes': references,
              'compilerInputs': compiler_inputs, 'scriptSha256': sha(Path(__file__)), 'runs': results,
              'listingMatchesReferenceIgnoringTimestamp': normalized_matches, 'savedFlashReadback': readback,
              'adxlCarProg': compare_adxl_table(data, listing), 'boardAccessed': False}
    (ROOT/'reports/goz-f401-native-debug.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print('Native Debug builds are byte-identical:', results[0]['artifacts']['bin'])


if __name__ == '__main__':
    main()

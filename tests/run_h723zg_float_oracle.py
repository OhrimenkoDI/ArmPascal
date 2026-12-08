"""Exercise the STM32H723ZG core profile before providing a board startup."""
import json
from pathlib import Path
import re
import struct
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import apc
import arm_emulator as emulator
from compat import armbuild
from compat.frontend import translate
from compat.rtl import ensure_compact_rtl, sha
from compat.targets import Target, select_fpu
from emulator_version import engine_info
from run_fpu_modes import EXPECTED, MARKER, PROGRAM, vfpv3_model


ROOT = apc.ROOT
WORK = ROOT / 'build/h723zg-oracle'
TARGET = Target(
    'STM32H723ZG', 'cortex-m7', 'ARMV7EM', 'STM32H723', 0x100000, 0x24000000, 0x20000, 163,
    'Unshared AXI SRAM1', hardware_fpu='VFPV3_D16',
    reserved_irqs=(42, 64, 65, 66, 67, 79, 91, 98, 99, 100, 101, 103, 104, 105, 106, 107,
                   108, 109, 114, 121, 123, 126, 143, 148, 151, 152),
)
COMPILER = ROOT / 'fpc-arm/source/compiler/ppcrossarm.exe'


def run_mode(source, name, request, profile, backend):
    fpu = select_fpu(TARGET, request, ())
    out = WORK / request / profile
    cfg = {
        'root': ROOT, 'name': name, 'source': source, 'output': out, 'compiler': COMPILER,
        'rtl': ensure_compact_rtl(backend, TARGET.arch, fpu), 'board': ROOT/'fpc-arm/board',
        'unitPaths': [ROOT/'compat/runtime'], 'target': TARGET.name, 'fpu': fpu,
    }
    with backend.project_lock(out), patch.object(armbuild, 'get_target', return_value=TARGET):
        result = armbuild.build(cfg, profile, backend)
    image = out / (name+'.bin')
    vectors = struct.unpack_from('<179I', image.read_bytes())
    assert vectors[0] == 0x24020000
    assert tuple(i for i, value in enumerate(vectors[16:]) if value == 0) == TARGET.reserved_irqs
    listing = out / (name+'.disasm.txt')
    asm = listing.read_text(encoding='ascii')
    fpu_asm = tuple(f'vmul.f{bits}' in asm for bits in (32, 64))
    fpu_calls = tuple(bool(re.search(rf'\bblx?\s+\w+\s+<float{bits}_mul>', asm)) for bits in (32, 64))
    hardware = request == 'auto'
    assert fpu_asm == (hardware, hardware)
    assert fpu_calls == (not hardware, not hardware)
    startup = asm.split('<_START>:', 1)[1].split('<_haltproc>:', 1)[0]
    assert ('e000ed88' in startup) == ('e000ef34' in startup) == hardware
    if hardware:
        assert re.search(r'\bdsb\b[^\n]*\n[^\n]*\bisb\b', startup)
    engine = vfpv3_model if hardware else emulator.Uc
    with patch.object(emulator, 'Uc', engine):
        values, stats = emulator.execute_target(out, name, len(EXPECTED), MARKER, TARGET)
    assert values == EXPECTED
    assert sha(image) == result['sha256']
    return {
        'fpu': fpu, 'values': values, 'flashBytes': result['flashBytes'],
        'staticRamBytes': result['staticRamBytes'], 'binSha256': result['sha256'],
        'disasmSha256': sha(listing), 'executedInstructions': stats['executedInstructions'],
        'executionModel': 'Unicorn Cortex-A7 VFPv3 instruction model' if hardware else 'Unicorn Cortex-M7',
    }


def main():
    directory = WORK / 'inputs'
    directory.mkdir(parents=True, exist_ok=True)
    source = directory / 'FpuModes.mpas'
    source.write_bytes(PROGRAM.replace('\n', '\r\n').encode('ascii'))
    code, mapping = translate(source.read_text(), str(source), target=TARGET.name)
    generated = directory / 'FpuModes.pas'
    generated.write_bytes(code.replace('\n', '\r\n').encode('ascii'))
    report = {
        'status': 'passed', 'cliEnabled': False, 'hardwareTested': False,
        'target': TARGET.report(), 'emulator': engine_info(), 'fpcSha256': sha(COMPILER),
        'sourceSha256': sha(source), 'generatedSha256': sha(generated), 'profiles': {},
    }
    backend = apc.backend()
    for request in ('auto', 'soft'):
        for profile in ('debug', 'release'):
            report['profiles'][request+'-'+profile] = run_mode(generated, mapping['unit'], request, profile, backend)
            print(f'{TARGET.name} {request}/{profile}: exact Real and Extended results', flush=True)
    path = ROOT / 'reports/h723zg-float-oracle.json'
    path.write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()

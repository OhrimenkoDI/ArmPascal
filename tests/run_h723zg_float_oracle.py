"""Verify STM32H723ZG builds through the normal source and project entry points."""
import json
from pathlib import Path
import re
import struct
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import apc
import arm_emulator as emulator
from compat.rtl import sha
from compat.targets import get_target
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from emulator_version import engine_info
from run_fpu_modes import EXPECTED, MARKER, PROGRAM, vfpv3_model


ROOT = apc.ROOT
WORK = ROOT / 'build/h723zg-oracle'
TARGET = get_target('STM32H723ZG')
COMPILER = ROOT / 'fpc-arm/source/compiler/ppcrossarm.exe'


def run_mode(source, project, request, profile):
    name = source.stem
    out = WORK / request / profile
    if profile == 'debug':
        result = apc.build(source, [], out, profile, target=TARGET.name, fpu=request)
    else:
        result = apc.build(project, [], out, profile, fpu=request)
        assert result['legacyProject']['device'] == TARGET.name
    assert result['fpu'] == ('VFPV3_D16' if request == 'auto' else 'SOFT')
    image = out / (name+'.bin')
    vectors = struct.unpack_from('<179I', image.read_bytes())
    assert vectors[-1] != 0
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
    assert re.search(r'\bstrd\b[\s\S]*?\bdsb\b', startup)
    assert ('e000ed88' in startup) == ('e000ef34' in startup) == hardware
    if hardware:
        assert re.search(r'\bdsb\b[^\n]*\n[^\n]*\bisb\b', startup)
    engine = vfpv3_model if hardware else emulator.Uc
    cursor = TARGET.ram_base

    def track_startup(arch, mode):
        cpu = engine(arch, mode)

        def observe(_, operation, address, width, value, __):
            nonlocal cursor
            if cursor < TARGET.stack_top:
                assert operation != UC_MEM_READ and address == cursor and width in (4, 8) and value == 0
                cursor += width

        set_model = cpu.ctl_set_cpu_model

        def select(model):
            set_model(model)
            cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, observe,
                         begin=TARGET.ram_base, end=TARGET.stack_top - 1)

        cpu.ctl_set_cpu_model = select
        return cpu

    with patch.object(emulator, 'Uc', track_startup):
        values, stats = emulator.execute_target(out, name, len(EXPECTED), MARKER, TARGET)
    assert cursor == TARGET.stack_top
    assert values == EXPECTED
    assert sha(image) == result['sha256']
    return {
        'fpu': result['fpu'], 'values': values, 'flashBytes': result['flashBytes'],
        'entryPoint': source.suffix if profile == 'debug' else project.suffix,
        'startupAxiZeroBytes': cursor - TARGET.ram_base,
        'staticRamBytes': result['staticRamBytes'], 'binSha256': result['sha256'],
        'disasmSha256': sha(listing), 'executedInstructions': stats['executedInstructions'],
        'executionModel': 'Unicorn Cortex-A7 VFPv3 instruction model' if hardware else 'Unicorn Cortex-M7',
    }


def main():
    directory = WORK / 'inputs'
    directory.mkdir(parents=True, exist_ok=True)
    source = directory / 'FpuModes.mpas'
    source.write_bytes(PROGRAM.replace('\n', '\r\n').encode('ascii'))
    project = directory / 'FpuModes.mppar'
    project.write_bytes(
        b'[DEVICE]\r\nName=STM32H723ZG\r\nClock=64000000\r\n[FILES]\r\nFile0=FpuModes.mpas\r\n'
    )
    report = {
        'status': 'passed', 'cliEnabled': True, 'hardwareTested': False,
        'target': TARGET.report(), 'emulator': engine_info(), 'fpcSha256': sha(COMPILER),
        'sourceSha256': sha(source), 'projectSha256': sha(project), 'profiles': {},
    }
    for request in ('auto', 'soft'):
        for profile in ('debug', 'release'):
            report['profiles'][request+'-'+profile] = run_mode(source, project, request, profile)
            print(f'{TARGET.name} {request}/{profile}: exact Real and Extended results', flush=True)
    path = ROOT / 'reports/h723zg-float-oracle.json'
    path.write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()

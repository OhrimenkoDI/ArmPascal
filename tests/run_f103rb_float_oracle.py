"""Verify the STM32F103RB project profile and compare software arithmetic with mPARM."""
import json
import re
import struct
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import apc
import compare_targets as native
from arm_emulator import execute_target
from compat.rtl import sha
from compat.targets import get_target
from emulator_version import engine_info
from run_fpu_modes import EXPECTED, MARKER, PROGRAM
from run_record_strings import native_values


ROOT = apc.ROOT
WORK = ROOT / 'build/f103rb-oracle'
TARGET = get_target('STM32F103RB')
FLAGS = ('ARM', 'ARM_M0', 'ARM_M3', 'ARM_M4', 'ARM_M7', 'HW_DEBUG', 'STM32',
         'STM32F0XX', 'STM32F1XX', 'STM32F4XX', 'STM32F7XX', 'STM32G0XX',
         'STM32H7XX', 'STM32F103', 'STM32F103RB', 'STM32F103XB')
DEFINED_FLAGS = {'ARM', 'ARM_M3', 'STM32', 'STM32F1XX', 'STM32F103RB'}
FLAG_MARKER = 0x600D0023


def write(source, code):
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(code.replace('\n', '\r\n').encode('ascii'))
    return source


def flags_probe(compiler):
    lines = ['program F103Flags;', f'var Results: array[0..{len(FLAGS)}] of DWord;', 'begin']
    for i, flag in enumerate(FLAGS):
        lines.append(f'{{$IFDEF {flag}}}Results[{i}]:=1;{{$ELSE}}Results[{i}]:=0;{{$ENDIF}}')
    lines.extend((f'Results[{len(FLAGS)}]:=0x{FLAG_MARKER:08X};', 'while true do;end.', ''))
    source = write(WORK / 'inputs/F103Flags.mpas', '\n'.join(lines))
    out, built = native.build_native(compiler, TARGET, source, [])
    values = native_values(out, built, TARGET, compiler, source.stem, len(FLAGS), FLAG_MARKER)
    defined = [flag for flag, value in zip(FLAGS, values, strict=True) if value == 1]
    assert set(defined) == DEFINED_FLAGS
    assert all(value in (0,1) for value in values)
    return {'defined': defined, 'binSha256': built['sha256'], 'sourceSha256': sha(source)}


def main():
    # Use exact binary fractions and comparisons for both compilers.
    program = (PROGRAM
               .replace('Results[0]:=Round(Product32*8.0);', 'if Product32=3.375 then Results[0]:=27;')
               .replace('Results[1]:=Round(Product64*8.0);', 'if Product64=0.75 then Results[1]:=6;')
               .replace('Results[2]:=Round(Large64+1.0);',
                        'Large64:=Large64+1.0;\n  if Large64-16777216.0=1.0 then Results[2]:=16777217;'))
    source = write(WORK / 'inputs/FpuModes.mpas', program)
    native.WORK = WORK / 'native'
    compiler = native.prepare_native(TARGET)
    native_out, built = native.build_native(compiler, TARGET, source, [])
    values = native_values(native_out, built, TARGET, compiler, source.stem, len(EXPECTED), MARKER)
    assert values == EXPECTED
    project_lines = ('[DEVICE]', 'Name=STM32F103RB', 'Clock=72000000',
                     '[FILES]', 'Count=1', 'File0=FpuModes.mpas', '')
    project = write(source.with_suffix('.mppar'), '\n'.join(project_lines))
    native_flags = flags_probe(compiler)
    report = {'status': 'passed', 'hardwareTested': False, 'cliEnabled': True,
              'target': TARGET.report(), 'linkerSelector': TARGET.linker_device,
              'projectSha256': sha(project), 'emulator': engine_info(),
              'sourceSha256': sha(source), 'fpcSha256': sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
              'native': {'binSha256': built['sha256'], 'inputs': built['inputHashes'],
                         'listingSha256': sha(native_out / 'FpuModes.lst'), 'values': values,
                         'flags': native_flags}, 'profiles': {}}

    for profile in ('debug', 'release'):
        out = WORK / profile
        result = apc.build(project, [], out, profile)
        assert result['target'] == TARGET.name and result['fpu'] == 'SOFT'
        flags = result['preprocessing']['predefinedFlags']
        assert set(flags) == {flag.lower() for flag in native_flags['defined']}
        image = out / 'FpuModes.bin'
        vectors = struct.unpack_from(f'<{TARGET.irqs+16}I', image.read_bytes())
        assert vectors[0] == 0x20005000 and vectors[16+42] != 0
        asm_path = out / 'FpuModes.disasm.txt'
        asm = asm_path.read_text(encoding='ascii')
        for bits in (32, 64):
            assert re.search(rf'\bblx?\s+\w+\s+<float{bits}_mul>', asm), (profile, bits)
        assert not re.search(r'\bvmul\.|\bvmov\.|\bvcvt\.|e000ed88|e000ef34', asm), profile
        actual, stats = execute_target(out, 'FpuModes', len(EXPECTED), MARKER, TARGET)
        assert actual == values, (profile, actual, values)
        assert sha(image) == result['sha256']
        report['profiles'][profile] = {
            'binSha256': result['sha256'], 'disasmSha256': sha(asm_path), 'values': actual,
            'flashBytes': result['flashBytes'], 'staticRamBytes': result['staticRamBytes'],
            'predefinedFlags': flags, 'stackTop': vectors[0], 'execution': stats,
        }
        print(f'{TARGET.name} {profile}: software Real and Extended match mPARM', flush=True)
    (ROOT / 'reports/f103rb-float-oracle.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()

"""Verify the candidate STM32F103RB core profile without enabling it in the CLI."""
from dataclasses import replace
import json
import re
from unittest.mock import patch

import apc
import compare_targets as native
from arm_emulator import execute_target
from compat import armbuild
from compat.frontend import translate
from compat.rtl import ensure_compact_rtl, sha
from compat.targets import Target
from emulator_version import engine_info
from run_fpu_modes import EXPECTED, MARKER, PROGRAM
from run_record_strings import native_values


ROOT = apc.ROOT
WORK = ROOT / 'build/f103rb-oracle'
TARGET = Target('STM32F103RB', 'cortex-m3', 'ARMV7M', 'STM32F10X_MD',
                0x20000, 0x20000000, 0x5000, 43, 'SRAM')
LINKER = replace(TARGET, name='STM32F103XB')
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
    report = {'status': 'passed', 'hardwareTested': False, 'cliEnabled': False,
              'target': TARGET.report(), 'linkerSelector': LINKER.name, 'emulator': engine_info(),
              'sourceSha256': sha(source), 'fpcSha256': sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
              'native': {'binSha256': built['sha256'], 'inputs': built['inputHashes'],
                         'listingSha256': sha(native_out / 'FpuModes.lst'), 'values': values,
                         'flags': flags_probe(compiler)}, 'profiles': {}}

    generated, mapping = translate(source.read_text(), str(source), target=TARGET.name)
    code = write(WORK / 'generated/FpuModes.pas', generated)
    backend = apc.backend()
    rtl = ensure_compact_rtl(backend, TARGET.arch)
    for profile in ('debug', 'release'):
        out = WORK / profile
        cfg = {'root': ROOT, 'name': mapping['unit'], 'source': code,
               'output': out, 'compiler': ROOT/'fpc-arm/source/compiler/ppcrossarm.exe',
               'rtl': rtl, 'board': ROOT/'fpc-arm/board', 'unitPaths': [ROOT/'compat/runtime'],
               'target': LINKER.name}
        with backend.project_lock(out), patch.object(armbuild, 'get_target', return_value=LINKER):
            result = armbuild.build(cfg, profile, backend)
        asm_path = out / 'FpuModes.disasm.txt'
        asm = asm_path.read_text(encoding='ascii')
        for bits in (32, 64):
            assert re.search(rf'\bblx?\s+\w+\s+<float{bits}_mul>', asm), (profile, bits)
        assert not re.search(r'\bvmul\.|\bvmov\.|\bvcvt\.|e000ed88|e000ef34', asm), profile
        actual, stats = execute_target(out, 'FpuModes', len(EXPECTED), MARKER, TARGET)
        assert actual == values, (profile, actual, values)
        assert sha(out / 'FpuModes.bin') == result['sha256']
        report['profiles'][profile] = {
            'binSha256': result['sha256'], 'disasmSha256': sha(asm_path), 'values': actual,
            'flashBytes': result['flashBytes'], 'staticRamBytes': result['staticRamBytes'], 'execution': stats,
        }
        print(f'{TARGET.name} {profile}: software Real and Extended match mPARM', flush=True)
    (ROOT / 'reports/f103rb-float-oracle.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()

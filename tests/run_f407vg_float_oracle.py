"""Verify runtime FP32/FP64 for STM32F405RG and the STM32F407VG core candidate."""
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
from compat.targets import Target, select_fpu
from emulator_version import engine_info
from run_fpu_modes import EXPECTED, MARKER
from run_record_strings import native_values


ROOT = apc.ROOT
WORK = ROOT / 'build/f407vg-oracle'
TARGET = Target('STM32F407VG', 'cortex-m4', 'ARMV7EM', 'STM32F407XX',
                0x100000, 0x20000000, 0x20000, 82, 'SRAM1 + SRAM2', hardware_fpu='FPV4_S16')
SOURCE = """program FpuModes;
var Left32, Right32, Product32: Real;
    Left64, Right64, Product64, Large64: Extended;
    Results: array[0..3] of DWord;

procedure Compute;
begin
  Product32 := Left32 * Right32;
  Product64 := Left64 * Right64;
  Large64 := Large64 + 1.0;
end;

begin
  Left32 := 1.5;
  Right32 := 2.25;
  Left64 := 6.0;
  Right64 := 0.125;
  Large64 := 16777216.0;
  Compute;
  if Product32=3.375 then Results[0]:=27;
  if Product64=0.75 then Results[1]:=6;
  if Large64-16777216.0=1.0 then Results[2]:=16777217;
  if (SizeOf(Product32)=4) and (SizeOf(Product64)=8) then Results[3]:=0x600D00F1;
  while true do;
end.
"""


def write(source, code):
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(code.replace('\n', '\r\n').encode('ascii'))
    return source


def mparm_probe(source, target):
    compiler = native.prepare_native(target)
    out, built = native.build_native(compiler, target, source, [])
    values = native_values(out, built, target, compiler, source.stem, len(EXPECTED), MARKER)
    assert values == EXPECTED, (target.name, values)
    path = out / 'FpuModes.lst'
    listing = path.read_text(encoding='cp1251')
    assert re.search(r'\bVMUL\.F32\b', listing), target.name
    assert re.search(r'\bBL\s+__Mul_DP\+0\b', listing), target.name
    assert 'VMUL.F64' not in listing, target.name
    print(f'{target.name} mPARM: VMUL.F32 and __Mul_DP', flush=True)
    return {'binSha256': built['sha256'], 'listingSha256': sha(path),
            'inputs': built['inputHashes'], 'values': values}


def main():
    source = write(WORK / 'inputs/FpuModes.mpas', SOURCE)
    native.WORK = WORK / 'native'
    report = {'status': 'passed', 'hardwareTested': False, 'cliEnabled': False,
              'target': TARGET.report(), 'emulator': engine_info(), 'sourceSha256': sha(source),
              'fpcSha256': sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
              'native': {}, 'armPascal': {}}
    for target in (TARGET, replace(TARGET, name='STM32F405RG')):
        report['native'][target.name] = mparm_probe(source, target)

    translated, mapping = translate(source.read_text(), str(source), target=TARGET.name)
    generated = write(WORK / 'generated/FpuModes.pas', translated)
    backend = apc.backend()
    for request in ('auto', 'soft'):
        fpu = select_fpu(TARGET, request, ())
        assert fpu == ('FPV4_S16' if request == 'auto' else 'SOFT')
        rtl = ensure_compact_rtl(backend, TARGET.arch, fpu)
        for profile in ('debug', 'release'):
            out = WORK / request / profile
            cfg = {'root': ROOT, 'name': mapping['unit'], 'source': generated,
                   'output': out, 'compiler': ROOT/'fpc-arm/source/compiler/ppcrossarm.exe',
                   'rtl': rtl, 'board': ROOT/'fpc-arm/board', 'unitPaths': [ROOT/'compat/runtime'],
                   'target': TARGET.name, 'fpu': fpu}
            with backend.project_lock(out), patch.object(armbuild, 'get_target', return_value=TARGET):
                result = armbuild.build(cfg, profile, backend)
            path = out / 'FpuModes.disasm.txt'
            asm = path.read_text(encoding='ascii')
            hardware = request == 'auto'
            assert ('vmul.f32' in asm) == hardware
            assert ('e000ed88' in asm and 'e000ef34' in asm) == hardware
            assert re.search(r'\bblx?\s+\w+\s+<float64_mul>', asm) and 'vmul.f64' not in asm
            assert bool(re.search(r'\bblx?\s+\w+\s+<float32_mul>', asm)) == (not hardware)
            actual, stats = execute_target(out, 'FpuModes', len(EXPECTED), MARKER, TARGET)
            assert actual == EXPECTED, (request, profile, actual)
            assert sha(out / 'FpuModes.bin') == result['sha256']
            report['armPascal'][request+'-'+profile] = {
                'binSha256': result['sha256'], 'disasmSha256': sha(path), 'values': actual,
                'fpu': fpu, 'flashBytes': result['flashBytes'], 'staticRamBytes': result['staticRamBytes'],
                'execution': stats}
            print(f'{TARGET.name} {request}/{profile}: runtime values match mPARM', flush=True)
    try:
        select_fpu(TARGET, 'auto', [{'mode': 'VFPV3_D16', 'path': source.name, 'line': 1, 'column': 1}])
    except ValueError as exc:
        assert 'TARGET003' in str(exc)
    else:
        raise AssertionError('STM32F407VG accepted hardware double precision')
    (ROOT / 'reports/f407vg-float-oracle.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()

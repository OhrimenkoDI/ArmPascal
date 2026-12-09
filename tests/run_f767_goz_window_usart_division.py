"""Compare HAL USART divisor calculations with native mPARM."""

import argparse
import json
from pathlib import Path
import re
from unittest.mock import patch

import apc
from arm_emulator import execute_target
import compare_targets as native
from compat.corpus import sha, verify_snapshot
from compat.fixes import prepare_fixed_sources
from compat.goz_window_usart_division import FIX
from compat.project import read_source
from compat.targets import get_target
from run_record_strings import native_values


WORK = Path(__file__).resolve().parents[1] / 'build/f767-window-usart-division'
PROJECT = WORK.parents[1] / 'legacy-snapshots/autonomy-20261206/GOZ-Window'
HAL = PROJECT / 'Ethernet/HAL_STM32F7xx.mpas'
TARGET = get_target('STM32F767ZI')
MARKER = 0x600D00BD
BAUDS = (1, 2, 300, 2400, 9600, 19200, 50001, 50481, 57600, 115200, 230400, 460800, 921600,
         2000000, 3000000, 5250000, 1000000000, 0x20000000, 0x3FFFFFFF, 0x40000000,
         0x7FFFFFFF, 0x80000000, 0xFFFFFFFF, 0)
CASES = [(apb,baud,sampling) for apb in (42000000,84000000) for baud in BAUDS for sampling in (8,16)]


def statements(source, native_code):
    start = source.index('Procedure USART_Init (')
    first = source.index('Case (Reg and USART_CR1_OVER8)',start)
    end = source.index('  pReg := USART_Base + 0x08; // BRR',first)
    block = source[first:end].strip()
    assert block.count('/') == (9 if native_code else 4)
    return block


def probe_input(out, native_code=True):
    text, _ = read_source(HAL)
    if not native_code:
        (text,), _, _ = prepare_fixed_sources([HAL], [text], [FIX])
    block = statements(text, native_code)
    block = '\n'.join(line.split('//')[0].rstrip() for line in block.splitlines())
    procedure = f'''procedure Measure(apbClock, Baud: DWord; Sampling: Byte; Slot: Word);
var Reg, TmpReg, IntDiv, FraDiv: DWord;
    USART_Type:TUSART_InitTypeDef;
begin
  USART_Type.USART_BaudRate := Baud;
  Reg := 0;
  if Sampling=8 then Reg := USART_CR1_OVER8;
  {block}
  Results[Slot] := IntDiv;
  Results[Slot+1] := FraDiv;
  Results[Slot+2] := TmpReg;
end;
'''
    main = ['program HALUSARTDivisionProbe;',
            'const USART_CR1_OVER8:Word=0x8000;',
            'type TUSART_InitTypeDef=record USART_BaudRate:DWord; end;',
            f'var Results:array[0..{len(CASES)*3}] of DWord;', procedure, 'begin']
    for i, (apb,baud,sampling) in enumerate(CASES):
        main.append(f'  Measure({apb}, ${baud:08X}, {sampling}, {i*3});')
    main.extend((f'  Results[{len(CASES)*3}] := ${MARKER:08X};', '  while true do;', 'end.', ''))
    path = out / 'HALUSARTDivisionProbe.mpas'
    path.parent.mkdir(parents=True, exist_ok=True)
    data = '\r\n'.join(main).encode('ascii')
    if path.exists():
        assert path.read_bytes() == data, path
    else:
        path.write_bytes(data)
    return path


def divide(left, right):
    right &= 0xFFFFFFFF
    return left//right if right else 0


def expected(apb, baud, sampling):
    whole = divide(25*apb, baud*(2 if sampling==8 else 4))
    mantissa = whole//100
    remainder = whole-100*mantissa
    fraction = ((remainder*sampling+50)//100) & (sampling-1)
    return (whole,remainder,(mantissa<<4)|fraction)


def run_native(entry):
    with patch.object(native, 'WORK', WORK / 'native'):
        compiler = native.prepare_native(TARGET)
        out, result = native.build_native(compiler, TARGET, entry, [], options=('-SSA','-O11111114'))
    values = native_values(out, result, TARGET, compiler, entry.stem, len(CASES)*3, MARKER)
    listing = out / (entry.stem + '.lst')
    assembly = listing.read_text(encoding='cp1251')
    start = assembly.index('_Measure:')
    end = assembly.index('; end of _Measure',start)
    mnemonics = re.findall(r'\b(?:UDIV|SDIV|VDIV\.F32|VCVT\.\w+\.\w+)\b', assembly[start:end])
    return {'values': values, 'binSha256': result['sha256'], 'listingSha256': sha(listing),
            'divisionMnemonics': mnemonics}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native-only', action='store_true')
    args = parser.parse_args()
    snapshot = verify_snapshot(PROJECT)
    entry = probe_input(WORK / 'inputs/native-boundaries')
    observed = run_native(entry)
    want = [value for case in CASES for value in expected(*case)]
    differences = [(case, observed['values'][3*i:3*i+3], want[3*i:3*i+3])
                   for i,case in enumerate(CASES) if observed['values'][3*i:3*i+3] != want[3*i:3*i+3]]
    report = {'sourceSha256': sha(HAL), 'inputSha256': sha(entry), 'cases': CASES,
              'mPARM': observed, 'oracleDifferences': differences, 'hardwareTested': False}
    assert observed['divisionMnemonics'] == ['UDIV']*5, observed['divisionMnemonics']
    assert not differences,differences
    print(len(CASES), 'native cases', observed['divisionMnemonics'])
    if not args.native_only:
        arm_input = probe_input(WORK / 'inputs/arm-boundaries', native_code=False)
        report['armInputSha256'] = sha(arm_input)
        report['profiles'] = {}
        for profile in ('debug', 'release'):
            out = WORK / profile
            result = apc.build(arm_input, [], out, profile, target=TARGET.name)
            actual, _ = execute_target(out, arm_input.stem, len(want), MARKER, TARGET)
            assert actual == want, (profile, next((i,a,b) for i,(a,b) in enumerate(zip(actual,want)) if a!=b))
            disassembly = out / (arm_input.stem + '.disasm.txt')
            instructions = re.findall(r'\b(?:udiv|sdiv|vdiv)\b', disassembly.read_text())
            assert instructions == ['udiv']*5, (profile, instructions)
            report['profiles'][profile] = {'values':actual, 'binSha256':result['sha256'],
                                           'disasmSha256':sha(disassembly), 'divisionMnemonics':instructions}
    assert snapshot == verify_snapshot(PROJECT)
    output = 'native.json' if args.native_only else 'results.json'
    (WORK / output).write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()

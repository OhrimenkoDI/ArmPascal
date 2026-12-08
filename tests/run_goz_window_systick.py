"""Execute the original GOZ-Window uTiming against a non-ticking SysTick model."""
import argparse
import json
import re
import subprocess
from dataclasses import replace
from unittest.mock import patch

import apc
from compat import libraries
from compat.project import read_source
from compat.targets import get_target
from run_f767_mainvar_layout import INPUT, INPUT_SHA
from run_systick import prepare, observe, write, sha, CTRL, LOAD, VAL


ROOT = apc.ROOT
WORK = ROOT / 'build/goz-window-systick'
TIMING = INPUT.parents[1] / 'Timer/uTiming.mpas'
TIMING_SHA = '60c007dd10abe6875056b1da9a85b9cc7a2352b86ad3496f00095310c1010f7f'
TARGET = get_target('STM32F767ZI')
PROBE = """program SysTickProbe;
uses uTiming, uMainVar;
var Results: array[0..8] of DWord;
    Mode, InputValue: DWord;
procedure RunProbe;
begin
  MainVar.MinDelay := 0xFFFFFFFF;
  MainVar.MaxDelay := 0;
  HiTimer := Byte(InputValue);
  case Mode of
    0: InitMainTimer;
    1: SetTimer;
    2: Set_System_Tick;
    11: GetTimer;
  end;
  Results[0] := HiTimer;
  Results[1] := dtimer;
  Results[2] := MainVar.MinDelay;
  Results[3] := MainVar.MaxDelay;
  Results[4] := STK_CTRL;
  Results[5] := STK_CTRL;
  Results[6] := STK_LOAD;
  Results[7] := STK_VAL;
  Results[8] := 0x600D0087;
end;
begin
  RunProbe;
  while true do;
end.
"""


def oracle(mode, control, high, current):
    registers = {CTRL: control, LOAD: 0x654321, VAL: current}
    accesses = []

    def read(address):
        value = registers[address]
        accesses.append(('read', address, 4, value))
        if address == CTRL:
            registers[CTRL] &= 7
        return value

    def write_register(address, value):
        accesses.append(('write', address, 4, value))
        registers[address] = value if address != VAL else 0
        if address == VAL:
            registers[CTRL] &= 7

    def set_bit(index, value):
        word = read(CTRL)
        mask = 1 << index
        write_register(CTRL, ((word & 7) & ~mask) | (value << index))

    dtimer, minimum, maximum = 0, 0xFFFFFFFF, 0
    if mode == 0:
        set_bit(0, 0)
        set_bit(1, 0)
        high = 0
        write_register(VAL, 0xFFFFFF)
        set_bit(0, 1)
        set_bit(1, 1)
    elif mode == 1:
        high = 0
        write_register(VAL, 0xFFFFFF)
    elif mode == 2:
        write_register(LOAD, 0xFFFFFF)
        write_register(VAL, 0)
        for index in (0, 1, 2):
            set_bit(index, 1)
    elif mode == 11:
        dtimer = (high << 24) | ((-read(VAL)) & 0xFFFFFF)
        minimum = maximum = dtimer
    else:
        raise AssertionError(mode)
    values = [high, dtimer, minimum, maximum, read(CTRL), read(CTRL), read(LOAD), read(VAL)]
    return values, accesses



def mainvar_fixture(path):
    raw = read_source(INPUT)[0].replace('\r\n', '\n')
    start = raw.index('const\n')
    end = raw.index('\nvar\n', raw.index('  tMainVar = record'))
    types = '\n'.join(line.partition('//')[0].rstrip() for line in raw[start:end].splitlines())
    return write(path,
                    'unit uMainVar;\n' + types + '\nvar MainVar:tMainVar; absolute 0x2000F000;\nimplementation\nend.\n')

def compare_f401():
    commit = 'd026a59'
    probe, units = prepare('program')
    work = WORK / 'f401-regression'
    source = work / 'baseline/MikroSysTickF401.pas'
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(subprocess.check_output(
        ['git', 'show', commit+':libraries/stm32/MikroSysTickF401.pas'], cwd=ROOT))
    resolve = libraries.resolve_libraries

    def old_unit(*args, **kwargs):
        return tuple(replace(lib, source=source) if lib.id == 'systick-f401' else lib
                     for lib in resolve(*args, **kwargs))

    rows = []
    for name in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
        for profile in ('debug', 'release'):
            out = work / name / profile
            previous = work / name / (profile + '-baseline')
            with patch.object(libraries, 'resolve_libraries', old_unit):
                old = apc.build(probe, units, previous, profile, target=name, libraries=['systick-f401'])
            result = apc.build(probe, units, out, profile, target=name, libraries=['systick-f401'])
            assert old['sha256'] == result['sha256'] == sha(out / 'SysTickProbe.bin'), (name, profile)
            cases = ((0, 0x10007), (1, 0x10000), (2, 0), (9, 7), (10, 0x10007))
            for mode, initial in cases:
                observe(out, get_target(name), mode, initial)
            rows.append({'target': name, 'profile': profile, 'binSha256': result['sha256'],
                         'scenarios': len(cases)})
            print(f'{name} {profile}: five SysTick paths, unchanged BIN', flush=True)
    return {'baselineCommit': commit, 'baselineUnitSha256': sha(source), 'profiles': rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--f401-regression', action='store_true')
    args = parser.parse_args()
    assert sha(INPUT) == INPUT_SHA and sha(TIMING) == TIMING_SHA
    source = write(WORK / 'inputs/SysTickProbe.mpas', PROBE)
    mainvar = mainvar_fixture(WORK / 'inputs/uMainVar.mpas')
    report = {'status': 'passed', 'hardwareTested': False,
              'timingSourceSha256': TIMING_SHA, 'mainVarSourceSha256': INPUT_SHA,
              'probeSha256': sha(source), 'mainVarFixtureSha256': sha(mainvar), 'profiles': {}}
    for profile in ('debug', 'release'):
        for fpu in ('auto', 'soft'):
            out = WORK / profile / fpu
            result = apc.build(source, [mainvar, TIMING], out, profile, target=TARGET.name,
                               libraries=['systick-f767'], fpu=fpu)
            elf_dump = out / 'SysTickProbe.disasm.txt'
            listing = elf_dump.read_text(encoding='ascii')
            _, label, code = listing.partition('<UTIMING_'+chr(36)*2+'_GETTIMER>:')
            assert label, 'GetTimer machine code not found'
            body = code.split('\n\n',1)[0]
            assert re.search(r'\bldrb\b[^\n]*\n[^\n]*\bbl\b[^\n]*APCSYSTICKREADELAPSED', body, re.I)
            assert any(binding['vectorIndex']==15 for binding in result['interruptBindings'])
            assert sha(out / 'SysTickProbe.bin') == result['sha256']
            scenarios = [(mode, 55, 0x123456) for mode in (0, 1, 2)]
            if fpu == 'soft':
                # The hardware image reaches an unsupported FP operation in
                # MidDelay under this Cortex-M7 emulator. Its instruction
                # ordering above and startup paths are still independently checked.
                scenarios.extend((11, hi, val) for hi in (0, 0x80, 0xFF)
                                 for val in (0, 1, 0x123456, 0xFFFFFF))
            count = 0
            for mode, high, current in scenarios:
                for initial in (0, 7, 0x10000, 0x10007):
                    row = observe(out, TARGET, mode, initial, input_value=high, read_count=8,
                                  initial_current=current, oracle=lambda m, c: oracle(m, c, high, current))
                    assert len(row['values']) == 8
                    count += 1
            report['profiles'][profile+'-'+fpu] = {'binSha256': result['sha256'],
                'disasmSha256': sha(elf_dump), 'fpu': result['fpu'], 'scenarios': count}
            print(f'{TARGET.name} {profile}/{fpu}: {count} SysTick scenarios passed', flush=True)
    if args.f401_regression:
        report['f401Regression'] = compare_f401()
    (ROOT / 'reports/goz-window-systick.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()

"""Verify that declared absolute volatile SFR references survive Thumb optimization."""

from datetime import datetime, timezone
import json
from pathlib import Path

import apc
from compat.frontend import CompatibilityError, translate
from compat.project_scope import SourceScope
from compat.targets import TARGETS
from emulator_version import engine_info
import run_dma_config as config
from run_systick_legacy import sha


ROOT = apc.ROOT
WORK = ROOT/'build/absolute-sfr-f401'
PROBE = 'AbsoluteSfrProbe'
CR1, BYTE_PROBE, WORD_PROBE = 0x40000400, 0x40000404, 0x40000408


def rejection_checks():
    cases = [
        ('ram', 'dword; absolute $20000400; volatile; sfr;', 'STM32F401RC', 'outside the supported'),
        ('misaligned', 'word; absolute $40000401; volatile; sfr;', 'STM32F401RC', 'misaligned'),
        ('unsupported-type', 'longint; absolute $40000400; volatile; sfr;', 'STM32F401RC', 'Byte, Word or DWord'),
        ('other-target', 'dword; absolute $40000400; volatile; sfr;', 'STM32G030F6', 'requires an STM32F401'),
        ('address-expression', 'dword; absolute Unknown; volatile; sfr;', 'STM32F401RC', 'literal MMIO address'),
        ('ordinary-absolute', 'dword; absolute $40000400;', 'STM32F401RC', 'Fixed-address placement'),
    ]
    source = ('unit Regs; var Saved: DWord; absolute $2000F000; '
              'Mmio: TRegisters; absolute ETH; volatile; sfr; far; Ordinary: Word; implementation end.')
    exports = SourceScope(source, 'Regs.mpas', 'unit').exports()
    assert [entry.token.text for entry in exports] == ['Saved', 'Mmio', 'Ordinary']
    diagnostics = {}
    for label, declaration, target, expected in cases:
        source = f'program BadSFR; var Reg: {declaration} begin end.'
        try:
            translate(source, target=target)
        except CompatibilityError as error:
            assert expected in str(error), error
            diagnostics[label] = str(error)
        else:
            raise AssertionError(f'Unsupported SFR declaration accepted: {label}')
    fixed_bit = 'program BadSFR; var Reg: dword; absolute $40000400; volatile; sfr; begin Reg.b0 := 1; end.'
    try:
        translate(fixed_bit, target='STM32F401RC')
    except CompatibilityError as error:
        assert error.code == 'MP022' and 'peripheral register access rule' in str(error), error
        diagnostics['sfr-bit-is-not-ram'] = str(error)
    else:
        raise AssertionError('A fixed-address SFR bit was accepted as an ordinary RAM bit')
    return diagnostics


def main():
    block = config.write(WORK/'inputs'/'Regs.mpas', '''unit Regs;
var
  TIM3_CR1 : dword; absolute 0x40000400; volatile; sfr;
  Probe8 : byte; absolute $40000404; volatile; sfr;
  Probe16 : word; absolute $40000408; volatile; sfr;
implementation
end.
''')
    source = config.write(WORK/'inputs'/f'{PROBE}.mpas', f'''program {PROBE};
uses Regs;
var Results: array[0..6] of DWord;
procedure UseLocal;
var TIM3_CR1: DWord;
begin
  TIM3_CR1 := 123;
  Results[5] := TIM3_CR1;
end;
begin
  TIM3_CR1:=0x10;
  TIM3_CR1:=0x10;
  Results[0]:=Regs.TIM3_CR1;
  Results[1]:=TIM3_CR1;
  Probe8:=$A5;
  Results[2]:=Probe8;
  Probe16:=$ABCD;
  Results[3]:=Probe16;
  while (TIM3_CR1 and 1)=0 do nop;
  Results[4]:=TIM3_CR1;
  UseLocal();
  Results[6]:=$600D0099; while true do;
end.
''')
    events = [('write', CR1, 4, 0x10), ('write', CR1, 4, 0x10),
              ('read', CR1, 4, 0xFFAB0040), ('read', CR1, 4, 0xABC01280),
              ('write', BYTE_PROBE, 1, 0xA5), ('read', BYTE_PROBE, 1, 0x81),
              ('write', WORD_PROBE, 2, 0xABCD), ('read', WORD_PROBE, 2, 0xFEDC),
              ('read', CR1, 4, 0x10), ('read', CR1, 4, 0x12), ('read', CR1, 4, 0x13),
              ('read', CR1, 4, 0x5)]
    expected = [0xFFAB0040, 0xABC01280, 0x81, 0xFEDC, 5, 123]
    tracked = [Path(__file__), ROOT/'compat/absolute_sfr.py', ROOT/'compat/frontend.py', ROOT/'compat/sbits.py',
               ROOT/'compat/project_scope.py',
               ROOT/'fpc-arm/source/compiler/ncgld.pas']
    report = {'status': 'passed', 'createdUtc': datetime.now(timezone.utc).isoformat(),
              'emulator': engine_info(), 'hardwareAccessed': False,
              'compilerSha256': sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
              'sourceHashes': {str(p.relative_to(ROOT)): sha(p) for p in tracked},
              'inputs': {path.name: sha(path) for path in (source, block)}, 'trace': events,
              'rejections': rejection_checks(), 'images': []}
    for target in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
        for profile in ('debug', 'release'):
            out = WORK/target/profile
            built = apc.build(source, [block], out, profile, target=target, legacy_cli_scope=True)
            values, execution = config.observe(out, TARGETS[target], events, image_name=PROBE, result_count=6)
            assert values == expected, values
            compiled = (out/'generated/Regs.pas').read_text(encoding='ascii')
            assert 'System.LongWord absolute $40000400;' in compiled
            assert 'System.Byte absolute $40000404;' in compiled
            assert 'System.Word absolute $40000408;' in compiled
            report['images'].append({'target': target, 'profile': profile, 'binSha256': built['sha256'],
                                     'disasmSha256': sha(out/f'{PROBE}.disasm.txt'), 'values': values,
                                     'execution': execution})
    (ROOT/'reports/absolute-sfr-f401.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print(len(report['images']), 'absolute SFR Thumb images passed with exact MMIO trace')


if __name__ == '__main__':
    main()

"""Verify equivalent legacy unit headers against both ARM compilers."""
from datetime import datetime, timezone
import json
from pathlib import Path
from unittest.mock import patch

import apc
from compat.frontend import tokenize
from compat.targets import TARGETS
from compat.unit_headers import match_unit_formal_names
import compare_targets as native
from emulator_version import engine_info
import run_dma_config as config
import run_record_layout as layout
import run_record_strings as native_execution
import run_serial_reads as serial
from run_systick_legacy import sha


ROOT = apc.ROOT
WORK = ROOT/'build/unit-header-match'
NAME = 'UnitHeaderProbe'
LIBS = [config.LIBRARY, 'dma-buffers-f401', 'uart1-f401', 'timer-input-f401', 'dma1-flags-f401',
        'tim3-pins-f401', 'tim3-registers-f401', 'dma1-config-f401', 'dma1-buffers-f401', 'dma1-start-f401']
UNIT = '''unit HeaderValues;
procedure Combine(W1,W2:Word;var OutValue:DWord);
function Depth(PublicValue:Word):DWord;
implementation
procedure Combine(Left,Right:Word;var Saved:DWord);
begin
  Saved:=Left*100+Right;
end;
function Depth(varW:Word):DWord;
begin
  Result:=varW+120;
end;
end.
'''
PROGRAM = f'''program {NAME};
uses HeaderValues;
var FinalValue:DWord; Results:array[0..2] of DWord;
begin
  Combine(14,32,FinalValue);
  Results[0]:=FinalValue;
  Results[1]:=Depth(25);
  Results[2]:=$600D0099; while true do;
end.
'''


def significant(source):
    return [t for t in tokenize(source) if t.kind not in ('comment', 'space')]


def negative(report):
    # Type or passing-mode drift must stay visible to the compiler.
    for label, unit in [('different-type', UNIT.replace('Left,Right:Word', 'Left,Right:Byte')),
                        ('different-mode', UNIT.replace('var Saved:DWord', 'Saved:DWord')),
                        ('default-argument', UNIT.replace('PublicValue:Word', 'PublicValue:Word = 10'))]:
        edits = match_unit_formal_names(significant(unit), 'HeaderValues.mpas')
        assert len(edits) == (3 if label == 'default-argument' else 1)
        expected = 'OutValue' if label == 'default-argument' else 'PublicValue'
        assert any(unit[start:end] == expected for start, end, _ in edits)
        report['negative'].append({'case': label, 'unmatchedHeaderPreserved': True})


def main():
    unit = config.write(WORK/'inputs'/'HeaderValues.mpas', UNIT)
    source = config.write(WORK/'inputs'/(NAME+'.mpas'), PROGRAM)
    tracked = [Path(__file__), ROOT/'tests/run_serial_reads.py', ROOT/'apc.py', *(ROOT/'compat').glob('*.py')]
    report = {'status': 'running', 'createdUtc': datetime.now(timezone.utc).isoformat(), 'hardwareAccessed': False,
              'compilerSha256': sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'), 'emulator': engine_info(),
              'inputHashes': {p.relative_to(ROOT).as_posix(): sha(p) for p in (unit, source)},
              'sourceHashes': {p.relative_to(ROOT).as_posix(): sha(p) for p in tracked}, 'images': [], 'negative': []}
    try:
        edits = match_unit_formal_names(significant(UNIT), str(unit))
        assert {(UNIT[start:end], name) for start, end, name in edits} == {
            ('W1', 'Left'), ('W2', 'Right'), ('OutValue', 'Saved'), ('PublicValue', 'varW')}
        target = TARGETS['STM32F401RC']
        native.WORK = WORK/'native'
        compiler = native.prepare_native(target)
        out, built = native.build_native(compiler, target, source, [unit])
        values = native_execution.native_values(out, built, target, compiler, NAME, 2, config.MARKER)
        assert values == [1432, 145], values
        report['native'] = {'compilerSha256': sha(compiler/'mPARM.exe'), 'command': built['command'], 'values': values,
                            'binSha256': sha(out/(NAME+'.bin')), 'listingSha256': sha(out/(NAME+'.lst'))}
        for name in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
            for profile in ('debug', 'release'):
                out = WORK/name/profile
                build = apc.build(source, [unit], out, profile, target=name)
                generated = (out/'generated/HeaderValues.pas').read_text(encoding='ascii')
                assert generated.count('procedure Combine(Left,Right:Word;var Saved:DWord);') == 2
                assert generated.count('function Depth(varW:Word):DWord;') == 2
                actual, execution = layout.observe(out, NAME, 2, config.MARKER, TARGETS[name])
                assert actual == values
                report['images'].append({'target': name, 'profile': profile, 'values': actual, 'execution': execution,
                                         'imageSha256': build['sha256'], 'disasmSha256': sha(out/(NAME+'.disasm.txt'))})
        negative(report)
        with patch.object(serial, 'WORK', WORK/'project-attempt'):
            serial.project_attempt(report, extra_libraries=LIBS, expected=(None, 95, 'Identifier not found "UIF_TIM2_SR_bit"'))
        assert 'uTimer401.mpas(95,6)' in report['projectAttempt']['diagnostic']
        report['status'] = 'passed'
    except Exception as exc:
        report.update(status='failed', failure=str(exc))
        raise
    finally:
        (ROOT/'reports/unit-formal-names-validation.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print(len(report['images']), 'images passed', len(report['negative']), 'negative checks passed')


if __name__ == '__main__':
    main()

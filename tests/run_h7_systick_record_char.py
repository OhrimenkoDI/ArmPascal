"""Run H7 SysTick MMIO and nested Char store probes on ARM."""

import json

import apc
from compat.systick import H7_REGISTERS, REGISTERS
from compat.targets import get_target
from run_f767_goz_window_legacy_math import write
from run_record_layout import observe as observe_record
from run_systick import BAD, VALID_MODES, observe as observe_systick, prepare


WORK = apc.ROOT / 'build/h7-systick-record-char'
MARKER = 0x600D0073
NAME = 'NestedCharMember'
UNIT = """unit SampleRecord;
type Leaf = record Prefix: Byte; Marker: Char; Suffix: Byte; end;
     Node = record Left, Right: Leaf; end;
var Shared: Node;
procedure InitShared;
implementation
procedure InitShared;
begin
  Shared.Left.Prefix := $15;
  Shared.Left.Marker := 'A';
  Shared.Left.Suffix := $35;
  Shared.Right.Prefix := $45;
  Shared.Right.Marker := #128;
  Shared.Right.Suffix := $65;
end;
end.
"""
PROGRAM = """program NestedCharMember;
uses SampleRecord;
var LocalCopy: Node;
    Results: array[0..1] of DWord;
begin
  InitShared;
  Shared.Right.Marker := #255;
  LocalCopy := Shared;
  LocalCopy.Left.Marker := 'V';
  Results[0] := SizeOf(LocalCopy);
  Results[1] := $600D0073;
  while true do;
end.
"""
BYTES = {'LocalCopy': bytes.fromhex('15563545ff65'), 'Shared': bytes.fromhex('15413545ff65')}


def prepare_core():
    program, modules = prepare('program')
    source = program.read_text(encoding='ascii')
    spellings = {spec: name for name, spec in H7_REGISTERS.items()}
    for name, spec in REGISTERS.items():
        source = source.replace(name.upper(), spellings[spec].upper())
    return write(WORK / 'inputs' / program.name, source), modules


def main():
    core, modules = prepare_core()
    source = write(WORK / 'inputs' / (NAME+'.mpas'), PROGRAM)
    unit = write(WORK / 'inputs' / 'SampleRecord.mpas', UNIT)
    report = {}
    for part in ('STM32H743VI', 'STM32H723ZG'):
        target = get_target(part)
        report[part] = {}
        for profile in ('debug', 'release'):
            out = WORK / part / profile
            core_build = apc.build(core, modules, out / 'systick', profile, target=part,
                                   libraries=['systick-h7'])
            rows = [observe_systick(out / 'systick', target, mode, bits|(flag<<16))
                    for mode in VALID_MODES for bits in range(8) for flag in range(2)]
            rows.extend(observe_systick(out / 'systick', target, mode, 0, input_value=value)
                        for mode, value in BAD)
            record_build = apc.build(source, [unit], out / 'char', profile, target=part)
            values, observation = observe_record(out / 'char', NAME, 1, MARKER, target, BYTES)
            assert values == [6], values
            text = (out / 'char' / (NAME+'.disasm.txt')).read_text(encoding='utf-8')
            assert text.lower().count('strb') >= 8
            report[part][profile] = {
                'sysTickCases': len(rows), 'sysTickBinSha256': core_build['sha256'],
                'charRecordBytes': observation['rawRecordBytes'], 'charBinSha256': record_build['sha256'],
            }
            print(part, profile, len(rows), 'SysTick cases and the local/imported Char layouts', flush=True)
    (WORK / 'machine.json').write_text(json.dumps(report,indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()

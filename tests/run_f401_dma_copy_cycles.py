"""Measure checked SRAM byte and word copies on the authorized F401."""
import argparse
from datetime import datetime, timezone
import json
from statistics import median
from unittest.mock import patch

import apc
import arm_emulator as emulator
from compat import armbuild
from compat.rtl import ensure_compact_rtl
import f401_flash_runner as cube
import f401_ram_runner as ram
from run_f401_pwm_core_cycles import counter_model


NAME = 'DmaCopyCycles'
MARKER = 0x600D0426
SAMPLES = 5
ROUTINES = ('byteCopy', 'unalignedMove', 'alignedMove')
RESULT_COUNT = SAMPLES * len(ROUTINES) * 2

SOURCE = '''program DmaCopyCycles;
{{$mode objfpc}}{{$H-}}{{$R-}}{{$Q-}}
uses MikroCompat;
const PayloadBytes = 130;
type TBytes = array[0..135] of Byte;
     PBytes = ^TBytes;
var
  DebugControl: LongWord absolute $E000EDFC;
  DwtControl: LongWord absolute $E0001000;
  CycleCount: LongWord absolute $E0001004;
  SourceWords, DestWords: array[0..33] of LongWord;
  InputBytes, OutputBytes: PBytes;
  Results: array[0..{result_count}] of LongWord;
  SavedDebug, SavedDwt, RepeatIndex, RoutineIndex, I: LongWord;

procedure Sync; assembler; nostackframe;
asm
  dsb
  isb
end;

procedure Measure(Index, Routine: LongWord);
var Offset, Irregular, Position, Started, Elapsed: LongWord;
    Expected: Byte;
begin
  Offset := Ord(Routine = 1);
  FillChar(DestWords, SizeOf(DestWords), $A5);
  Sync;
  if Routine = 0 then begin
    Started := CycleCount;
    MikroMemcpy(OutputBytes, InputBytes, PayloadBytes);
  end else begin
    Started := CycleCount;
    System.Move(InputBytes^[0], OutputBytes^[Offset], PayloadBytes);
  end;
  Elapsed := CycleCount - Started;
  Irregular := 0;
  for Position := 0 to High(TBytes) do begin
    Expected := Byte(7 + Position*149);
    if InputBytes^[Position] <> Expected then Inc(Irregular);
    if (Position >= Offset) and (Position < Offset + PayloadBytes) then
      Expected := Byte(7 + (Position - Offset)*149)
    else
      Expected := $A5;
    if OutputBytes^[Position] <> Expected then Inc(Irregular);
  end;
  Results[Index*2] := Elapsed;
  Results[Index*2+1] := Irregular;
end;

begin
  InputBytes := @SourceWords;
  OutputBytes := @DestWords;
  for I := 0 to High(TBytes) do InputBytes^[I] := Byte(7 + I*149);
  SavedDebug := DebugControl;
  DebugControl := SavedDebug or $01000000;
  SavedDwt := DwtControl;
  DwtControl := SavedDwt or 1;
  for RepeatIndex := 0 to {last_repeat} do
    for I := 0 to 2 do begin
      RoutineIndex := (I + RepeatIndex) mod 3;
      Measure(RepeatIndex*3 + RoutineIndex, RoutineIndex);
    end;
  DwtControl := SavedDwt;
  DebugControl := SavedDebug;
  Results[{result_count}] := {marker};
  while true do;
end.
'''


def verify(values):
    assert len(values) == RESULT_COUNT and all(value == 0 for value in values[1::2]), values


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true', help='Run the validated probe from SRAM on the authorized F401')
    parser.add_argument('--verify-servo-usb', action='store_true', help='Check ServoEEPROM CDC after restoring boot')
    args = parser.parse_args()
    if args.verify_servo_usb and not args.execute:
        parser.error('--verify-servo-usb requires --execute')
    folder = apc.ROOT / 'build/f401-dma-copy-cycles' / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    folder.mkdir(parents=True)
    source = folder / (NAME + '.pp')
    source.write_bytes(SOURCE.format(result_count=RESULT_COUNT, last_repeat=SAMPLES-1, marker=MARKER)
                       .replace('\n', '\r\n').encode('ascii'))
    target = ram.RAM_TARGET
    backend = ram.ram_backend(apc.backend(), target)
    compiler = apc.ROOT / 'fpc-arm/source/compiler/ppcrossarm.exe'
    out = folder / 'release'
    cfg = {'root': apc.ROOT, 'name': NAME, 'source': source, 'output': out,
           'compiler': compiler, 'target': target.name, 'board': apc.ROOT / 'fpc-arm/board',
           'rtl': ensure_compact_rtl(backend, target.arch), 'unitPaths': [apc.ROOT / 'compat/runtime']}
    with backend.project_lock(out), patch.object(armbuild, 'get_target', return_value=target):
        built = armbuild.build(cfg, 'release', backend)
    image = out / (NAME + '.bin')
    listing = out / (NAME + '.disasm.txt')
    asm = listing.read_text(encoding='ascii')
    assert all(name in asm for name in ('MIKROMEMCPY', 'MOVE_BLENDED', 'dsb', 'isb'))
    assert built['sha256'] == ram.sha(image)
    symbols = {parts[2]: int(parts[0], 16) for line in (out / (NAME + '.symbols.txt')).read_text().splitlines()
               if len(parts := line.split()) == 3}

    def address(name):
        result, = [value for symbol, value in symbols.items() if symbol.endswith('_$$_' + name)]
        return result

    source_address, dest_address = address('SOURCEWORDS'), address('DESTWORDS')
    assert source_address % 4 == dest_address % 4 == 0
    with patch.object(emulator, 'Uc', counter_model):
        values, _ = emulator.execute_target(out, NAME, RESULT_COUNT, MARKER, target)
    verify(values)
    report = {'status': 'passed', 'hardwareTested': False, 'compilerSha256': ram.sha(compiler),
              'sourceSha256': ram.sha(source), 'imageSha256': ram.sha(image),
              'disassemblySha256': ram.sha(listing), 'payloadBytes': 130,
              'sourceAddress': source_address, 'destinationAddress': dest_address,
              'emulatorMatched': True, 'logs': folder.relative_to(apc.ROOT).as_posix()}
    if args.execute:
        ident = cube.identity(cube.call(folder, 'identity', '-r32', '0xE0042000', 4, '-r16', '0x1FFF7A22', 2))
        try:
            values, metadata = ram.run(image, symbols, address('RESULTS'), RESULT_COUNT + 1, folder, flash_check=True)
            faults = folder / 'fault-registers.bin'
            cube.call(folder, 'fault-registers', '-halt', '-u', '0xE000ED28', 8, faults)
        finally:
            cube.call(folder, 'restore-servo-boot', '-rst', '-run')
        assert values[-1] == MARKER
        verify(values[:-1])
        assert faults.read_bytes() == bytes(8)
        cycles = {name: values[index * 2:-1:len(ROUTINES) * 2] for index, name in enumerate(ROUTINES)}
        assert all(all(samples) for samples in cycles.values())
        report.update(hardwareTested=True, identity=ident, hardware=metadata, cfsr=0, hfsr=0, cycles=cycles,
                      medianCycles={name: median(samples) for name, samples in cycles.items()})
        if args.verify_servo_usb:
            from run_hardware_f401_servo_usb import usb_commands
            report['afterResetUsb'] = usb_commands()
    report_name = 'f401-dma-copy-cycles-hardware.json' if args.execute else 'f401-dma-copy-cycles-emulator.json'
    (apc.ROOT / 'reports' / report_name).write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()

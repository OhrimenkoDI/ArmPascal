"""Compare the OneShot42 multiply/divide and multiply/shift kernels on F401."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from statistics import median
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import apc
import arm_emulator as emulator
from unicorn import Uc
from compat import armbuild
from compat.rtl import ensure_compact_rtl
import f401_flash_runner as cube
import f401_ram_runner as ram


NAME = 'PwmCoreCycles'
MARKER = 0x600D0425
SAMPLES = 5
INPUTS = 2001
EXPECTED_SUM = sum(value*441//125 for value in range(INPUTS))


def kernel(name, instruction):
    return f'''function {name}(Factor, Scale: LongWord): LongWord; assembler; nostackframe;
asm
  push {{r4, lr}}
  movs r2, #0
  movs r3, #0
  movw r12, #{INPUTS}
.L{name}:
  mul r4, r3, r0
  {instruction} r4, r4, r1
  adds r2, r2, r4
  adds r3, #1
  cmp r3, r12
  bne .L{name}
  mov r0, r2
  pop {{r4, pc}}
end;
'''


def write_probe(path):
    source = f'''program {NAME};
{{$mode objfpc}}{{$H-}}{{$R-}}{{$Q-}}
var
  DwtControl: LongWord absolute $E0001000;
  CycleCount: LongWord absolute $E0001004;
  DebugControl: LongWord absolute $E000EDFC;
  Results: array[0..{SAMPLES*4}] of LongWord;
  SavedDebug, SavedDwt, Started, I: LongWord;

procedure Sync; assembler; nostackframe;
asm
  dsb
  isb
end;

{kernel('DivideSum', 'udiv')}
{kernel('ShiftSum', 'lsr')}
procedure Measure(Offset: LongWord; Divide: Boolean);
begin
  Sync;
  if Divide then begin
    Started := CycleCount;
    Results[Offset] := DivideSum(441, 125);
  end else begin
    Started := CycleCount;
    Results[Offset] := ShiftSum(924845, 18);
  end;
  Results[Offset+1] := CycleCount - Started;
end;

begin
  SavedDebug := DebugControl;
  DebugControl := SavedDebug or $01000000;
  SavedDwt := DwtControl;
  DwtControl := SavedDwt or 1;
  for I := 0 to {SAMPLES-1} do begin
    if I and 1 = 0 then begin
      Measure(I*4, true);
      Measure(I*4+2, false);
    end else begin
      Measure(I*4+2, false);
      Measure(I*4, true);
    end;
  end;
  DwtControl := SavedDwt;
  DebugControl := SavedDebug;
  Results[{SAMPLES*4}] := {MARKER};
  while true do;
end.
'''
    path.write_bytes(source.replace('\n','\r\n').encode('ascii'))


def counter_model(architecture, mode):
    core = Uc(architecture, mode)
    set_model = core.ctl_set_cpu_model

    def select(model):
        set_model(model)
        core.mem_map(0xE0001000, 0x1000)

    core.ctl_set_cpu_model = select
    return core


def verify(values):
    assert len(values)==SAMPLES*4
    for i in range(0,len(values),4):
        assert values[i]==values[i+2]==EXPECTED_SUM, (i,values[i:i+4])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true', help='Run from SRAM on the authorized F401')
    args = parser.parse_args()
    folder = apc.ROOT/'build/f401-pwm-core-cycles'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    folder.mkdir(parents=True)
    source = folder/(NAME+'.pp')
    write_probe(source)
    target = ram.RAM_TARGET
    backend = ram.ram_backend(apc.backend(),target)
    compiler = apc.ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'
    out = folder/'release'
    cfg = {'root': apc.ROOT, 'name': NAME, 'source': source, 'output': out,
           'compiler': compiler, 'target': target.name, 'board': apc.ROOT/'fpc-arm/board',
           'rtl': ensure_compact_rtl(backend,target.arch), 'unitPaths': []}
    with backend.project_lock(out), patch.object(armbuild,'get_target',return_value=target):
        built = armbuild.build(cfg,'release',backend)
    image = out/(NAME+'.bin')
    listing = out/(NAME+'.disasm.txt')
    asm = listing.read_text(encoding='ascii')
    for routine, instruction in [('DIVIDESUM','udiv'), ('SHIFTSUM','lsr')]:
        body = re.search(rf'<[^>]+_\$\$_{routine}\$[^>]+>:\n(.*?)\n\n',asm,re.S)
        assert body is not None, routine
        assert re.search(rf'\b{instruction}\w*(?:\.w)?\s+r4,\s*r4,\s*r1',body[1]), body[1]
    assert built['sha256']==ram.sha(image)
    with patch.object(emulator, 'Uc', counter_model):
        values, _ = emulator.execute_target(out, NAME, SAMPLES*4, MARKER, target)
    verify(values)
    report = {'status':'passed', 'hardwareTested':False, 'compilerSha256':ram.sha(compiler),
              'sourceSha256':ram.sha(source), 'imageSha256':ram.sha(image),
              'disassemblySha256':ram.sha(listing), 'testedInputs':[0,INPUTS-1],
              'expectedSum':EXPECTED_SUM, 'emulatorMatched':True}
    if args.execute:
        ident = cube.identity(cube.call(folder,'identity','-r32','0xE0042000',4,'-r16','0x1FFF7A22',2))
        symbols={p[2]:int(p[0],16) for line in (out/(NAME+'.symbols.txt')).read_text().splitlines()
                 if len(p:=line.split())==3}
        address, = [v for k,v in symbols.items() if k.endswith('_$$_RESULTS')]
        try:
            values, metadata = ram.run(image,symbols,address,SAMPLES*4+1,folder,flash_check=True)
            fault_readback = folder/'fault-registers.bin'
            cube.call(folder, 'fault-registers', '-halt', '-u', '0xE000ED28', 8, fault_readback)
        finally:
            cube.call(folder,'restore-servo-boot','-rst','-run')
        assert values[-1]==MARKER
        verify(values[:-1])
        assert fault_readback.read_bytes() == bytes(8), fault_readback.read_bytes().hex()
        divide,shift=values[1:-1:4],values[3:-1:4]
        assert all(divide) and all(shift)
        report.update(hardwareTested=True,identity=ident,hardware=metadata,cfsr=0,hfsr=0,divideCycles=divide,
                      shiftCycles=shift,medianDivideCycles=median(divide),medianShiftCycles=median(shift),
                      measurement='DWT cycles for whole 2001-iteration SRAM loops, inclusive of call overhead')
    report['logs']=folder.relative_to(apc.ROOT).as_posix()
    name='f401-pwm-core-cycles-hardware.json' if args.execute else 'f401-pwm-core-cycles-emulator.json'
    (apc.ROOT/'reports'/name).write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,indent=2))


if __name__=='__main__':
    main()

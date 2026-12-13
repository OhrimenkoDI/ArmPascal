"""Trace MMIO against simulated memory cells only. Never run this probe on hardware."""
import json
from pathlib import Path
import struct
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tmp/testdeps')]
import apc
import arm_emulator as model
from compat.targets import get_target

SOURCE = """program RegisterProbe;
const FlagMask=$0010000;
      Dummy=$ABCDEF01;
var Results: array[0..4] of DWord;
procedure Fence;
begin
  asm
    DSB
    ISB
  end;
end;
function IsReady:Boolean;
begin
  Result:=LOCK2_bit=0;
end;
begin
  Fence;
  Results[0]:=Flash_SR2;
  Results[1]:=Flash_SR2 and $F;
  Results[2]:=0;
  while QW2_bit<>0 do begin Results[2]:=1; break; end;
  Results[3]:=0;
  if IsReady then Results[3]:=1;
  Flash_CCR2:=FlagMask;
  Flash_KEYR2:=Dummy;
  Flash_KEYR2:=$BADC0FFE;
  LOCK2_bit:=1;
  PG2_bit:=1;
  PG2_bit:=0;
  SER2_bit:=1;
  SER2_bit:=0;
  SNB20_bit:=1;
  SNB21_bit:=1;
  SNB22_bit:=1;
  START2_bit:=1;
  Results[4]:=$60131605;
  while true do;
end.
"""
TARGET = get_target('STM32H743VI')
KEY, CONTROL, STATUS, CLEAR = 0x52002104, 0x5200210C, 0x52002110, 0x52002114
WORD = struct.Struct('<I')


def trace(out, initial):
    events = []
    start = model.Uc.emu_start

    def observe(cpu, operation, address, width, value, user):
        events.append((address,width,None if operation==model.UC_MEM_READ else value))

    def instrument(cpu, *args, **kwargs):
        cpu.mem_map(0x52002000, 0x1000)
        for address in (STATUS,CONTROL):
            cpu.mem_write(address,WORD.pack(initial))
        cpu.hook_add(model.UC_HOOK_MEM_READ | model.UC_HOOK_MEM_WRITE, observe,
                     begin=0x52002000, end=0x52002fff)
        return start(cpu,*args,**kwargs)

    with patch.object(model.Uc,'emu_start',instrument):
        values,_ = model.execute_target(out,'RegisterProbe',4,0x60131605,TARGET)
    expected = [(STATUS,4,None)]*3 + [(CONTROL,4,None), (CLEAR,4,0x10000),
                                       (KEY,4,0xABCDEF01), (KEY,4,0xBADC0FFE)]
    current = initial
    for bit, enabled in ((0,1),(1,1),(1,0),(2,1),(2,0),(8,1),(9,1),(10,1),(7,1)):
        current = (current | (1 << bit)) if enabled else (current & ~(1 << bit))
        expected.extend([(CONTROL,4,None),(CONTROL,4,current)])
    assert values == [initial,initial&15,(initial>>2)&1,1-(initial&1)], values
    assert events == expected, (events,expected)
    return events


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    root = Path(tempfile.mkdtemp(prefix='register-cells-',dir=ROOT/'build'))
    print(root,flush=True)
    source = root/'RegisterProbe.mpas'
    source.write_bytes(SOURCE.replace('\n','\r\n').encode('ascii'))
    report = dict(hardwareTested=False)
    for mode in ('debug','release'):
        out = root/mode
        image = apc.build(source, [], out, mode, target=TARGET.name, libraries=('flash-registers-h743',))
        code = (out/'RegisterProbe.disasm.txt').read_text('ascii').lower()
        assert 'dsb' in code and 'isb' in code
        cases = {hex(n):trace(out,n) for n in (0,0xffffffff,0x55555555,0xaaaaaaaa)}
        report[mode] = dict(sha256=image['sha256'], tests=cases)
    (root/'verified.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__ == '__main__':
    main()

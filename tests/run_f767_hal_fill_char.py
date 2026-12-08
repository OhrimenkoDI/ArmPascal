"""Verify the exact GOZ-Window HAL FillChar port and its pointer ABI."""
import argparse
import hashlib
import json
from pathlib import Path

from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE,
                     UC_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB)
from unicorn.arm_const import (UC_CPU_ARM_CORTEX_M7, UC_ARM_REG_LR, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_SP, UC_ARM_REG_XPSR)

import apc
import run_record_layout as layout
from compat.fixes import GOZ_WINDOW_FILLCHAR_HEADER, goz_window_fillchar_edits, prepare_fixed_sources
from compat.project import read_source
from compat.targets import TARGETS
from emulator_version import engine_info
from run_goz_window_hal_audit import FILL, FILL_END
from run_goz_window_move_audit import FLASH_BASE, IMAGE_SHA256, RAM_BASE, RETURN


ROOT = Path(__file__).resolve().parents[1]
HAL = ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window/Ethernet/HAL_STM32F7xx.mpas'
WORK = ROOT/'build/f767-hal-fillchar'
MARKER = 0x600D0029
PROBE = """program HALFillProbe;
uses FillAdapter;
type TBlock=record First,Second:dword; end;
     PBlock=^TBlock;
var Block:TBlock; Opts:PBlock; Results:array[0..4] of dword;
begin
  Opts:=@Block;
  FillChar(@Block,SizeOf(Block),$A7);
  Results[0]:=Block.First; Results[1]:=Block.Second;
  FillChar(Opts,SizeOf(Opts^),#0);
  Results[2]:=Block.First; Results[3]:=Block.Second;
  Results[4]:=$600D0029;
  while true do;
end.
"""


def observe(image, size, offset, value, entry=FILL, end=FILL_END):
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(FLASH_BASE, 0x10000)
    cpu.mem_write(FLASH_BASE, image)
    cpu.mem_map(RAM_BASE, 0x3000)
    initial = b'\x5a'*0x2000
    cpu.mem_write(RAM_BASE, initial)
    destination = RAM_BASE+0x100+offset
    for register, data in ((UC_ARM_REG_R0,destination), (UC_ARM_REG_R1,size), (UC_ARM_REG_R2,value),
                           (UC_ARM_REG_LR,RETURN|1), (UC_ARM_REG_SP,RAM_BASE+0x2ff0),
                           (UC_ARM_REG_XPSR,1<<24)):
        cpu.reg_write(register, data)
    accesses = []
    returned = []
    instructions = []

    def code(current, address, _width, _user):
        if address == RETURN:
            returned.append(True)
            current.emu_stop()
        else:
            assert entry <= address < end, hex(address)
            instructions.append(address)

    def memory(_cpu, access, address, width, _value, _user):
        if RAM_BASE <= address < RAM_BASE+len(initial):
            accesses.append(('write' if access == UC_MEM_WRITE else 'read', address-destination, width))

    cpu.hook_add(UC_HOOK_CODE, code)
    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE, memory)
    budget = 64 if size == 0 else 6000
    cpu.emu_start(entry|1, 0, count=budget)
    length = 20 if size == 0 and entry == FILL else size
    start = destination-RAM_BASE
    expected = initial[:start]+bytes([value])*length+initial[start+length:]
    assert cpu.mem_read(RAM_BASE, len(initial)) == expected, (size, offset, value, accesses)
    return bool(returned), accesses, len(instructions)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('native_bin', type=Path)
    args = parser.parse_args()
    native = args.native_bin.read_bytes()
    assert hashlib.sha256(native).hexdigest() == IMAGE_SHA256
    original = read_source(HAL)[0]
    original_bytes = HAL.read_bytes()
    fixed, remaining, applied = prepare_fixed_sources([HAL], [original], ('goz-window-fillchar',))
    assert not remaining and len(applied) == 1
    (start,end,_), = goz_window_fillchar_edits(original)
    assert fixed[0][:start] == original[:start] and fixed[0][end:] == original[end:]
    header = GOZ_WINDOW_FILLCHAR_HEADER
    body = fixed[0][original.index(header):end]
    unit = '\r\n'.join(['unit FillAdapter;', header, 'implementation', body, 'end.', ''])
    inputs = WORK/'inputs'
    inputs.mkdir(parents=True, exist_ok=True)
    source, adapter = inputs/'HALFillProbe.mpas', inputs/'FillAdapter.mpas'
    source.write_bytes(PROBE.replace('\n','\r\n').encode('ascii'))
    adapter.write_bytes(unit.encode('ascii'))
    target = TARGETS['STM32F767ZI']
    reference = {}
    for size in (*range(1,65), 255, 256, 1524):
        for offset in range(4):
            for value in (0, 0x20, 0xA7, 0xFF):
                returned, accesses, count = observe(native, size, offset, value)
                word_bytes = (size//16)*16
                assert returned and accesses == [
                    *(('write',i,4) for i in range(0,word_bytes,4)),
                    *(('write',i,1) for i in range(word_bytes,size)),
                ], (size, offset, value)
                reference[size,offset,value] = accesses, count
    returned, accesses, count = observe(native, 0, 1, 0xA7)
    assert not returned and accesses == [('write',i,1) for i in range(20)] and count == 64
    report = {'target':target.name,'nativeImageSha256':IMAGE_SHA256,'sourceFix':applied[0],
              'hardwareTested':False,'emulator':engine_info(),'nativePositiveObservations':len(reference),
              'nativeZero':{'returned':returned,'byteWrites':len(accesses),'executedInstructions':count},
              'profiles':{}}
    for profile in ('debug','release'):
        out = WORK/profile
        built = apc.build(source, [adapter], out, profile, target=target.name)
        name = source.stem
        image = (out/(name+'.bin')).read_bytes()
        symbols = [line.split() for line in (out/(name+'.symbols.txt')).read_text().splitlines()]
        entry, = (int(fields[0],16) for fields in symbols if len(fields) == 3
                  and fields[2].startswith('FILLADAPTER_$$_FILLCHAR$'))
        samples = {}
        for case, (expected, native_count) in reference.items():
            returned, accesses, count = observe(image, *case, entry=entry, end=RETURN)
            assert returned and accesses == expected, (profile, case, accesses)
            if case in ((15,1,0xA7), (16,1,0xA7), (1524,1,0xA7)):
                samples[str(case[0])] = {'nativeInstructions':native_count,'armInstructions':count}
        returned, accesses, count = observe(image, 0, 1, 0xA7, entry=entry, end=RETURN)
        assert returned and not accesses, (profile, returned, accesses)
        values, _ = layout.observe(out, name, 4, MARKER, target)
        assert values == [0xA7A7A7A7,0xA7A7A7A7,0,0], (profile, values)
        report['profiles'][profile] = {
            'binSha256':built['sha256'],'entry':f'0x{entry:08X}','positiveObservations':len(reference),
            'zero':{'returned':returned,'writes':len(accesses),'executedInstructions':count},
            'callerValues':values,'instructionSamples':samples,
        }
    assert HAL.read_bytes() == original_bytes
    (ROOT/'reports/f767-hal-fillchar-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(len(reference), 'positive FillChar observations, zero and caller ABI passed per ARM profile')


if __name__ == '__main__':
    main()

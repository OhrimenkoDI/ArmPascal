"""Check H7 DMA clock writes and correct the verified legacy import."""

import argparse
import json
from pathlib import Path
import struct

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC

import apc
from compat.fixes import prepare_fixed_sources
from compat.h743_legacy_dmamux import FIX, LIBRARY, REVISIONS
from compat.project import read_source
from compat.targets import get_target
from run_f767_goz_window_legacy_math import write
from run_goz_f401_full import adxl


WORK = apc.ROOT / 'build/h7-dma-clock'
RCC_AHB1ENR = 0x580244D8
NAME = 'ClockGateProbe'
SOURCE = """program ClockGateProbe;
procedure RunProbe;
begin
  DMA1EN_bit := 1;
  while DMA1EN_bit = 0 do Nop;
  DMA2EN_bit := 1;
  while DMA2EN_bit = 0 do Nop;
  DMA1EN_bit := 0;
  while DMA1EN_bit <> 0 do Nop;
end;
begin
  RunProbe;
  while true do;
end.
"""


def verify(out, target):
    image = (out/(NAME+'.bin')).read_bytes()
    symbols = {parts[2]: int(parts[0],16)
               for line in (out/(NAME+'.symbols.txt')).read_text().splitlines()
               if len(parts := line.split()) == 3}
    main = symbols['PASCALMAIN']
    run, = (value for name,value in symbols.items() if name.endswith('_$$_RUNPROBE'))
    cpu, _ = adxl.prepare_image(image, target, flash_base=target.flash_base, stop_before=main)
    prefix = 0x8000
    cpu.mem_write(RCC_AHB1ENR,struct.pack('<I',prefix|0x1C))
    events = []
    state = prefix|0x1C

    def trace(_uc, access, addr, width, value, _user):
        nonlocal state
        assert addr==RCC_AHB1ENR and width==4
        if access==UC_MEM_READ:
            events.append(('read',state))
        else:
            assert value&0x1C==0
            state = value
            events.append(('write',value))

    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,trace,begin=RCC_AHB1ENR,end=RCC_AHB1ENR+3)
    cpu.reg_write(UC_ARM_REG_LR,main|1)
    cpu.emu_start(run|1,0,count=2000)
    assert cpu.reg_read(UC_ARM_REG_PC)==main
    expected = [
        ('read',prefix|0x1C),('write',prefix|1),('read',prefix|1),
        ('read',prefix|1),('write',prefix|3),('read',prefix|3),
        ('read',prefix|3),('write',prefix|2),('read',prefix|2),
    ]
    assert events==expected, events
    return events


def verify_import(root):
    paths = sorted(path for folder in ('USART','I2C') for path in (root/folder).glob('*.mpas')
                   if path.stem.casefold() in REVISIONS)
    assert len(paths)==len(REVISIONS)
    originals = [read_source(path)[0] for path in paths]
    prepared, remaining, applied = prepare_fixed_sources(paths,originals,[FIX])
    assert not remaining and len(applied)==len(paths)
    for path, before, after in zip(paths,originals,prepared):
        _, alias_prefix, controller = REVISIONS[path.stem.casefold()]
        alias = alias_prefix+'dmamux1en_rcc_ahb1enr_bit'
        assert len(before)==len(after) and before.count('\n')==after.count('\n')
        assert alias not in after.casefold()
        assert f'while DMA{controller}EN_bit=0 do Nop;' in after
    return applied


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('verified_copy',type=Path)
    args = parser.parse_args()
    checks = verify_import(args.verified_copy)
    source = write(WORK / (NAME+'.mpas'), SOURCE)
    report = {'sourceRevisions':checks,'targets':{}}
    for part in ('STM32H743VI','STM32H723ZG'):
        target = get_target(part)
        report['targets'][part] = {}
        for profile in ('debug','release'):
            out = WORK / part / profile
            built = apc.build(source,[],out,profile,target=part,libraries=[LIBRARY])
            events = verify(out,target)
            report['targets'][part][profile] = {'events':events,'binSha256':built['sha256']}
            print(part, profile, len(events),'verified clock gate accesses',flush=True)
    (WORK/'machine.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()

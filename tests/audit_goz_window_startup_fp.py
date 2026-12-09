"""Trace the startup Real32 stores in the pinned complete GOZ-Window images."""

import argparse
import json
from pathlib import Path
import struct

from audit_goz_f767_uart2_rx_dma import BIN_SHA256, FLASH, LISTING, REFERENCE, ROOT
from audit_goz_window_clock import LISTING_SHA256, PROJECT
from compat.corpus import sha, verify_snapshot
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import (UC_ARM_REG_C1_C0_2, UC_ARM_REG_FPEXC, UC_ARM_REG_FPSCR,
                               UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_XPSR,
                               UC_CPU_ARM_CORTEX_A7, UC_CPU_ARM_CORTEX_M7)


WORK = ROOT/'build/f767-window-startup-fp'
ARM_SHA = '1f5a7a6aba24406c52cc2ed00c6e9ee2112a44163fa1ae55eae2125354079da2'
ARM_START, ARM_STOP = 0x0800024E, 0x08000376
NATIVE_START, NATIVE_STOP = 0x08008CE8, 0x08008E04
NATIVE_ENABLE_FPU = 0x08008F2C
NATIVE_ORDER = ('a','n','cosa','sina','rescosa','ressina','res','b')
WRITE_ORDER = ('a','n','cosa','sina','rescosa','ressina','res','res','rescosa','ressina','res','b','res')
MATH_ROOTS = ('fpc_cos_real','fpc_sin_real','MIKROPOWGOZF767_$$_POW$SINGLE$SINGLE$$SINGLE',
              'ULIBPROC_$$_ARCTAN2$SINGLE$SINGLE$$SINGLE')
MAIN_LITERAL_POOL = (0x08000420,0x08000460)
MODE_MASK = 0x00C00000


def arm_symbols(path):
    return {row[2]: int(row[0],16) for line in path.read_text(encoding='ascii').splitlines()
            if len(row := line.split())==3}


def related_edges(stats):
    functions = {row['address']:row for row in stats['functions']}
    root_symbols = {row['address'] for row in functions.values() if row['name'] in MATH_ROOTS}
    assert len(root_symbols)==len(MATH_ROOTS)
    callers = {}
    for routine in functions.values():
        for call in routine['calls']:
            if call['kind']=='direct':
                callers.setdefault(call['target'],[]).append((routine['name'],call['at']))
    for address in root_symbols:
        assert callers[address] and all(caller=='main' and ARM_START<=site<ARM_STOP for caller,site in callers[address])
    removable = set(root_symbols)
    while True:
        targets = {call['target'] for address in removable for call in functions[address]['calls'] if call['kind']=='direct'}
        names = {functions[address]['name'] for address in removable}
        internal = {target for target in targets if target in functions and
                    all(caller in names for caller,_ in callers[target])}
        enlarged = removable | internal
        if enlarged == removable:
            break
        removable = enlarged
    return [{'name':functions[address]['name'],'bytes':functions[address]['bytes'],
             'address':address,'incoming':callers[address]} for address in sorted(removable)]


def seed_model(binary, *, native, data_section=None):
    model = UC_CPU_ARM_CORTEX_M7 if native else UC_CPU_ARM_CORTEX_A7
    mode = UC_MODE_THUMB | UC_MODE_MCLASS if native else UC_MODE_THUMB
    cpu = Uc(UC_ARCH_ARM,mode)
    cpu.ctl_set_cpu_model(model)
    for base,size in ((FLASH,0x200000),(0x20000000,0x80000),(0xE000E000,0x2000)):
        cpu.mem_map(base,size)
    cpu.mem_write(FLASH,binary)
    cpu.reg_write(UC_ARM_REG_SP,0x2007FFF0)
    if native:
        cpu.reg_write(UC_ARM_REG_XPSR,1 << 24)
        cpu.reg_write(UC_ARM_REG_LR,NATIVE_START | 1)
        cpu.emu_start(NATIVE_ENABLE_FPU | 1,NATIVE_START,count=500)
        assert cpu.reg_read(UC_ARM_REG_PC)==NATIVE_START
        assert cpu.reg_read(UC_ARM_REG_FPSCR)==MODE_MASK
    else:
        start = data_section['loadAddress']-FLASH
        end = start+data_section['bytes']
        assert FLASH<=data_section['loadAddress'] and end<=len(binary)
        cpu.mem_write(data_section['address'],binary[start:end])
        # Unicorn's Cortex-M7 model has no DP instruction support.
        cpu.reg_write(UC_ARM_REG_C1_C0_2,0x00F00000)
        cpu.reg_write(UC_ARM_REG_FPEXC,1 << 30)
    return cpu


def trace(cpu, start, stop, variables, fpscr=None):
    stack = cpu.reg_read(UC_ARM_REG_SP)
    if fpscr is not None:
        cpu.reg_write(UC_ARM_REG_FPSCR,fpscr)
    before = cpu.reg_read(UC_ARM_REG_FPSCR)
    by_address = {value:key for key,value in variables.items()}
    stores = []

    def record(machine,_operation,address,width,value,_user):
        assert width==4 and address in by_address
        stores.append({'name':by_address[address],'bits':f'{value:08x}','pc':machine.reg_read(UC_ARM_REG_PC),
                       'fpscr':f'{machine.reg_read(UC_ARM_REG_FPSCR):08x}'})

    cpu.hook_add(UC_HOOK_MEM_WRITE,record,begin=min(by_address),end=max(by_address)+3)
    cpu.emu_start(start | 1,stop,count=30000)
    assert cpu.reg_read(UC_ARM_REG_PC)==stop and cpu.reg_read(UC_ARM_REG_SP)==stack
    assert tuple(row['name'] for row in stores)==WRITE_ORDER
    tail = cpu.reg_read(UC_ARM_REG_FPSCR)
    return {'fpscrBefore':f'{before:08x}','fpscrAfter':f'{tail:08x}','stores':stores}


def literal_refs(binary, variables):
    return {name:[FLASH+offset for offset in range(0,len(binary)-3,4)
                  if struct.unpack_from('<I',binary,offset)[0]==address] for name,address in variables.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--artifact',type=Path,default=WORK/'reference')
    args = parser.parse_args()
    archive_manifest = verify_snapshot(PROJECT)
    arm_path = args.artifact/'GOZWindow.bin'
    assert sha(arm_path)==ARM_SHA and sha(REFERENCE)==BIN_SHA256 and sha(LISTING)==LISTING_SHA256
    stats = json.loads((args.artifact/'build-statistics.json').read_text(encoding='utf-8'))
    assert stats['sha256']==ARM_SHA and stats['memory']['flashUsed']==46337
    arm = arm_path.read_bytes()
    native = REFERENCE.read_bytes()
    symbols = arm_symbols(args.artifact/'GOZWindow.symbols.txt')
    arm_vars = {name:symbols[f'U_$P$GOZWINDOW_$$_{name.upper()}'] for name in NATIVE_ORDER}
    native_vars = dict(zip(NATIVE_ORDER,struct.unpack_from('<I4x6I4xI',native,0x08EB8),strict=True))
    assert tuple(native_vars.values()) == tuple(range(0x2000A96C,0x2000A98C,4))
    arm_refs = literal_refs(arm,arm_vars)
    native_refs = literal_refs(native,native_vars)
    assert all(len(refs)==1 for refs in native_refs.values())
    for name,refs in arm_refs.items():
        outside = [position for position in refs if not MAIN_LITERAL_POOL[0]<=position<MAIN_LITERAL_POOL[1]]
        assert outside == ([0x080023F0] if name=='a' else []), (name,refs)
    data = next(section for section in stats['sections'] if section['name']=='.data')
    assert (data['address'],data['loadAddress'])==(symbols['_data'],symbols['_etext'])
    assert data['bytes']==symbols['_edata']-symbols['_data']
    native_row = trace(seed_model(native,native=True),NATIVE_START,NATIVE_STOP,native_vars)
    cases = {}
    for mode in range(4):
        for flags in (0,0x0000008F,0x03000000,0xF300008F):
            fpscr = (mode << 22) | flags
            cpu = seed_model(arm,native=False,data_section=data)
            row = trace(cpu,ARM_START,ARM_STOP,arm_vars,fpscr)
            assert int(row['fpscrAfter'],16)==((fpscr & 0x0FFFFFFF) | 0x20000010), row
            cases[f'{fpscr:08x}'] = row
        mode_base = cases[f'{mode << 22:08x}']['stores']
        for flags in (0x0000008F,0x03000000,0xF300008F):
            assert [store['bits'] for store in cases[f'{(mode<<22) | flags:08x}']['stores']] == [
                    store['bits'] for store in mode_base]
    functions = related_edges(stats)
    direct_bytes = sum(function['bytes'] for function in functions)
    output = {'armSha256':ARM_SHA,'mparmSha256':BIN_SHA256,
              'sourceSha256':sha(PROJECT/'GOZWindow.mpas'),'controlMask':MODE_MASK,
              'armLiteralReferences':arm_refs,'mparmLiteralReferences':native_refs,'arm':cases,'mparm':native_row,
              'functionsWithoutOtherDirectCallers':functions,'functionBytesWithoutOtherDirectCallers':direct_bytes}
    assert archive_manifest==verify_snapshot(PROJECT) and sha(arm_path)==ARM_SHA
    WORK.mkdir(parents=True,exist_ok=True)
    (WORK/'oracle.json').write_text(json.dumps(output,indent=2)+'\n',encoding='utf-8')
    print(f'{len(cases)} ARM cases and one mPARM path, {len(WRITE_ORDER)} Real32 stores per run; '
          f'{direct_bytes} bytes in {len(functions)} functions with only diagnostic callers')


if __name__=='__main__':
    main()

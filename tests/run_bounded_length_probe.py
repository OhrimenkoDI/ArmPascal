"""Compare byte scanning, error status, ABI and stack in a neutral ARM fixture."""
import argparse
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import apc
import arm_emulator as emulator
from compat import armbuild
from compat.corpus import sha
from compat.rtl import ensure_compact_rtl
from compat.targets import get_target, select_fpu
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_PROT_READ, UC_PROT_EXEC, UC_MODE_MCLASS
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R4, UC_ARM_REG_R5,
    UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11,
    UC_ARM_REG_LR, UC_ARM_REG_SP, UC_ARM_REG_PC, UC_ARM_REG_XPSR)


NAME = 'BoundedLengthProbe'
WORK = apc.ROOT/'build/bounded-length-probe'
INPUT = apc.ROOT/'tests/fixtures'/f'{NAME}.pp'
BASELINE = 'MIKROSTRINGS_$$_MIKROSTRINGLENGTH$array_of_BYTE$$LONGWORD'
CANDIDATE = 'P$BOUNDEDLENGTHPROBE_$$_TRIALLENGTH$array_of_BYTE$$LONGWORD'
ERROR = 'SYSTEM_$$_HALT$LONGINT'
BUFFER = 0x21000000
PAGE = 0x1000
REGISTERS = (UC_ARM_REG_R4,UC_ARM_REG_R5,UC_ARM_REG_R6,UC_ARM_REG_R7,
             UC_ARM_REG_R8,UC_ARM_REG_R9,UC_ARM_REG_R10,UC_ARM_REG_R11)


def scenarios():
    yield b'', None, 0
    for size in (1,2,8,16,31,32,63,64,127,128,255,256,500,1024,4096):
        repeated = bytes(i%255+1 for i in range(size))
        for index in sorted({0,size//2,size-1,size}):
            if index==size:
                yield repeated, None, 0
            else:
                yield repeated[:index]+b'\0'+repeated[index+1:], index, 0
    pattern = b'Z'*32 + b'\0Y\0'
    for offset in range(1,8):
        yield pattern,32,offset


class Probe:
    def __init__(self,out,target,*,name=NAME,error=ERROR):
        cpu = emulator.Uc(emulator.UC_ARCH_ARM,emulator.UC_MODE_THUMB|UC_MODE_MCLASS)
        model = {'cortex-m4':emulator.UC_CPU_ARM_CORTEX_M4,'cortex-m7':emulator.UC_CPU_ARM_CORTEX_M7}
        cpu.ctl_set_cpu_model(model[target.cpu])
        cpu.mem_map(target.flash_base,target.flash_bytes)
        cpu.mem_map(target.ram_base,target.ram_bytes)
        cpu.mem_map(BUFFER,PAGE)
        image = (out/f'{name}.bin').read_bytes()
        cpu.mem_write(target.flash_base,image)
        cpu.mem_protect(target.flash_base,target.flash_bytes,UC_PROT_READ|UC_PROT_EXEC)
        self.stack, = struct.unpack_from('<I',image)
        self.stop = target.flash_base+target.flash_bytes-2
        self.symbols = {parts[2]:int(parts[0],16) for line in (out/f'{name}.symbols.txt').read_text().splitlines()
                        if len(parts:=line.split())==3}
        self.halt = self.symbols[error]
        self.cpu = cpu

    def trace(self,name,payload,offset):
        address = BUFFER+PAGE-len(payload)-offset
        cpu = self.cpu
        if payload:
            cpu.mem_write(address,payload)
        values = {UC_ARM_REG_R0:address, UC_ARM_REG_R1:(len(payload)-1)&0xffffffff,
                  UC_ARM_REG_LR:self.stop|1, UC_ARM_REG_SP:self.stack, UC_ARM_REG_XPSR:1<<24}
        expected_saved = {register:0xA1B2C300+index for index,register in enumerate(REGISTERS)}
        for register,value in (values | expected_saved).items():
            cpu.reg_write(register,value)

        reads = []
        steps = 0
        lowest = self.stack
        halted = False

        def execute(uc,pc,_size,_user):
            nonlocal steps,lowest,halted
            lowest = min(lowest,uc.reg_read(UC_ARM_REG_SP))
            if pc==self.halt:
                halted = True
                uc.emu_stop()
                return
            steps += 1

        def read(_uc,_access,location,width,_data,_user):
            if BUFFER<=location<BUFFER+PAGE:
                reads.append((location-address,width))

        hooks = [cpu.hook_add(UC_HOOK_CODE,execute),cpu.hook_add(UC_HOOK_MEM_READ,read)]
        try:
            cpu.emu_start(self.symbols[name]|1,self.stop,count=100000)
        finally:
            for hook in hooks:
                cpu.hook_del(hook)
        if payload:
            assert bytes(cpu.mem_read(address,len(payload)))==payload
        if not halted:
            assert cpu.reg_read(UC_ARM_REG_PC)==self.stop
            assert cpu.reg_read(UC_ARM_REG_SP)==self.stack
            assert {register:cpu.reg_read(register) for register in REGISTERS}==expected_saved
        return {'halted':halted,'value':cpu.reg_read(UC_ARM_REG_R0),'reads':reads,
                'instructions':steps,'stackBytes':self.stack-lowest}


def compare(out,target):
    fixture = Probe(out,target)
    rows = []
    for payload,terminator,offset in scenarios():
        before = fixture.trace(BASELINE,payload,offset)
        after = fixture.trace(CANDIDATE,payload,offset)
        stop = len(payload) if terminator is None else terminator+1
        for trace in (before,after):
            assert trace.pop('reads')==[(index,1) for index in range(stop)]
            assert trace['halted']==(terminator is None)
            assert trace['value']==(201 if terminator is None else terminator)
        assert before['halted']==after['halted'] and before['value']==after['value']
        assert after['instructions']<before['instructions']
        if terminator is not None:
            assert after['stackBytes']==0 and before['stackBytes']>0
        rows.append({'capacity':len(payload),'terminator':terminator,'guardGap':offset,
                     'readBytes':stop,'baseline':before,'candidate':after})
    linked = json.loads((out/'build-statistics.json').read_bytes())
    original, = (routine for routine in linked['functions'] if routine['name']==BASELINE)
    candidate, = (routine for routine in linked['functions'] if routine['name']==CANDIDATE)
    fail_path, = (routine for routine in linked['functions'] if routine['name'].endswith('$_INVALIDLENGTH'))
    assert candidate['bytes']+fail_path['bytes']<original['bytes']
    image = out/f'{NAME}.bin'
    assert sha(image)==linked['sha256']
    return {'sha256':linked['sha256'],'baselineBytes':original['bytes'],'candidateBytes':candidate['bytes'],
            'candidateErrorPathBytes':fail_path['bytes'],'cases':rows}


def run(reuse=False):
    backend = apc.backend()
    results = {}
    for model in ('STM32F401RC','STM32F767ZI'):
        target = get_target(model)
        profiles = results[model] = {}
        for profile in ('debug','release'):
            out = WORK/model/profile
            if not reuse:
                fpu = select_fpu(target,'auto',())
                cfg = {'root':apc.ROOT,'name':NAME,'source':INPUT,'output':out,
                       'compiler':apc.ROOT/'fpc-arm/source/compiler/ppcrossarm.exe',
                       'target':model,'fpu':fpu,'board':apc.ROOT/'fpc-arm/board',
                       'rtl':ensure_compact_rtl(backend,target.arch,fpu),
                       'unitPaths':[apc.ROOT/'compat/runtime'],
                       'optimizeSize':profile=='release'}
                with backend.project_lock(out):
                    built = armbuild.build(cfg,profile,backend)
                    backend.publish_statistics(cfg,built)
            verified = profiles[profile] = compare(out,target)
            print(model,profile,len(verified['cases']),'cases,',verified['baselineBytes'],'->',
                  verified['candidateBytes']+verified['candidateErrorPathBytes'],'code bytes')
    (WORK/'results.json').write_text(json.dumps({'fixtureSha256':sha(INPUT),'targets':results},
                                                indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reuse',action='store_true',help='Use saved neutral probe builds')
    run(parser.parse_args().reuse)

"""SD21: run linked FPC/ARM GCC call pairs in both directions."""
from pathlib import Path
import json
import random
import re
import struct
import subprocess
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT),str(ROOT/'tmp/testdeps')]
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
from unicorn import arm_const as arm
from compat.rtl import ensure_compact_rtl, sha
from compat.targets import get_target
from compare_targets import machine
from emulator_version import engine_info
import check_abi_record_spill as spill
import apc

WORK = ROOT/'build/abi-stage-1052'
TARGETS = ('STM32F401CC','STM32F103RB','STM32F767ZI','STM32H743VI')
MASK = 0xFFFFFFFF
PASCAL = """unit PascalPair;
{$mode objfpc}{$R-}{$Q-}
interface
type TWords = array[0..7] of LongWord;
     PWords = ^TWords;
function PascalCaller(Dst:PWords; Tag:LongWord; A:SmallInt; B:Word):LongWord; cdecl;
function PascalSink(Dst:PWords; Tag,X,Y:LongWord; A:SmallInt; B:Word;
                    C:SmallInt; D:Word; Check:LongWord):LongWord; cdecl;
implementation
function CSink(Dst:PWords; Tag,X,Y:LongWord; A:SmallInt; B:Word;
               C:SmallInt; D:Word; Check:LongWord):LongWord; cdecl; external name 'CSink';
function PascalCaller(Dst:PWords; Tag:LongWord; A:SmallInt; B:Word):LongWord;
  cdecl; public name 'PascalCaller';
var Keep:LongWord;
begin
  Keep:=Tag xor $FACE1357;
  Result:=CSink(Dst,Tag,Tag xor $55AA3355,Tag xor $AA55CCAA,
                A,B,SmallInt(Word(A) xor $55AA),B xor $5AA5, Tag xor $7105AAFE) xor Keep;
end;
function PascalSink(Dst:PWords; Tag,X,Y:LongWord; A:SmallInt; B:Word;
                    C:SmallInt; D:Word; Check:LongWord):LongWord; cdecl; public name 'PascalSink';
begin
  Dst^[0]:=Tag;
  Dst^[1]:=X;
  Dst^[2]:=Y;
  Dst^[3]:=LongWord(A);
  Dst^[4]:=B;
  Dst^[5]:=LongWord(C);
  Dst^[6]:=D;
  Dst^[7]:=Check;
  Result:=Tag xor LongWord(A) xor (LongWord(B) shl 16) xor LongWord(C) xor D;
end;
end.
"""
C_SOURCE = """#include <stdint.h>
extern uint32_t PascalSink(volatile uint32_t *, uint32_t, uint32_t, uint32_t,
                           int16_t, uint16_t, int16_t, uint16_t, uint32_t);

uint32_t CSink(volatile uint32_t *dst, uint32_t tag, uint32_t x, uint32_t y,
               int16_t a, uint16_t b, int16_t c, uint16_t d, uint32_t check) {
    dst[0] = tag;
    dst[1] = x;
    dst[2] = y;
    dst[3] = (uint32_t)a;
    dst[4] = b;
    dst[5] = (uint32_t)c;
    dst[6] = d;
    dst[7] = check;
    return tag ^ (uint32_t)a ^ ((uint32_t)b << 16) ^ (uint32_t)c ^ d;
}

uint32_t CCaller(volatile uint32_t *dst, uint32_t tag, int16_t a, uint16_t b) {
    uint32_t keep = tag ^ 0xFACE1357u;
    return PascalSink(dst, tag, tag ^ 0x55AA3355u, tag ^ 0xAA55CCAAu, a, b,
                      (int16_t)((uint16_t)a ^ 0x55AAu), (uint16_t)(b ^ 0x5AA5u), tag ^ 0x7105AAFEu) ^ keep;
}
"""


def samples():
    rng = random.Random(0xAB1C)
    fixed = [(0x1234ABCD,-257,0xFEDA),(0,-32768,65535),(MASK,32767,0),(1,0,32768), (7,-1,1)]
    return fixed+[(rng.getrandbits(32),rng.randrange(-32768,32768),rng.getrandbits(16)) for _ in range(27)]


def compile_pair(gnu, out, target, profile, mode, rtl):
    out.mkdir(parents=True,exist_ok=True)
    commands = []
    def run(*cmd):
        commands.append(list(map(str,cmd)))
        result = subprocess.run(commands[-1],cwd=out,capture_output=True,text=True,timeout=60)
        if result.returncode:
            raise RuntimeError(result.stdout+result.stderr)
        return result.stdout
    run(gnu/'arm-none-eabi-gcc.exe','-mcpu='+target.cpu,'-mthumb','-mfloat-abi=soft','-std=c11',
        '-ffreestanding','-Wall','-Wextra','-Werror','-O0' if profile=='debug' else '-O2',
        '-c',WORK/'CPair.c','-o','CPair.o')
    flags = ['-CaEABI'] if mode=='eabi' else []
    run(spill.COMPILER,'-n','-Tembedded','-Cp'+target.arch,'-Cf'+target.hardware_fpu,*flags,
        '-O-' if profile=='debug' else '-O2','-FD'+str(gnu),'-XParm-none-eabi-','-Fu'+str(rtl),
        '-FU'+str(out),WORK/'PascalPair.pas')
    run(gnu/'arm-none-eabi-ld.exe','-Ttext',hex(target.flash_base),'--gc-sections','-e','PascalCaller','-u','CCaller','-o','pair.elf',
        'PascalPair.o','CPair.o')
    run(gnu/'arm-none-eabi-objcopy.exe','-O','binary','pair.elf','pair.bin')
    for tool,flag,suffix in [('nm','-n','symbols'),('objdump','-d','disasm')]:
        (out/('pair.'+suffix+'.txt')).write_text(run(gnu/('arm-none-eabi-'+tool+'.exe'),flag,'pair.elf'))
    (out/'commands.json').write_text(json.dumps(commands,indent=2))


def observe(out,target,mode,caller,callee):
    image = (out/'pair.bin').read_bytes()
    assert len(image)<0xF00
    symbols = {parts[2]:int(parts[0],16) for line in (out/'pair.symbols.txt').read_text().splitlines()
               if len(parts:=line.split())==3}
    asm = (out/'pair.disasm.txt').read_text()
    entry = symbols[callee]
    site, = re.findall(r'(?m)^\s*(\w+):.*\bbl(?:\.w)?\s+0*'+format(entry,'x')+r' ',asm)
    resume = int(site,16)+4
    caller_code = asm.split(f'{symbols[caller]:08x} <',1)[1].split('\n\n',1)[0]
    sink_code = asm.split(f'{entry:08x} <',1)[1].split('\n\n',1)[0]
    stores = {int(off or '0'):op for op,off in re.findall(
        r'\b(strh?)(?:\.w)?\s+\w+, \[sp(?:, #(\d+))?\]',caller_code)}
    for off in re.findall(r'\bstrd\s+\w+, \w+, \[sp(?:, #(\d+))?\]',caller_code):
        first = int(off or '0')
        stores[first] = stores[first+4] = 'strd'
    assert all(offset in stores for offset in (0,4,8,12,16)), stores
    narrow_loads = {op:len(re.findall(r'\b'+op+r'\b',sink_code)) for op in ('ldrsh','ldrh')}
    if callee=='CSink':
        assert all(v>=2 for v in narrow_loads.values()), narrow_loads
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(machine(target)['cpuModel'])
    flash,ram = target.flash_base,target.ram_base
    cpu.mem_map(flash,0x1000)
    cpu.mem_map(ram,0x2000)
    cpu.mem_write(flash,image)
    initial,stop,dst = ram+0x1FF8,flash+0xFF0,ram+0x100
    arg_regs = [getattr(arm,'UC_ARM_REG_R'+str(i)) for i in range(4)]
    saved = [getattr(arm,'UC_ARM_REG_R'+str(i)) for i in range(4,12)]
    seeds = [0xCAFE4000+i for i in range(8)]
    def state(uc):
        return (uc.reg_read(arm.UC_ARM_REG_SP),*(uc.reg_read(reg) for reg in saved))

    observed,active,returns = [],[],[]
    def hook(uc,pc,width,user):
        if pc==entry:
            assert not active and (uc.reg_read(arm.UC_ARM_REG_LR)&~1)==resume
            active.append(state(uc))
            sp = active[-1][0]
            args = tuple(uc.reg_read(r) for r in arg_regs)
            slots = struct.unpack('<5I',uc.mem_read(sp,20))
            observed.append((sp,args,slots))
        else:
            assert active.pop()==state(uc)
            returns.append(uc.reg_read(arm.UC_ARM_REG_R0))

    for pc in (entry,resume):
        cpu.hook_add(UC_HOOK_CODE,hook,begin=pc,end=pc)
    trace,unextended,residues = [],[0]*4,set()
    for fill in (0xA5,0x5A):
        for i,(tag,a,b) in enumerate(samples()):
            cpu.mem_write(ram,bytes([fill])*0x2000)
            cpu.reg_write(arm.UC_ARM_REG_XPSR,1<<24)
            cpu.reg_write(arm.UC_ARM_REG_SP,initial)
            cpu.reg_write(arm.UC_ARM_REG_LR,stop|1)
            for reg,value in zip(saved+arg_regs,seeds+[dst,tag,a&MASK,b],strict=True):
                cpu.reg_write(reg,value)
            cpu.emu_start(symbols[caller]|1,stop,count=2000)
            assert cpu.reg_read(arm.UC_ARM_REG_PC)==stop and state(cpu)==(initial,*seeds)
            assert not active and len(observed)==len(returns)==len(trace)+1
            sp,args,slots = observed[-1]
            assert initial-1024<=sp<=initial-20 and sp%4==0
            residues.add(sp%8)
            c = ((a&65535)^0x55AA)
            if c>=32768:
                c-=65536
            d = b^0x5AA5
            regs = (dst,tag,tag^0x55AA3355,tag^0xAA55CCAA)
            narrow = (a&MASK,b,c&MASK,d)
            assert args==regs and slots[4]==tag^0x7105AAFE
            for n,wanted in enumerate(narrow):
                assert slots[n]&65535==wanted&65535
                if slots[n]!=wanted:
                    assert slots[n]>>16==fill*257
                    unextended[n] += 1
            values = struct.unpack('<8I',cpu.mem_read(dst,32))
            assert values==(*regs[1:],*narrow,slots[4]), (out,caller,i,values,narrow)
            assert cpu.mem_read(dst-8,8)==cpu.mem_read(dst+32,8)==bytes([fill])*8
            result = (tag^a^(b<<16)^c^d)&MASK
            final = cpu.reg_read(arm.UC_ARM_REG_R0)
            assert returns[-1]==result and final==result^tag^0xFACE1357
            trace.append([fill,i,sp,*slots,returns[-1],final])
    if mode=='eabi' or caller=='CCaller':
        assert all(stores[off] in ('str','strd') for off in (0,4,8,12,16))
        assert not any(unextended) and residues=={0}, (mode,caller,unextended,residues)
    count = len(trace)
    print(caller,mode,sorted(residues),unextended,flush=True)
    return dict(caller=caller,callee=callee,entry=hex(entry),callSite=hex(int(site,16)),calls=count,
                stackStores=stores,halfwordLoads=narrow_loads,
                spMod8=sorted(residues),unextended=unextended,argumentChecks=9*count,
                resultWords=8*count,returnChecks=2*count,stackRestores=2*count,
                savedRegisterChecks=16*count,trace=trace)


def build():
    engine = engine_info()
    backend = apc.backend()
    gnu = Path(backend.tools({'root':ROOT})['armGnuBin'])
    gcc = gnu/'arm-none-eabi-gcc.exe'
    version = subprocess.check_output([gcc,'--version'],text=True).splitlines()[0]
    WORK.mkdir(parents=True,exist_ok=True)
    for name,src in (('CPair.c',C_SOURCE),('PascalPair.pas',PASCAL)):
        (WORK/name).write_bytes(src.replace('\n','\r\n').encode('ascii'))
    runtimes, rows = {}, []
    for name in TARGETS:
        target = get_target(name)
        key = (target.arch,target.hardware_fpu)
        if key not in runtimes:
            standard = ensure_compact_rtl(backend,*key)
            stamp = json.loads((standard/'rtl-result.json').read_bytes())
            assert stamp['inputs']['compilerSha256']==sha(spill.COMPILER)
            info = dict(fpu=key[1],rtlFingerprint=stamp['fingerprint'])
            with patch.object(spill,'WORK',WORK):
                isolated, meta = spill.build_private_rtl(target,info,gnu)
            runtimes[key] = dict(default=(standard,stamp),eabi=(isolated,meta))
        for profile in ('debug','release'):
            for mode,(rtl,meta) in runtimes[key].items():
                assert all(sha(rtl/k)==v for k,v in meta['artifacts'].items())
                out = WORK/name/profile/mode
                compile_pair(gnu,out,target,profile,mode,rtl)
                print(name,profile,mode,flush=True)
                traces = [observe(out,target,mode,*pair) for pair in (
                    ('PascalCaller','CSink'),('CCaller','PascalSink'))]
                rows.append(dict(target=name,profile=profile,abi=mode,rtlFingerprint=meta['fingerprint'],
                                 hashes={n:sha(out/n) for n in ('CPair.o','PascalPair.o','pair.bin','pair.disasm.txt')},
                                 directions=traces))
            assert rows[-1]['hashes']['CPair.o']==rows[-2]['hashes']['CPair.o']
    inputs = [Path(__file__).resolve(),Path(spill.__file__),spill.COMPILER,WORK/'CPair.c',WORK/'PascalPair.pas']
    report = dict(gccVersion=version,gccSha256=sha(gcc),engineSha256=engine['dllSha256'],
                  hardwareTested=False,inputs={p.relative_to(ROOT).as_posix():sha(p) for p in inputs},
                  samples=samples(),traceFields=['fill','sample','sp','a','b','c','d','guard','innerR0','outerR0'],
                  rows=rows)
    (WORK/'verified.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())


if __name__ == '__main__':
    build()

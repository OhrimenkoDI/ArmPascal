"""D195. Call Thumb-1 functions directly with explicit return PC and stack canaries."""
import argparse
import json
from pathlib import Path
import re
import struct
import tempfile
from unittest.mock import patch

import check_abi_rtl as bench
from unicorn import UcError

SOURCE = """program EabiHeap;
{$mode objfpc}{$H-}
var Output:LongWord;
function Tiny(X:LongWord):LongWord; cdecl;
begin Result:=X+3; end;
function Pair(A,B:LongWord):LongWord; cdecl;
begin Result:=Tiny(A)+B; end;
function Fifth(A,B,C,D,E:LongWord):LongWord; cdecl;
begin Result:=A+B+C+D+E; end;
function Big(X:LongWord):LongWord; cdecl;
var Bytes:array[0..1079] of Byte;
begin
  Bytes[0]:=X;
  Bytes[1079]:=X+1;
  Result:=Tiny(Bytes[0])+Bytes[1079];
end;
begin
  Output:=Tiny(3)+Pair(4,5)+Fifth(1,2,3,4,5)+Big(1);
  while True do;
end.
"""


def call(out, target, name, args, expected, *, broken=False, check_nested=False):
    a = bench.arm
    image = (out/'image.bin').read_bytes()
    syms = {fields[2]:int(fields[0],16) for line in (out/'symbols.txt').read_text().splitlines()
            if len(fields:=line.split())==3}
    symbol, = [k for k in syms if '_$$_'+name+'$' in k and k.startswith(('P$EABIHEAP_', 'SYSTEM_'))]
    code = (out/'disasm.txt').read_text().split('<'+symbol+'>:\n',1)[1].split('\n\n')[0]
    assert re.search(r'\bpush\b.*lr',code) and re.search(r'\bpop\b.*pc',code)
    machine = bench.Uc(bench.UC_ARCH_ARM,bench.UC_MODE_THUMB|bench.UC_MODE_MCLASS)
    machine.ctl_set_cpu_model(a.UC_CPU_ARM_CORTEX_M0)
    machine.mem_map(target.flash_base,target.flash_bytes)
    machine.mem_map(target.ram_base,target.ram_bytes)
    machine.mem_write(target.flash_base,image)
    sp,stop = target.stack_top-128,target.flash_base+target.flash_bytes-8
    machine.reg_write(a.UC_ARM_REG_XPSR,1<<24)
    machine.reg_write(a.UC_ARM_REG_SP,sp)
    machine.reg_write(a.UC_ARM_REG_LR,stop|1)
    canary = struct.pack('<II',args[4] if len(args)>4 else 0xA5A50000,0x13572468)
    machine.mem_write(sp,canary)
    for i,value in enumerate(args[:4]):
        machine.reg_write(a.UC_ARM_REG_R0+i,value)
    for i in range(4,8):
        machine.reg_write(a.UC_ARM_REG_R0+i,0x71000000+i)
    minimum, popped, nested = sp, [], []
    def hook(uc,pc,width,data):
        nonlocal minimum
        curr = uc.reg_read(a.UC_ARM_REG_SP)
        minimum = min(minimum,curr)
        if uc.mem_read(pc,2)[1]==0xbd:
            popped.append([pc,curr])
        if (check_nested or name in ('PAIR','BIG')) and pc==tiny:
            nested.append(curr)
    if (check_nested or name in ('PAIR','BIG')):
        tiny, = [v for k,v in syms.items() if '_$$_TINY$' in k]
    machine.hook_add(bench.UC_HOOK_CODE,hook)
    error = None
    try:
        machine.emu_start(syms[symbol]|1,stop,count=5000)
    except UcError as ex:
        error = str(ex)
    final = machine.reg_read(a.UC_ARM_REG_SP)
    pc = machine.reg_read(a.UC_ARM_REG_PC)
    if broken:
        assert 'add\tsp, #4' in code and 'sub\tsp' not in code
        assert popped and popped[-1][1]==sp and pc!=stop and error, (popped,pc,error)
    else:
        assert error is None and pc==stop and final==sp and popped, (name,pc,final,error)
        assert machine.mem_read(sp,8)==canary
        assert all(machine.reg_read(a.UC_ARM_REG_R0+i)==0x71000000+i for i in range(4,8))
        if expected is not None:
            assert machine.reg_read(a.UC_ARM_REG_R0)==expected, name
        if (check_nested or name in ('PAIR','BIG')):
            assert len(nested)==1 and nested[0]%8==0, nested
    return dict(name=name,entry=syms[symbol],sp=sp,returnPc=stop,exitPc=pc,exitSp=final,stack=sp-minimum,
                popSites=popped,nestedSp=nested,error=error,sha256=bench.sha(out/'image.bin'))


def run(exe, units, work, target, baseline):
    data = {}
    gnu = bench.rtl['gnu_tools'](None)
    inputs = json.loads((units/'rtl-result.json').read_bytes())['inputs']
    assert inputs['compilerSha256']==bench.sha(exe) and inputs['abiFlag']=='-CaEABI'
    for mode in ('debug','release'):
        out = bench.link(exe,units,work/'heap',target,mode,gnu)
        entry = call(out,target,'SETMEMORYMANAGER',[target.ram_base+0x800],None,broken=baseline)
        with patch.object(bench,'SOURCE',SOURCE):
            out = bench.link(exe,units,work/'minimal',target,mode,gnu)
        checks = [entry,call(out,target,'TINY',[19],22,broken=baseline and mode=='release')]
        if not baseline:
            checks.extend([call(out,target,'PAIR',[10,5],18),
                           call(out,target,'FIFTH',[1,2,3,4,5],15),
                           call(out,target,'BIG',[19],42)])
        data[mode]=checks
    return data


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler',required=True,type=Path)
    parser.add_argument('--baseline',type=Path,nargs=2,metavar=('EXE','UNITS'))
    args = parser.parse_args()
    base = bench.ROOT/'build/leaf-1340'
    base.mkdir(exist_ok=True,parents=True)
    work = Path(tempfile.mkdtemp(prefix='test-',dir=base))
    print(work,flush=True)
    bench.setup(work)
    from compat.targets import get_target
    target = get_target('STM32G030F6')
    exe = args.compiler.resolve()
    units = bench.cli(exe,target.name)
    results = dict(hardwareTested=False,compiler=bench.sha(exe),
                   fixed=run(exe,units,work/'fixed',target,False))
    if args.baseline:
        old,prior = (p.resolve() for p in args.baseline)
        results.update(baselineCompiler=bench.sha(old),baseline=run(old,prior,work/'baseline',target,True))
    (work/'verified.json').write_bytes((json.dumps(results,indent=2)+'\n').encode())


if __name__ == '__main__':
    main()

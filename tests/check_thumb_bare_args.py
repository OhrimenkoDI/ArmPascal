"""Thumb-1 named assembler operands under cdecl, with and without a stack frame."""
import argparse
import json
from pathlib import Path
import re
import struct
import tempfile
from unittest.mock import patch

from check_thumb_frame import bench, call
from private_arm_trial import compile_trial, slots

ROOT = bench.ROOT
DELTA = ROOT/'fpc-arm/embedded-thumb-bare-args.patch'
INDEXES = (4, 5, 6, 11, 19, 35)
SOURCE = """program EabiHeap;
{$mode objfpc}{$H-}
var Output:LongWord;
function Tiny(X:LongWord):LongWord; cdecl;
begin Result:=X+3; end;
function ReadSP(X:LongWord):LongWord; cdecl; assembler;
asm
  mov r0,sp
end;
function FiveSP(A,B,C,D,E:LongWord):LongWord; cdecl; assembler;
asm
  mov r0,sp
end;
function NamedFifth(A,B,C,D,E:LongWord):LongWord; cdecl; assembler;
asm
  ldr r0,E
end;
function PassFifth(A,B,C,D,E:LongWord):LongWord; cdecl; assembler;
asm
  ldr r0,E
  bl Tiny
end;
"""


def program():
    code = [SOURCE]
    calls = ['ReadSP(1)', 'FiveSP(1,2,3,4,5)', 'NamedFifth(1,2,3,4,5)', 'PassFifth(1,2,3,4,5)']
    for n in INDEXES:
        params = ','.join('X'+str(i) for i in range(n+1))
        values = ','.join(str(i+1) for i in range(n+1))
        for kind in ('Bare', 'Frame'):
            label = kind+str(n)
            spec = ' nostackframe;' if kind=='Bare' else ''
            code.extend([f'function {label}({params}:LongWord):LongWord; cdecl; assembler;'+spec,
                         'asm',f'  ldr r0,X{n}','end;'])
            calls.append(f'{label}({values})')
    return '\n'.join(code+['begin','  Output:='+'+\n    '.join(calls)+';', '  while True do;', 'end.', ''])


def caller(binary, symbols, target, patched):
    """Run the actual calls emitted by FPC, stopping on return from the last one."""
    a = bench.arm
    uc = bench.Uc(bench.UC_ARCH_ARM,bench.UC_MODE_THUMB|bench.UC_MODE_MCLASS)
    uc.ctl_set_cpu_model(a.UC_CPU_ARM_CORTEX_M0)
    uc.mem_map(target.flash_base,target.flash_bytes)
    uc.mem_map(target.ram_base,target.ram_bytes)
    uc.mem_map(0xe000e000,0x2000)
    uc.mem_write(target.flash_base,binary)
    stack,reset = struct.unpack_from('<II',binary)
    uc.reg_write(a.UC_ARM_REG_XPSR,1<<24)
    uc.reg_write(a.UC_ARM_REG_SP,stack)
    other = target.ram_base+2048
    uc.reg_write(a.UC_ARM_REG_R7,other)
    uc.mem_write(other,struct.pack('<32I',*range(500,532)))
    entries = {}
    for label,addr in symbols.items():
        match = re.search(r'_\$\$_(BARE|FRAME)(\d+)\$',label)
        if match:
            entries[addr] = (match[1],int(match[2]))
    assert len(entries)==12
    returns = []
    pending = {}

    def record(cpu,pc,size,user):
        sp = cpu.reg_read(a.UC_ARM_REG_SP)
        if pc in entries:
            label,n = entries[pc]
            assert not pending and sp%8==0
            value, = struct.unpack('<I',cpu.mem_read(sp+4*(n-4),4))
            assert value==n+1
            r7 = cpu.reg_read(a.UC_ARM_REG_R7)
            assert r7==other
            pending[cpu.reg_read(a.UC_ARM_REG_LR)&~1] = label,n,sp,value,r7
        elif pc in pending:
            label,n,entry,expected,r7 = pending.pop(pc)
            assert sp==entry and cpu.reg_read(a.UC_ARM_REG_R7)==r7
            actual = cpu.reg_read(a.UC_ARM_REG_R0)
            assert actual==(500+n-4 if label=='BARE' and not patched else expected)
            returns.append(dict(routine=label+str(n),sp=sp,expected=expected,actual=actual))
            if len(returns)==12:
                cpu.emu_stop()

    uc.hook_add(bench.UC_HOOK_CODE,record)
    uc.emu_start(reset,0,count=100000)
    assert len(returns)==12 and len({r['routine'] for r in returns})==12 and not pending
    return returns


def exercise(out,target,patched):
    a = bench.arm
    asm = (out/'disasm.txt').read_text('ascii')
    binary = (out/'image.bin').read_bytes()
    symbols = {row[2]:int(row[0],16) for line in (out/'symbols.txt').read_text().splitlines()
               if len(row:=line.split())==3}
    sp = target.stack_top-256
    other = sp-1024
    stop = target.flash_base+target.flash_bytes-8
    results = []
    for n in INDEXES:
        for bare in (True,False):
            tag = ('BARE' if bare else 'FRAME')+str(n)
            symbol, = [s for s in symbols if '_$$_'+tag+'$' in s]
            code = asm.split('<'+symbol+'>:\n',1)[1].split('\n\n')[0]
            base = 'sp' if bare and patched else 'r7'
            assert f'ldr\tr0, [{base}, #{4*(n-4)}]' in code, code
            if bare:
                assert 'bx\tlr' in code and 'push' not in code and 'pop' not in code
            else:
                assert 'push\t{r7, lr}' in code and 'add\tr7, sp, #8' in code
            for seed in range(8):
                uc = bench.Uc(bench.UC_ARCH_ARM,bench.UC_MODE_THUMB|bench.UC_MODE_MCLASS)
                uc.ctl_set_cpu_model(a.UC_CPU_ARM_CORTEX_M0)
                uc.mem_map(target.flash_base,target.flash_bytes)
                uc.mem_map(target.ram_base,target.ram_bytes)
                uc.mem_write(target.flash_base,binary)
                uc.reg_write(a.UC_ARM_REG_XPSR,1<<24)
                uc.reg_write(a.UC_ARM_REG_SP,sp)
                uc.reg_write(a.UC_ARM_REG_LR,stop|1)
                saved = [0x51000000+i+seed*256 for i in range(12)]
                saved[7] = other
                for i,x in enumerate(saved):
                    uc.reg_write(a.UC_ARM_REG_R0+i,x)
                values = [0xA5100000+seed*256+i for i in range(32)]
                alt = [v ^ 0xff00ff00 for v in values]
                for addr,words in ((sp,values),(other,alt)):
                    uc.mem_write(addr,struct.pack('<32I',*words))
                uc.emu_start(symbols[symbol]|1,stop,count=150)
                assert uc.reg_read(a.UC_ARM_REG_PC)==stop and uc.reg_read(a.UC_ARM_REG_SP)==sp
                assert [uc.reg_read(a.UC_ARM_REG_R0+i) for i in range(4,12)]==saved[4:]
                for addr,words in ((sp,values),(other,alt)):
                    assert uc.mem_read(addr,128)==struct.pack('<32I',*words)
                got = uc.reg_read(a.UC_ARM_REG_R0)
                expected = values[n-4]
                assert got==(alt[n-4] if bare and not patched else expected)
                results.append(dict(tag=tag,seed=seed,offset=4*(n-4),actual=got,expected=expected))
    assert sum(r['actual']!=r['expected'] for r in results)==(0 if patched else 48)
    anchor = target.stack_top-128
    checks = [call(out,target,'READSP',[1],anchor-8),
              call(out,target,'FIVESP',[1,2,3,4,5],anchor-16),
              call(out,target,'NAMEDFIFTH',[1,2,3,4,0xF1234567],0xF1234567),
              call(out,target,'PASSFIFTH',[1,2,3,4,0x12345678],0x1234567B,check_nested=True)]
    return dict(bin=bench.sha(out/'image.bin'),assembly=bench.sha(out/'disasm.txt'),
                results=results,checks=checks,caller=caller(binary,symbols,target,patched))


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base',type=Path)
    base = parser.parse_args().base.resolve()
    work = Path(tempfile.mkdtemp(prefix='thumb-bare-',dir=ROOT/'build'))
    print(work,flush=True)
    bench.setup(work)
    from compat.targets import get_target
    import check_abi_record_spill as spill
    target = get_target('STM32G030F6')
    control = base/'bin/ppcrossarm.exe'
    old = bench.cli(control,target.name)
    meta = json.loads((old/'rtl-result.json').read_bytes())
    trial = compile_trial(work,base,DELTA,'compiler/arm/cpupara.pas')
    slots.export(work/'export',trial)
    gnu = bench.rtl['gnu_tools'](None)
    opts = dict(fpu=target.hardware_fpu,rtlFingerprint=meta['fingerprint'])
    with patch.multiple(spill,ROOT=work/'export',WORK=work,COMPILER=trial):
        rtl, info = spill.build_private_rtl(target,opts,gnu)
    assert info['inputs']['compilerSha256']==bench.sha(trial)
    (rtl/'compiler-args.json').write_bytes(bench.rtl['config'](info['inputs'],gnu,rtl))
    data = dict(control=bench.sha(control),trial=bench.sha(trial),patch=bench.sha(DELTA),
                hardwareTested=False,images={})
    ref = json.loads((ROOT/'reports/rtl-directory-20261213.json').read_bytes())
    for mode in ('debug','release'):
        out = bench.link(trial,rtl,work/'heap',target,mode,gnu)
        row = bench.execute(target,out)
        assert row['binSha256']==next(r['binSha256'] for r in ref['images']
                                      if r['target']==target.name and r['profile']==mode)
        row['entry'] = call(out,target,'SETMEMORYMANAGER',[target.ram_base+0x800],None)
        data['images']['heap-'+mode] = row
        for label,exe,units in [('before',control,old),('after',trial,rtl)]:
            with patch.object(bench,'SOURCE',program()):
                out = bench.link(exe,units,work/label,target,mode,gnu)
            data['images'][label+'-'+mode] = exercise(out,target,label=='after')
            print(label,mode,'verified',flush=True)
    (work/'verified.json').write_bytes((json.dumps(data,indent=2)+'\n').encode())


if __name__ == '__main__':
    main()

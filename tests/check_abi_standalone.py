"""SD21: build FPC from pinned Git objects and apply only our standalone patch."""
from pathlib import Path
import json
import tempfile

import check_abi_rebuild as replay


def configure(work):
    replay.work = work
    replay.dest = work/'head'
    replay.arm = replay.dest/'fpc-arm'
    replay.source = replay.dest/replay.vendor
    replay.compiler = replay.source/'compiler'


def control():
    replay.prepare()
    replay.validate()
    replay.rebuild(True,'base')
    replay.probe('base')
    return replay.results('base')


def apply_patch():
    import os
    import subprocess
    patch = replay.root/'fpc-arm/embedded-abi-compat.patch'
    normalized = replay.work/'input.patch'
    normalized.write_bytes(patch.read_bytes().replace(b'\r\n',b'\n'))
    names = ('options.pas','arm/cpupara.pas','arm/cgcpu.pas')
    paths = [replay.compiler/n for n in names]
    for path in paths:
        path.write_bytes(path.read_bytes().replace(b'\r\n',b'\n'))
    before = {n:replay.sha(p) for n,p in zip(names,paths)}
    env = dict(os.environ,GIT_CEILING_DIRECTORIES=str(replay.arm))
    for options in (['--check'],[]):
        subprocess.run(['git','apply','--no-index',*options,normalized],cwd=replay.source,env=env,check=True)
    after = {n:replay.sha(p) for n,p in zip(names,paths)}
    assert all(before[n]!=after[n] for n in names)
    return dict(patchSha256=replay.sha(normalized),before=before,after=after)


PASCAL = """unit PascalPair;
{$mode objfpc}
interface
type PData = ^TData;
     TData = record
       Values:array[0..3] of LongWord;
       Flag,Canary:Word;
     end;
function PascalCaller(Dst:PData):LongWord; cdecl;
implementation
function CSink(Dst:PData; X,Y,Z:LongWord; A:ShortInt; B:Byte;
               C:SmallInt; D:Word; var Flag:Word):LongWord; cdecl; external name 'CSink';
function PascalCaller(Dst:PData):LongWord; cdecl; public name 'PascalCaller';
begin
  Result:=CSink(Dst,11,22,33,-128,255,-32768,65535,Dst^.Flag) xor Dst^.Flag;
end;
end.
"""
C = """#include <stdint.h>
uint32_t CSink(uint32_t *dst, uint32_t x, uint32_t y, uint32_t z, int8_t a,
               uint8_t b, int16_t c, uint16_t d, uint16_t *flag) {
    dst[0]=a;
    dst[1]=b;
    dst[2]=c;
    dst[3]=d;
    *flag ^= 0x55AA;
    return x + y + z;
}
void CCaller(void) {}
"""


def literal_probe(stage):
    import struct
    import check_abi_gcc_calls as calls
    from unittest.mock import patch
    folder = replay.dest/'build'/('literals-'+stage)
    folder.mkdir()
    for name,text in (('PascalPair.pas',PASCAL),('CPair.c',C)):
        (folder/name).write_bytes(text.replace('\n','\r\n').encode('ascii'))
    gnu = Path(calls.apc.backend().tools({'root':replay.dest})['armGnuBin'])
    rows = []
    for name in calls.TARGETS:
        target = calls.get_target(name)
        rtl = replay.dest/'build'/('calls-'+stage)/'private-rtl'/f'{target.arch}-{target.hardware_fpu}'
        for profile in ('debug','release'):
            out = folder/name/profile
            with patch.object(calls,'WORK',folder):
                calls.compile_pair(gnu,out,target,profile,'eabi',rtl)
            symbols = {parts[2]:int(parts[0],16) for line in (out/'pair.symbols.txt').read_text().splitlines()
                       if len(parts:=line.split())==3}
            arm = calls.arm
            cpu = calls.Uc(calls.UC_ARCH_ARM,calls.UC_MODE_THUMB|calls.UC_MODE_MCLASS)
            cpu.ctl_set_cpu_model(calls.machine(target)['cpuModel'])
            ram,flash = target.ram_base,target.flash_base
            sp,stop,dst = ram+0x1FF8,flash+0xFF0,ram+0x100
            image = (out/'pair.bin').read_bytes()
            assert len(image)<0xF00
            cpu.mem_map(ram,0x2000)
            cpu.mem_map(flash,0x1000)
            cpu.mem_write(flash,image)
            expected = (0xFFFFFF80,255,0xFFFF8000,65535)
            trace = []

            def observe(uc,pc,size,user):
                entry = uc.reg_read(arm.UC_ARM_REG_SP)
                slots = struct.unpack('<5I',uc.mem_read(entry,20))
                assert slots[-1]==dst+16
                if stage=='base':
                    assert entry%8==(4 if profile=='release' else 0)
                    assert slots[:4]==tuple((fill*0x01010101 & ~mask) | (value & mask)
                                           for value,mask in zip(expected,(255,255,65535,65535)))
                else:
                    assert entry%8==0 and slots[:4]==expected, (name,profile,entry,slots)
                trace.append([entry,*slots])

            cpu.hook_add(calls.UC_HOOK_CODE,observe,begin=symbols['CSink'],end=symbols['CSink'])
            for fill in (0xA5,0x5A):
                cpu.mem_write(ram,bytes([fill])*0x2000)
                cpu.mem_write(dst+16,struct.pack('<HH',0x1234,0xC0DE))
                for reg,value in [(arm.UC_ARM_REG_XPSR,1<<24),(arm.UC_ARM_REG_SP,sp),
                                  (arm.UC_ARM_REG_LR,stop|1),(arm.UC_ARM_REG_R0,dst)]:
                    cpu.reg_write(reg,value)
                cpu.emu_start(symbols['PascalCaller']|1,stop,count=2000)
                assert cpu.reg_read(arm.UC_ARM_REG_PC)==stop and cpu.reg_read(arm.UC_ARM_REG_SP)==sp
                assert cpu.reg_read(arm.UC_ARM_REG_R0)==(66^0x1234^0x55AA)
                assert struct.unpack('<4IHH',cpu.mem_read(dst,20))==(*expected,0x1234^0x55AA,0xC0DE)
            assert len(trace)==2
            rows.append(dict(target=name,profile=profile,entrySpAndStack=trace,
                               binSha256=replay.sha(out/'pair.bin'),assemblySha256=replay.sha(out/'pair.disasm.txt')))
    return rows


def main():
    if not __debug__:
        raise SystemExit('Run Python with assertions enabled.')
    home = replay.root/'build/abi-stage-1112'
    home.mkdir(exist_ok=True,parents=True)
    configure(Path(tempfile.mkdtemp(prefix='repeat-',dir=home)))
    print(replay.work,flush=True)
    report = dict(commit=replay.head,hardwareTested=False,scriptSha256=replay.sha(Path(__file__)),
                  helperSha256=replay.sha(Path(replay.__file__)))
    report['control'] = control()
    report['upstream'] = json.loads((replay.dest/'upstream.lock.json').read_bytes())['fpc']['commit']
    report['basePatchSha256'] = replay.sha(replay.arm/'fpc-3.2.2-g030.patch')
    report['bootstrapSha256'] = replay.sha(replay.arm/'bootstrap/ppc386.exe')
    report['controlLiterals'] = literal_probe('base')
    report['changes'] = apply_patch()
    replay.rebuild(False,'standalone')
    replay.probe('standalone')
    report['standalone'] = replay.results('standalone')
    report['standaloneLiterals'] = literal_probe('standalone')
    result = replay.work/'comparison.json'
    result.write_bytes((json.dumps(report,indent=2)+'\n').encode())
    print(result)


if __name__ == '__main__':
    main()

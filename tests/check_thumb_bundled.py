"""Verify the paired Thumb-1 fixes as delivered by the standalone builder."""
import argparse
import json
from pathlib import Path
import shutil
import tempfile
from unittest.mock import patch

from check_thumb_bare_args import bench, exercise, program, call


def source(n, kind, op):
    args = ','.join(f'x{i}' for i in range(n))
    values = ','.join(str(i) for i in range(n))
    return f"""program EabiHeap;
{{$mode objfpc}}{{$H-}}
var Answer:LongWord;
function SelectArg({args}:LongWord; v:{kind}): LongWord; cdecl; assembler; nostackframe;
asm
 {op} r0,v
end;
begin
 Answer:=SelectArg({values},13);
 while True do;
end.
"""


def high_offsets(exe, rtl, work, t, gnu):
    """Check word operands beyond the low-register base limit, from reset."""
    rows = []
    a = bench.arm
    for n in (36, 132, 254):
        offset = (n-4)*4
        for mode in ('debug','release'):
            with patch.object(bench,'SOURCE',source(n,'LongWord','ldr')):
                out = bench.link(exe,rtl,work/str(n),t,mode,gnu)
            dis = (out/'disasm.txt').read_text('ascii').split('SELECTARG$',1)[1].split('>:',1)[1]
            assert f'ldr\tr0, [sp, #{offset}]' in dis.split('\n\n')[0]
            entry, = [int(line.split()[0],16) for line in (out/'symbols.txt').read_text().splitlines()
                      if '_$$_SELECTARG$' in line]
            b = (out/'image.bin').read_bytes()
            uc = bench.Uc(bench.UC_ARCH_ARM,bench.UC_MODE_THUMB|bench.UC_MODE_MCLASS)
            uc.ctl_set_cpu_model(a.UC_CPU_ARM_CORTEX_M0)
            uc.mem_map(t.flash_base,t.flash_bytes)
            uc.mem_map(t.ram_base,t.ram_bytes)
            uc.mem_map(0xe000e000,0x2000)
            uc.mem_write(t.flash_base,b)
            uc.reg_write(a.UC_ARM_REG_XPSR,1<<24)
            uc.reg_write(a.UC_ARM_REG_SP,t.stack_top)
            uc.emu_start(int.from_bytes(b[4:8],'little'),entry,count=50000)
            assert uc.reg_read(a.UC_ARM_REG_PC)==entry
            sp = uc.reg_read(a.UC_ARM_REG_SP)
            assert sp%8==0 and int.from_bytes(uc.mem_read(sp+offset,4),'little')==13
            pc = uc.reg_read(a.UC_ARM_REG_LR)&~1
            uc.emu_start(entry|1,pc,count=10)
            assert uc.reg_read(a.UC_ARM_REG_PC)==pc and uc.reg_read(a.UC_ARM_REG_SP)==sp
            assert uc.reg_read(a.UC_ARM_REG_R0)==13
            rows.append(dict(mode=mode,offset=offset,sp=sp,sha256=bench.sha(out/'image.bin')))
    return rows


def verify(exe, work, t, gnu):
    meta = json.loads(exe.with_name('build.json').read_bytes())
    assert meta['thumbBareArgs'] is True
    rtl = bench.cli(exe,t.name)
    print(exe,rtl,flush=True)
    data = dict(compiler=bench.sha(exe),units=str(rtl),images={},rejected=[])
    assert bench.cli(exe,t.name,'--verify',rtl)==rtl
    fake = work/'ppcrossarm.exe'
    shutil.copyfile(exe,fake)
    for item in ('BARE_PATCH','WIDTH_PATCH','thumbBareArgs','old'):
        stamp = dict(meta,patchSha256=dict(meta['patchSha256']))
        expected = 'Compiler source or patch mismatch'
        if item=='thumbBareArgs':
            del stamp[item]
        elif item=='old':
            stamp['builderSha256'] = bench.rtl['LINK_COMPILER_BUILDER']
            expected = 'Incompatible Thumb frameless selection'
        else:
            del stamp['patchSha256'][bench.rtl['tools'][item]]
        (work/'build.json').write_text(json.dumps(stamp),encoding='ascii')
        data['rejected'].append(bench.cli(fake,t.name,'--verify',rtl,fail=expected))
    for mode in ('debug','release'):
        with patch.object(bench,'SOURCE',program()):
            out = bench.link(exe,rtl,work/'calls',t,mode,gnu)
        row = exercise(out,t,True)
        heap = bench.link(exe,rtl,work/'heap',t,mode,gnu)
        row['entry'] = call(heap,t,'SETMEMORYMANAGER',[t.ram_base+0x800],None)
        row['heap'] = bench.execute(t,heap)
        ref = json.loads((bench.ROOT/'reports/rtl-directory-20261213.json').read_bytes())
        assert row['heap']['binSha256']==next(r['binSha256'] for r in ref['images']
                                              if r['target']==t.name and r['profile']==mode)
        data['images'][mode] = row
        for op,kind in [('ldrb','Byte'),('ldrh','Word'),('strb','Byte'),('strh','Word')]:
            with patch.object(bench,'SOURCE',source(4,kind,op)):
                try:
                    bench.link(exe,rtl,work/op,t,mode,gnu)
                except RuntimeError as err:
                    assert 'EabiHeap.pas(6,2)' in str(err) and 'Thumb-1 SP-relative' in str(err), err
                    assert not (work/op/t.name/mode/'EabiHeap.elf').exists()
                    data['rejected'].append(mode+'-'+op)
                else:
                    raise AssertionError(op)
        print(mode,len(row['results']),len(row['caller']),flush=True)
    data['offsets'] = high_offsets(exe,rtl,work,t,gnu)
    return data


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('compiler',type=Path,nargs='+')
    options = parser.parse_args()
    work = Path(tempfile.mkdtemp(prefix='bundled-args-',dir=bench.ROOT/'build'))
    print(work,flush=True)
    bench.setup(work)
    from compat.targets import get_target
    target = get_target('STM32G030F6')
    rows = []
    for i,exe in enumerate(options.compiler):
        folder = work/str(i)
        folder.mkdir()
        rows.append(verify(exe.resolve(),folder,target,bench.rtl['gnu_tools'](None)))
    assert all(r['images']==rows[0]['images'] for r in rows)
    (work/'verified.json').write_bytes((json.dumps(dict(hardwareTested=False,rows=rows),indent=2)+'\n').encode())


if __name__ == '__main__':
    main()

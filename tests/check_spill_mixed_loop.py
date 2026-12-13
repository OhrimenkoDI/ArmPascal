"""D193. Differential check of integer spills with live values across a backedge."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TARGETS = ('STM32F401CC', 'STM32F401RC', 'STM32G030F6', 'STM32F103RB', 'STM32F401RE',
           'STM32F405RG', 'STM32F407VG', 'STM32F767ZI', 'STM32H743VI', 'STM32H723ZG')


def source():
    ids = ['Value%02d' % i for i in range(18)]
    lines = ['program LiveLoop;', 'var Results:array[0..54] of DWord;',
             'function Mix(V,D:DWord):DWord;', 'begin Result:=(V xor D)+7; end;',
             'procedure Compute(Seed,Offset:Word);', 'var Step:Word;']
    for i, kind in enumerate(('Byte','Word','DWord')):
        lines.append('    '+','.join(ids[i::3])+':'+kind+';')
    lines.append('begin')
    for i, name in enumerate(ids):
        lines.append('  %s:=Seed+%d;' % (name, i*23))
    lines.extend(['  for Step:=1 to 5 do','  begin'])
    for j in range(8):
        for i, name in enumerate(ids):
            other = ids[(i+7)%18]
            if j in (2,6) and i%3==j%3:
                lines.extend(['    if ((%s+Step) and 1)=0 then' % other,
                              '      %s:=Mix(%s,Step+%d)' % (name,name,j*41+i),
                              '    else',
                              '      %s:=Mix(%s,Step+%d);' % (name,name,j*17+i)])
            else:
                lines.append('    %s:=Mix(%s,Step+%d)+%s;' % (name,name,j*29+i,other))
    lines.append('  end;')
    for i,name in enumerate(ids):
        lines.append('  Results[Offset+%d]:=%s;' % (i,name))
    lines.extend(['end;','begin','  Compute(11,0);','  Compute(312,18);','  Compute(65000,36);',
                  '  Results[54]:=$600D1340;', '  while true do;', 'end.'])
    return ('\r\n'.join(lines)+'\r\n').encode('ascii')


def oracle():
    result = []
    masks = (255,65535,4294967295)*6
    branches = set()
    for seed in (11,312,65000):
        x = [(seed+i*23)&mask for i,mask in enumerate(masks)]
        for step in range(1,6):
            for j in range(8):
                for i,mask in enumerate(masks):
                    other = x[(i+7)%18]
                    if j in (2,6) and i%3==j%3:
                        odd = (other+step)&1
                        branches.add(odd)
                        delta,add = step+j*(17 if odd else 41)+i,0
                    else:
                        delta,add = step+j*29+i,other
                    x[i] = ((x[i]^delta)+7+add)&mask
        result.extend(x)
    assert branches=={0,1}
    return result


def probe():
    sys.path[:0] = [str(Path.cwd()), 'tests', 'tmp/testdeps']
    import apc
    from compat.targets import get_target
    from arm_emulator import execute_target
    from run_shadowed_callbacks import digest
    from unicorn import Uc, UC_HOOK_CODE
    from unittest.mock import patch
    work = Path.cwd()/'build/mixed'
    work.mkdir(parents=True)
    pas = work/'LiveLoop.mpas'
    pas.write_bytes(source())
    rows = {}
    for cpu in TARGETS:
        target = get_target(cpu)
        rows[cpu] = {}
        for profile in ('debug','release'):
            out = work/cpu/profile
            info = apc.build(pas,[],out,profile,target=cpu)
            asm = (out/'LiveLoop.disasm.txt').read_text('ascii')
            address, = re.findall(r'(?m)^(\w+) <P\$LIVELOOP_\$\$_MIX\$[^>]+>:',asm)
            calls = len(re.findall(r'\bbl(?:\.w)?\s+\w+ <P\$LIVELOOP_\$\$_MIX\$',asm))
            assert calls==156, calls
            hits = 0
            start = Uc.emu_start
            def record(*args):
                nonlocal hits
                hits += 1
            def run(obj,*args,**kwargs):
                obj.hook_add(UC_HOOK_CODE,record,begin=int(address,16),end=int(address,16))
                return start(obj,*args,**kwargs)
            with patch.object(Uc,'emu_start',run):
                values,stats = execute_target(out,'LiveLoop',54,0x600D1340,target)
            assert values==oracle() and hits==2160,(values,hits)
            assert digest(out/'LiveLoop.bin')==info['sha256']
            rows[cpu][profile] = dict(compiler=info['compilerSha256'],sha256=info['sha256'],source=digest(pas),
                stack=stats['observedStackBytes'],flash=info['flashBytes'],calls=hits,checks=len(values))
            (work/'rows.json').write_text(json.dumps(rows,indent=2))


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    if sys.argv[1:]==['--worker']:
        return probe()
    import check_spill_slots as slots
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pair',type=Path,help='directory from tests/check_spill_slots.py')
    pair = parser.parse_args().pair.resolve()
    prior = json.loads((ROOT/'reports/spill-slots-20261213.json').read_bytes())
    assert prior['patch']==slots.builder.sha(ROOT/'fpc-arm/embedded-spill-slots.patch')
    work = Path(tempfile.mkdtemp(prefix='mixed-',dir=ROOT/'build'))
    print(work,flush=True)
    result = dict(hardwareTested=False,expected=oracle(),patch=prior['patch'],export=slots.REV)
    for stage in ('control','trial'):
        exe = pair/stage/'fpc-arm/source/compiler/ppcrossarm.exe'
        fingerprint = slots.builder.sha(exe)
        assert fingerprint==prior[stage]['STM32F401CC']['release']['compiler']
        dest = work/stage
        slots.export(dest,exe)
        with (work/(stage+'.log')).open('wb') as log:
            subprocess.run([sys.executable,'-u','-B',Path(__file__).resolve(),'--worker'],cwd=dest,
                           check=True,stdout=log,stderr=subprocess.STDOUT)
        rows = json.loads((dest/'build/mixed/rows.json').read_bytes())
        assert all(row['compiler']==fingerprint for modes in rows.values() for row in modes.values())
        result[stage]=rows
    for cpu in TARGETS:
        a,b = (result[k][cpu] for k in ('control','trial'))
        assert a['debug']['sha256']==b['debug']['sha256']
        assert a['release']['source']==b['release']['source']
        print(cpu,a['release']['stack'],b['release']['stack'])
    (work/'verified.json').write_bytes((json.dumps(result,indent=2)+'\n').encode())


if __name__ == '__main__':
    main()

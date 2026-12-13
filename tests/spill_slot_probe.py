"""Neutral D193 checks. Run by check_spill_slots.py from each clean export."""
from pathlib import Path
import sys,json,re
from unittest.mock import patch
from contextlib import nullcontext
sys.path[:0] = [str(Path.cwd()), 'tests', 'tmp/testdeps']
import run_long_shadow as probe
from compat import armbuild
from compat.targets import get_target

def branches(work, target, profile):
    """Keep 20 values live across branches, loop backedges and repeated calls."""
    names = ['Cell%02d' % i for i in range(20)]
    lines = ['program BranchPressure;', 'var Results:array[0..60] of DWord;',
             'function Mix(V:Word; D:Word):Word;',
             'begin Result:=(V xor D)+7; end;',
             'procedure Compute(Seed:Word; Offset:Word);',
             'var '+','.join(names)+':Word;', '    Step:Word;', 'begin']
    for i, name in enumerate(names):
        lines.append('  %s:=Seed+%d;' % (name, 19*i))
    lines.extend(['  for Step:=1 to 7 do', '  begin'])
    for i, name in enumerate(names):
        other = names[(i+7)%20]
        lines.extend(['    if ((%s+Step) and 1)=0 then' % other,
                      '      %s:=Mix(%s,Step+%d)' % (name, name, 5*i),
                      '    else',
                      '      %s:=Mix(%s,Step+%d)+2;' % (name, name, 3*i+1)])
    lines.append('  end;')
    for i, name in enumerate(names):
        lines.append('  Results[Offset+%d]:=%s;' % (i, name))
    lines.extend(['end;', 'begin', '  Compute(5,0);', '  Compute(420,20);', '  Compute(777,40);',
                  '  Results[60]:=$600D1132;', '  while true do;', 'end.'])
    expected = []
    for seed in (5,420,777):
        data = [seed+19*i for i in range(20)]
        for step in range(1,8):
            for i in range(20):
                odd = (data[(i+7)%20]+step) % 2
                delta = (3*i+1 if odd else 5*i)+step
                data[i] = (data[i] ^ delta)+7+2*odd
        expected.extend(data)
    source = work/'BranchPressure.mpas'
    source.parent.mkdir(parents=True,exist_ok=True)
    source.write_bytes(('\r\n'.join(lines)+'\r\n').encode('ascii'))
    out = work/target.name/profile
    meta = probe.apc.build(source, [], out, profile, target=target.name)
    assert meta['sha256'] == probe.digest(out/'BranchPressure.bin')
    code = (out/'BranchPressure.disasm.txt').read_text('ascii')
    calls = len(re.findall(r'\bbl(?:\.w)?\s+\w+ <P\$BRANCHPRESSURE_\$\$_MIX\$', code))
    assert calls == 40, calls
    values, stats = probe.execute_target(out, 'BranchPressure', 60, 0x600D1132, target)
    assert values == expected, values
    return dict(sha256=meta['sha256'], compiler=meta['compilerSha256'], checks=len(values),
                observedStackBytes=stats['observedStackBytes'], flash=meta['flashBytes'],
                source=probe.digest(source), callSites=calls)


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    base=Path.cwd()/'build/test'
    rows={}
    for name,opts in [('release',None),('debug',None),('no-regvar',('-O2','-OoNOREGVAR')),('opt3',('-O3',))]:
        work=base/name
        with patch.object(probe,'WORK',work):
            files=probe.generate()
            for cpu in probe.TARGETS:
                if opts and cpu == 'STM32G030F6':
                    continue  # This CPU has its own optimization flags in the G030 backend.
                target=get_target(cpu)
                mode=name if opts is None else 'release'
                with patch.object(armbuild,'optimization_flags',return_value=opts) if opts else nullcontext():
                    row=probe.image(files,target,mode)
                code=(work/cpu/mode/'ShadowFn.disasm.txt').read_text('ascii')
                pick=code.split('_LOCALPICK$PBYTE$WORD$$BYTE>:\n')[1].split('\n\n')[0]
                row['frame']=sum(map(int,re.findall(r'\bsub(?:\.w)?\s+sp,\s*(?:sp,\s*)?#(\d+)',pick)))
                row['spOffsets']=len(set(re.findall(r'\[sp,\s*#(\d+)\]',pick)))
                print(name,cpu,row['flash'],row['observedStackBytes'],row['frame'],row['spOffsets'],flush=True)
                rows.setdefault(cpu,{})[name]=row
                if opts is None:
                    rows[cpu]['branches-'+mode]=branches(base/'branches',target,mode)
        (base/'results.json').write_text(json.dumps(rows,indent=2))


if __name__ == '__main__':
    main()

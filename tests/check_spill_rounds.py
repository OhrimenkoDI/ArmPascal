"""Trace register allocation rounds in an isolated D193 compiler build."""
import argparse
import json
from pathlib import Path
from private_arm_trial import compile_trial
import subprocess
import tempfile
from unittest.mock import patch

import check_spill_slots as slots
import check_abi_gcc_calls as gcc
import spill_pressure as probe

ROOT = slots.ROOT
TARGETS = ('STM32G030F6','STM32F401CC','STM32F401RC','STM32F103RB','STM32F767ZI','STM32H743VI')


def instrument(unit):
    body = unit.read_bytes().decode('latin1')
    for before,after in [
        ('          determine_spill_registers(list,headertai);',
         """          determine_spill_registers(list,headertai);
          if regtype=R_INTREGISTER then
            writeln('APCRound ',current_procinfo.procdef.mangledname,' ',spillingcounter+1,' ',spillednodes.length);"""),
        ('                  ranges[r].shared:=true;',
         """                  ranges[r].shared:=true;
                  writeln('APCShare ',r,' ',slot);""")]:
        assert body.count(before)==1
        body = body.replace(before,after)
    unit.write_bytes(body.encode('latin1'))


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base',type=Path)
    args = parser.parse_args()
    work = Path(tempfile.mkdtemp(prefix='rounds-',dir=ROOT/'build'))
    print(work,flush=True)
    diff = ROOT/'fpc-arm/embedded-spill-slots.patch'
    record = json.loads((ROOT/'reports/spill-pair-d195-20261213.json').read_bytes())
    assert gcc.sha(diff)==record['spillPatch']
    exe = compile_trial(work,args.base.resolve(),diff,'compiler/rgobj.pas',instrument=instrument)
    slots.export(work/'export',exe)
    gnu = Path(gcc.apc.backend().tools({'root':ROOT})['armGnuBin'])
    ref = json.loads((ROOT/'reports/spill-nested-20261213.json').read_bytes())
    assert gcc.sha(gnu/'arm-none-eabi-gcc.exe')==ref['gcc']
    for name,text in (('CPair.c',gcc.C_SOURCE+probe.C_STEP),('PascalPair.pas',probe.pascal(True))):
        (work/name).write_bytes(text.replace('\n','\r\n').encode('ascii'))
    report = dict(compiler=gcc.sha(exe),hardwareTested=False,rows={})
    rtl = {}
    pinned = json.loads((work/'export/upstream.lock.json').read_bytes())['fpc']['commit']
    with patch.object(gcc,'WORK',work), patch.multiple(gcc.spill,ROOT=work/'export',WORK=work,COMPILER=exe):
        for name in TARGETS:
            target = gcc.get_target(name)
            key = target.arch, target.hardware_fpu
            if key not in rtl:
                info = dict(fpu=key[1],rtlFingerprint='upstream-'+pinned)
                rtl[key] = gcc.spill.build_private_rtl(target,info,gnu)[0]
            for mode in ('debug','release'):
                out = work/name/mode
                run = subprocess.run
                def traced(cmd,**options):
                    result = run(cmd,**options)
                    if Path(cmd[0])==exe:
                        (out/'allocation.log').write_text(result.stdout+result.stderr)
                    return result
                with patch.object(subprocess,'run',traced):
                    gcc.compile_pair(gnu,out,target,mode,'eabi',rtl[key])
                row = probe.observe(out,target,True)
                assert row==ref['trial'][name+'-'+mode], (name,mode,row)
                rounds = []
                caller = False
                for line in (out/'allocation.log').read_text().splitlines():
                    if line.startswith('APCRound '):
                        _,label,index,count = line.split()
                        caller = 'PASCALCALLER' in label.upper()
                        if caller:
                            assert int(index)==len(rounds)+1
                            rounds.append(dict(spilled=int(count),shared=0))
                    elif caller and line.startswith('APCShare '):
                        rounds[-1]['shared'] += 1
                print(name,mode,rounds,flush=True)
                assert rounds and (sum(i['shared'] for i in rounds)>0)==(mode=='release')
                report['rows'][name+'-'+mode] = dict(rounds=rounds,**row)
    # Require real reuse on the second spilling round, not just another scan.
    for cpu in ('STM32F401CC','STM32F401RC'):
        rounds = report['rows'][cpu+'-release']['rounds']
        assert len(rounds)>=3 and rounds[1]['shared']>0 and rounds[-1]['spilled']==0
    (work/'verified.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())


if __name__ == '__main__':
    main()

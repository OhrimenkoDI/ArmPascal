"""Check FPC's own embedded linker with absolute -FE paths containing spaces."""
import argparse
from dataclasses import replace
import json
from pathlib import Path
import subprocess
import tempfile
from unittest.mock import patch

import check_abi_rtl as bench
import check_spill_slots as slots
from private_arm_trial import compile_trial

ROOT = bench.ROOT
DIFF = ROOT/'fpc-arm/embedded-objcopy-paths.patch'


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base',type=Path)
    base = parser.parse_args().base.resolve()
    work = Path(tempfile.mkdtemp(prefix='objcopy-',dir=ROOT/'build'))
    print(work,flush=True)
    bench.setup(work)
    from compat.targets import get_target
    import check_abi_record_spill as spill
    control = base/'bin/ppcrossarm.exe'
    trial = compile_trial(work,base,DIFF,'compiler/systems/t_embed.pas')
    slots.export(work/'export',trial)
    gnu = bench.rtl['gnu_tools'](None)
    ref = json.loads((ROOT/'reports/rtl-directory-20261213.json').read_bytes())
    assert bench.sha(control)==ref['compilerSha256']
    rows = []
    for name in ('STM32G030F6','STM32F401CC','STM32H743VI'):
        target = get_target(name)
        target = replace(target,fpu=target.hardware_fpu)
        old = bench.cli(control,name)
        stamp = json.loads((old/'rtl-result.json').read_bytes())
        options = dict(fpu=target.hardware_fpu,rtlFingerprint=stamp['fingerprint'])
        with patch.multiple(spill,ROOT=work/'export',WORK=work,COMPILER=trial):
            rtl, info = spill.build_private_rtl(target,options,gnu)
        assert info['inputs']['compilerSha256']==bench.sha(trial)
        (rtl/'compiler-args.json').write_bytes(bench.rtl['config'](info['inputs'],gnu,rtl))
        for mode in ('debug','release'):
            fail = work/'unpatched path'
            try:
                bench.link(control,old,fail,target,mode,gnu)
            except RuntimeError as err:
                assert 'objcopy' in str(err) and 'Usage:' in str(err),str(err)[:300]
                assert (fail/name/mode/'EabiHeap.elf').is_file()
            else:
                raise AssertionError('Expected absolute output path failure')
            expected, = [r for r in ref['images'] if r['target']==name and r['profile']==mode]
            for folder in ('plain','path with spaces'):
                out = bench.link(trial,rtl,work/folder,target,mode,gnu)
                row = bench.execute(target,out)
                assert row['binSha256']==expected['binSha256']==bench.sha(out/'EabiHeap.bin')
                subprocess.run([gnu/'arm-none-eabi-objcopy.exe','-I','ihex','-O','binary','EabiHeap.hex','fromhex.bin'],
                               cwd=out,check=True)
                assert bench.sha(out/'fromhex.bin')==row['binSha256']
                print(name,mode,folder,row['bytes'],flush=True)
                rows.append(dict(folder=folder,**row))
    data = dict(hardwareTested=False,control=bench.sha(control),trial=bench.sha(trial),
                patch=bench.sha(DIFF),expectedFailures=len(rows)//2,rows=rows)
    (work/'verified.json').write_bytes((json.dumps(data,indent=2)+'\n').encode())


if __name__ == '__main__':
    main()

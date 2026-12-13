"""Verify the independently built objcopy variant, default D195 and prior RTL."""
import argparse
from dataclasses import replace
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

import check_abi_rtl as bench
from check_thumb_frame import call


def read(path):
    return json.loads(path.read_bytes())


def reject_mixed_metadata(work, exe, units):
    fake = work/'ppcrossarm.exe'
    shutil.copyfile(exe, fake)
    failures = []
    for case in ('no-selection', 'wrong-type', 'old-builder', 'missing', 'wrong-hash', 'extra'):
        data = read(exe.with_name('build.json'))
        key = bench.rtl['tools']['OBJCOPY_PATCH']
        message = 'Compiler source or patch mismatch'
        if case == 'no-selection':
            del data['objcopyPaths']
        elif case == 'wrong-type':
            data['objcopyPaths'] = 1
            message = 'Incompatible objcopy paths selection'
        elif case == 'old-builder':
            data['builderSha256'] = bench.rtl['D195_COMPILER_BUILDER']
            message = 'Incompatible objcopy paths selection'
        elif case == 'missing':
            del data['patchSha256'][key]
        elif case == 'wrong-hash':
            data['patchSha256'][key] = '0'*64
        else:
            data['patchSha256']['other.patch'] = '0'*64
        (work/'build.json').write_text(json.dumps(data),encoding='ascii')
        failures.append(bench.cli(fake,'STM32G030F6','--verify',units,fail=message))
    return failures


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('compiler','default','previous','previous-rtl'):
        parser.add_argument('--'+name,required=True,type=Path)
    args = parser.parse_args()
    exe, default, prior, retained = (v.resolve() for v in
        (args.compiler, args.default, args.previous, args.previous_rtl))
    work = Path(tempfile.mkdtemp(prefix='bundles-',dir=bench.ROOT/'build'))
    print(work, flush=True)
    bench.setup(work)
    from compat.targets import get_target
    gnu = bench.rtl['gnu_tools'](None)
    ref = read(bench.ROOT/'reports/rtl-directory-20261213.json')
    cpu = 'STM32G030F6'
    assert read(prior.with_name('build.json'))['builderSha256']==bench.rtl['D195_COMPILER_BUILDER']
    assert read(retained/'rtl-result.json')['inputs']['builderSha256']==bench.rtl['D195_RTL_BUILDER']
    assert bench.cli(prior,cpu,'--verify',retained)==retained
    old = read(prior.with_name('build.json'))['patchSha256']
    assert read(default.with_name('build.json'))['patchSha256']==old
    key = bench.rtl['tools']['OBJCOPY_PATCH']
    expected = {**old, key:bench.rtl['tools']['OBJCOPY_SHA256']}
    assert read(exe.with_name('build.json'))['patchSha256']==expected
    result = dict(hardwareTested=False, compiler=bench.sha(exe), default=bench.sha(default),
                  previous=bench.sha(prior), retainedRtl=bench.sha(retained/'rtl-result.json'), images=[])
    for name in (cpu,'STM32F401CC','STM32H743VI'):
        t = get_target(name)
        target = replace(t,fpu=t.hardware_fpu)
        units = bench.cli(exe,name)
        control = bench.cli(default,name)
        if name == cpu:
            result['rejected'] = reject_mixed_metadata(work,exe,units)
            result['rejected'].append(bench.cli(exe,cpu,'--verify',retained,
                fail='RTL compiler, ABI, architecture or FPU mismatch'))
        for profile in ('debug','release'):
            reference, = [r for r in ref['images'] if r['target']==name and r['profile']==profile]
            variants = [('default',default,control),('image with spaces',exe,units)]
            if name == cpu:
                variants.append(('retained',prior,retained))
            for folder,compiler,runtime in variants:
                out = bench.link(compiler,runtime,work/folder,target,profile,gnu)
                row = bench.execute(target,out)
                subprocess.run([gnu/'arm-none-eabi-objcopy.exe','-I','ihex','-O','binary',
                                'EabiHeap.hex','decoded.bin'],cwd=out,check=True)
                assert row['binSha256']==reference['binSha256']==bench.sha(out/'EabiHeap.bin')
                assert bench.sha(out/'decoded.bin')==row['binSha256']
                assert '-FE'+str(out) in read(out/'commands.json')[2]
                if name == cpu:
                    row['entry'] = call(out,t,'SETMEMORYMANAGER',[t.ram_base+0x800],None)
                result['images'].append(dict(folder=folder,**row))
                print(name,profile,folder,row['bytes'],flush=True)
    (work/'verified.json').write_bytes((json.dumps(result,indent=2)+'\n').encode())


if __name__ == '__main__':
    main()

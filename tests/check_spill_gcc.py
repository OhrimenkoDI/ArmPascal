"""Exercise the D195 control and D193 candidate against GCC with explicit EABI."""
import argparse
import json
from pathlib import Path
import tempfile
from unittest.mock import patch

import check_abi_gcc_calls as gcc
import check_spill_slots as slots
from spill_comparison import verify_pair

ROOT = slots.ROOT
TARGETS = ('STM32G030F6', 'STM32F401CC', 'STM32F401RC', 'STM32F103RB',
           'STM32F767ZI', 'STM32H743VI')
DIRECTIONS = (('PascalCaller','CSink'), ('CCaller','PascalSink'))


def exercise(stage, folder, compiler, fingerprint, gnu, pressure):
    slots.export(folder,compiler)
    exe = folder/'fpc-arm/source/compiler/ppcrossarm.exe'
    assert gcc.sha(exe)==fingerprint
    pinned = json.loads((folder/'upstream.lock.json').read_bytes())['fpc']['commit']
    work = folder/'build'
    work.mkdir()
    c_text, pas_text = gcc.C_SOURCE, gcc.PASCAL
    if pressure:
        import spill_pressure as stress
        c_text += stress.C_STEP
        pas_text = stress.pascal(pressure=='nested')
    for name,text in (('CPair.c',c_text), ('PascalPair.pas',pas_text)):
        (work/name).write_bytes(text.replace('\n','\r\n').encode('ascii'))
    runtimes, rows = {}, {}
    with patch.object(gcc,'WORK',work), patch.multiple(gcc.spill,ROOT=folder,WORK=work,COMPILER=exe):
        for name in TARGETS:
            target = gcc.get_target(name)
            key = target.arch, target.hardware_fpu
            if key not in runtimes:
                info = dict(fpu=key[1],rtlFingerprint='upstream-'+pinned)
                runtimes[key] = gcc.spill.build_private_rtl(target,info,gnu)
            rtl, stamp = runtimes[key]
            assert stamp['inputs']['abiFlag']=='-CaEABI'
            assert stamp['inputs']['compilerSha256']==fingerprint
            for profile in ('debug','release'):
                print(stage,name,profile,flush=True)
                out = work/name/profile
                assert all(gcc.sha(rtl/k)==v for k,v in stamp['artifacts'].items())
                gcc.compile_pair(gnu,out,target,profile,'eabi',rtl)
                if pressure:
                    rows[name+'-'+profile] = stress.observe(out,target,pressure=='nested')
                    continue
                traces = [gcc.observe(out,target,'eabi',*pair) for pair in DIRECTIONS]
                (out/'traces.json').write_text(json.dumps(traces,indent=2))
                for tr in traces:
                    assert tr['calls']==2*len(gcc.samples())
                    tr.pop('trace')
                hashes = {k:gcc.sha(out/k) for k in ('CPair.o','PascalPair.o','pair.bin',
                                                      'pair.disasm.txt','traces.json')}
                rows[name+'-'+profile] = dict(hashes=hashes, directions=traces)
    assert gcc.sha(exe)==fingerprint
    return rows


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pair',type=Path)
    parser.add_argument('--pressure', nargs='?', const='word', choices=('word','nested'))
    args = parser.parse_args()
    parent = args.pair.resolve()
    compilers = {s:parent/s/'fpc-arm/source/compiler/ppcrossarm.exe' for s in ('control','trial')}
    digests = {s:gcc.sha(exe) for s,exe in compilers.items()}
    verify_pair(digests,slots.REV,gcc.sha(ROOT/'fpc-arm/embedded-spill-slots.patch'))
    ref = json.loads((ROOT/'reports/spill-pair-d195-20261213.json').read_bytes())
    assert all(digests[k]==ref[k]['compiler'] for k in compilers), 'Needs the D195 pair'
    gnu = Path(gcc.apc.backend().tools({'root':ROOT})['armGnuBin'])
    work = Path(tempfile.mkdtemp(prefix='eabi-gcc-',dir=ROOT/'build'))
    print(work,flush=True)
    data = dict(hardwareTested=False,compilers=digests,gcc=gcc.sha(gnu/'arm-none-eabi-gcc.exe'),
                engine=gcc.engine_info()['dllSha256'],export=slots.REV)
    for stage,exe in compilers.items():
        rows = exercise(stage,work/stage,exe,digests[stage],gnu,args.pressure)
        if args.pressure:
            data[stage] = rows
        elif stage=='control':
            data['rows'] = rows
        else:
            assert data['rows']==rows, [k for k in rows if data['rows'][k]!=rows[k]]
    if args.pressure:
        for name in TARGETS:
            debug, release = name+'-debug', name+'-release'
            assert data['control'][debug]==data['trial'][debug]
            print(name,data['control'][release]['depthAtCStep'],data['trial'][release]['depthAtCStep'])
            assert data['control'][release]['depthAtCStep']>data['trial'][release]['depthAtCStep']
    (work/'verified.json').write_bytes((json.dumps(data,indent=2)+'\n').encode())


if __name__ == '__main__':
    main()

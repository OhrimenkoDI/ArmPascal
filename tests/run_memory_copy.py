"""Memory-copy compatibility and the unchanged ControllerFinite routine."""
import json
import hashlib
import compare_targets as native
from record_memory_copy import expected_values,fnv
from run_record_strings import native_values
from arm_emulator import execute_target
from emulator_version import engine_info
from compat.targets import TARGETS
import apc

ROOT=native.ROOT
WORK=ROOT/'build/memory-copy-tests'


def semantics_expected():
    source=bytes((i*13+7)&255 for i in range(32));result=[]
    for mode in range(6):
        data=bytearray(source)
        if mode<3:
            src,dest,count=[(0,1,7),(1,0,7),(0,0,17)][mode]
            for i in range(count):data[dest+i]=data[src+i]
        else:
            data[:]=bytes([165])*32;count=[0,1,7][mode-3]
            data[:count]=source[:count]
        result.append(fnv(data))
    return result+[fnv(source)]


def main():
    baseline_path=ROOT/'reports/memory-copy-oracle.json';baseline=json.loads(baseline_path.read_text())
    assert baseline['status']=='passed native observation'
    snapshot=ROOT/'legacy-snapshots/autonomy-20261206/RoketPas/ControlRC/uControllerMath.mpas'
    data=snapshot.read_bytes()
    assert hashlib.sha256(data).hexdigest()=='8dc3dba8a2d8c92c280abddad2977496a00e530ae5761b96cae7f954ee153f08'
    start=data.index(b'function ControllerFinite(',data.index(b'implementation'))
    end=data.index(b'function ControllerWrapDegrees(',start);routine=data[start:end]
    assert routine.count(b'function ')==1
    unit=WORK/'inputs/uFiniteHelpers.mpas';unit.parent.mkdir(parents=True,exist_ok=True)
    unit.write_bytes(b'unit uFiniteHelpers;\r\n'+routine.splitlines()[0]+b'\r\nimplementation\r\n'+routine+b'end.\r\n')
    probes=[('MemoryCopyProbe',expected_values(),0x600D004A,[]),
            ('MemorySemanticsProbe',semantics_expected(),0x600D004B,[]),
            ('ControllerFiniteProbe',[1,1,1,1,0,0,0,0,0,1,1,1,1,1,1,1,1,1,1,1],0x600D004C,[unit])]
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'nativeOracleSha256':native.sizes.sha(baseline_path),'runtimeSha256':native.sizes.sha(ROOT/'compat/runtime/MikroCompat.pas'),
            'snapshotSha256':native.sizes.sha(snapshot),'copiedRoutineSha256':hashlib.sha256(routine).hexdigest(),
            'unitSha256':native.sizes.sha(unit),'targets':{},
            'scope':'memcpy is a forward byte-copy procedure with a Word count. 128 alignments/lengths, overlapping/same buffers, dynamic count narrowing, and exact copied ControllerFinite. No claim for complete uControllerMath or float timing.'}
    try:
        native.WORK=WORK/'native'
        for name in baseline['targets']:
            target = TARGETS[name]
            compiler=native.prepare_native(target);rows={};report['targets'][target.name]=rows
            for name,expected,marker,units in probes:
                source=ROOT/'tests/fixtures'/(name+'.mpas')
                if name=='MemoryCopyProbe':
                    assert native.sizes.sha(source)==baseline['probeSha256']
                    previous=baseline['targets'][target.name]
                    image=ROOT/'build/memory-copy-oracle'/target.name/'mikroPascal/MemoryCopyProbe.bin'
                    assert native.sizes.sha(image)==previous['binSha256'] and previous['values']==expected
                    row={'nativeValues':expected,'nativeBinSha256':previous['binSha256'],
                         'nativeFlashBytes':previous['flashBytes'],'nativeStaticRamBytes':previous['staticRamBytes'],'profiles':{}}
                else:
                    out,built=native.build_native(compiler,target,source,units,libraries=['__Lib_String.emcl'])
                    values=native_values(out,built,target,compiler,name,len(expected),marker)
                    assert values==expected,(target.name,name,values,expected)
                    row={'nativeValues':values,'nativeInputs':built['inputHashes'],'nativeBinSha256':built['sha256'],
                         'nativeFlashBytes':built['flashBinBytes'],'nativeStaticRamBytes':built['staticRamBytes'],'profiles':{}}
                row['sourceSha256']=native.sizes.sha(source);rows[name]=row
                for profile in ['debug','release']:
                    out=WORK/target.name/profile/name
                    built=apc.build(source,units,out,profile,target=target.name)
                    values,stats=execute_target(out,name,len(expected),marker,target)
                    assert values==expected,(target.name,profile,name,values,expected)
                    row['profiles'][profile]={'values':values,'binSha256':built['sha256'],'flashBytes':built['flashBytes'],
                                             'staticRamBytes':built['staticRamBytes'],'execution':stats}
            print(target.name,'129 copy +7 overlap/narrowing +20 real ControllerFinite results passed per profile',flush=True)
        misuse=ROOT/'build/memory-copy-oracle/inputs/MemoryReturnMisuse.mpas'
        output=WORK/'misuse'
        try:apc.build(misuse,[],output,'release')
        except RuntimeError as exc:
            assert 'got "untyped"' in str(exc) or 'Invalid assignment' in str(exc),str(exc)
            assert not (output/'build-result.json').exists()
            report['returnValueRejected']=str(exc)
        else:raise AssertionError('FPC memcpy unexpectedly accepted a result assignment')
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/memory-copy-tests.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()

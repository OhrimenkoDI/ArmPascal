"""Named record string fields, nested typed paths and imported record types."""
import json
import compare_targets as native
from run_record_strings import native_values
from arm_emulator import execute_target
from emulator_version import engine_info
from compat.targets import TARGETS
import apc

ROOT=native.ROOT
WORK=ROOT/'build/record-field-tests'
MARKER=0x600D0030
EXPECTED=[28,36,1,10,12,24,4,32,8,9,8,3,77,0,85,90,70,71,77,171,0x5678,0xCAFEBABE,
          85,90,1,69,0,3,0,49,68,8,0,0xCAFEBABE]


def main():
    source=ROOT/'tests/fixtures/RecordFieldProbe.mpas'
    units=[ROOT/'tests/fixtures/uRecordFields.mpas']
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'inputs':{p.name:native.sizes.sha(p) for p in [source,*units]},'targets':{},
            'scope':'Named record types, local variables/VAR parameters, direct and nested field paths; no pointer/array/WITH inference'}
    try:
        native.WORK=WORK/'native'
        for target in TARGETS.values():
            compiler=native.prepare_native(target)
            out,built=native.build_native(compiler,target,source,units,libraries=['__Lib_String.emcl'])
            values=native_values(out,built,target,compiler,source.stem,len(EXPECTED),MARKER)
            assert values==EXPECTED,(target.name,values,EXPECTED)
            row={'nativeValues':values,'nativeBinSha256':built['sha256'],
                 'nativeInputs':built['inputHashes'],'profiles':{}}
            report['targets'][target.name]=row
            for profile in ['debug','release']:
                result_out=WORK/target.name/profile
                result=apc.build(source,units,result_out,profile,target=target.name)
                actual,stats=execute_target(result_out,source.stem,len(EXPECTED),MARKER,target)
                assert actual==values,(target.name,profile,actual,values)
                row['profiles'][profile]={'values':actual,'binSha256':result['sha256'],
                    'flashBytes':result['flashBytes'],'staticRamBytes':result['staticRamBytes'],'execution':stats}
            print(target.name,len(values),'record field matches per profile',flush=True)
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/record-field-tests.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()

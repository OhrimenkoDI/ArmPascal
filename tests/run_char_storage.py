"""Zero-based Char ranges and typed record fields, including cross-unit use."""
import json
import compare_targets as native
from run_record_strings import native_values
from arm_emulator import execute_target
from emulator_version import engine_info
from compat.targets import TARGETS
import apc

ROOT=native.ROOT
WORK=ROOT/'build/char-storage-tests'
EXPECTED=[8,2,24,28,1,10,12,20,2,65,66,70,71,165,0xDEADBEEF,99,70,2,52,50,71,7,0,1,88,0,4,91,93,7,55,0]
MARKER=0x600D0046


def main():
    source=ROOT/'tests/fixtures/CharStorageProbe.mpas'
    units=[ROOT/'tests/fixtures/uCharRecordHelpers.mpas']
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'inputSha256':{p.name:native.sizes.sha(p) for p in [source,*units]},'targets':{},
            'scope':'Direct zero-based Char ranges, Char fields of named records and nested typed paths. Aliases, record constants and nonzero lower bounds remain unsupported.'}
    try:
        native.WORK=WORK/'native'
        for target in TARGETS.values():
            compiler=native.prepare_native(target)
            out,built=native.build_native(compiler,target,source,units,libraries=['__Lib_String.emcl'])
            values=native_values(out,built,target,compiler,source.stem,len(EXPECTED),MARKER)
            assert values==EXPECTED,(target.name,values,EXPECTED)
            row={'nativeValues':values,'nativeInputs':built['inputHashes'],'nativeBinSha256':built['sha256'],
                 'nativeFlashBytes':built['flashBinBytes'],'nativeStaticRamBytes':built['staticRamBytes'],'profiles':{}}
            report['targets'][target.name]=row
            for profile in ['debug','release']:
                out=WORK/target.name/profile
                built=apc.build(source,units,out,profile,target=target.name)
                actual,stats=execute_target(out,source.stem,len(EXPECTED),MARKER,target)
                assert actual==values,(target.name,profile,actual,values)
                row['profiles'][profile]={'values':actual,'binSha256':built['sha256'],'flashBytes':built['flashBytes'],
                                         'staticRamBytes':built['staticRamBytes'],'execution':stats}
            print(target.name,'32 Char range/record observations passed per profile',flush=True)
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/char-storage-tests.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()

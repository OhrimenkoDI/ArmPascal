"""Preserved scalar Char: every byte through a Char function and string store."""
import json
import compare_targets as native
from run_record_strings import native_values
from arm_emulator import execute_target
from emulator_version import engine_info
from compat.targets import TARGETS
import apc

ROOT=native.ROOT
WORK=ROOT/'build/char-element-tests'
EXPECTED=[32640,0,6,8,1,6,0,1,127,128,255,0,1,255,0,255]
MARKER=0x600D004F


def main():
    source=ROOT/'tests/fixtures/CharElementProbe.mpas'
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'probeSha256':native.sizes.sha(source),'targets':{},
            'scope':'Known Char array element to scalar/result, scalar Char to array element, explicit Char casts from simple scalar/indexed operands; all 256 values and 10 wide narrowing cases. No general arithmetic, callbacks or hardware.'}
    try:
        native.WORK=WORK/'native'
        for target in TARGETS.values():
            compiler=native.prepare_native(target)
            out,built=native.build_native(compiler,target,source,[])
            values=native_values(out,built,target,compiler,source.stem,len(EXPECTED),MARKER)
            assert values==EXPECTED,(target.name,values,EXPECTED)
            row={'nativeValues':values,'nativeInputs':built['inputHashes'],'nativeBinSha256':built['sha256'],
                 'nativeFlashBytes':built['flashBinBytes'],'nativeStaticRamBytes':built['staticRamBytes'],'profiles':{}}
            report['targets'][target.name]=row
            for profile in ['debug','release']:
                out=WORK/target.name/profile
                built=apc.build(source,[],out,profile,target=target.name)
                actual,stats=execute_target(out,source.stem,len(EXPECTED),MARKER,target)
                assert actual==values,(target.name,profile,actual,values)
                row['profiles'][profile]={'values':actual,'binSha256':built['sha256'],'flashBytes':built['flashBytes'],
                                         'staticRamBytes':built['staticRamBytes'],'execution':stats}
            print(target.name,'256 Char values plus 10 wide casts / 16 native observations passed per profile',flush=True)
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/char-element-tests.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()

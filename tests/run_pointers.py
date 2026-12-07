"""Anonymous scalar pointer declarations: native oracle then ARM execution."""
import json
import sys
import compare_targets as native
from run_record_strings import native_values
from arm_emulator import execute_target
from emulator_version import engine_info
from compat.targets import TARGETS
import apc

ROOT=native.ROOT
WORK=ROOT/'build/pointer-tests'
EXPECTED=[4,4,18,0x1234,0x12345678,64302,279,0,1,254,2,0xABCD,4,0x89ABCDEF,2,0x1234,7,0x5678,7,12,4,8,0]
MARKER=0x600D0043


def main():
    source=ROOT/'tests/fixtures/PointerProbe.mpas'
    unit=ROOT/'tests/fixtures/uPointerHelpers.mpas'
    native_only='--native-only' in sys.argv
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'inputSha256':{p.name:native.sizes.sha(p) for p in [source,unit]},'targets':{},
            'scope':'Byte/Word/DWord/Integer pointers, var pointer parameters, return, typed increments, named alias and record layout; no callbacks or MMIO.'}
    try:
        native.WORK=WORK/'native'
        for target in TARGETS.values():
            compiler=native.prepare_native(target)
            out,built=native.build_native(compiler,target,source,[unit])
            values=native_values(out,built,target,compiler,source.stem,len(EXPECTED),MARKER)
            assert values==EXPECTED,(target.name,values,EXPECTED)
            row={'nativeValues':values,'nativeInputs':built['inputHashes'],'nativeBinSha256':built['sha256'],
                 'nativeFlashBytes':built['flashBinBytes'],'nativeStaticRamBytes':built['staticRamBytes'],'profiles':{}}
            report['targets'][target.name]=row
            if not native_only:
                for profile in ['debug','release']:
                    out=WORK/target.name/profile
                    built=apc.build(source,[unit],out,profile,target=target.name)
                    actual,stats=execute_target(out,source.stem,len(EXPECTED),MARKER,target)
                    assert actual==values,(target.name,profile,actual,values)
                    row['profiles'][profile]={'values':actual,'binSha256':built['sha256'],'flashBytes':built['flashBytes'],
                                             'staticRamBytes':built['staticRamBytes'],'execution':stats}
            print(target.name,'23 pointer observations passed',flush=True)
        report['status']='passed native observation' if native_only else 'passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:
        filename='pointer-oracle.json' if native_only else 'pointer-tests.json'
        (ROOT/'reports'/filename).write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()

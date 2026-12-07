"""Observe storage/copy semantics of legacy char arrays and conversion helpers."""
import json
import compare_targets as native
from run_record_strings import native_values
from emulator_version import engine_info
from compat.targets import TARGETS

ROOT=native.ROOT
WORK=ROOT/'build/char-array-oracle'
MARKER=0x600D0036
COUNT=48
EXPECTED=[8,8,2,65,0,90,70,65,71,2,72,2,4,91,93,49,68,0,5,32,4,49,48,90,1,48,5,54,53,0,
          255,256,1,3,9,3,13,0,0,90,2,3,5,9,7,14,7,0]


def main():
    source=ROOT/'tests/fixtures/CharArrayProbe.mpas'
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'probeSha256':native.sizes.sha(source),'targets':{},
            'scope':'Native observations only; char-array lowering and WordToStr/Ltrim not enabled'}
    try:
        native.WORK=WORK
        for target in TARGETS.values():
            compiler=native.prepare_native(target)
            out,built=native.build_native(compiler,target,source,[],libraries=['__Lib_String.emcl'])
            values,stats=native_values(out,built,target,compiler,source.stem,COUNT,MARKER,include_stats=True)
            assert values==EXPECTED,(target.name,values,EXPECTED)
            report['targets'][target.name]={'values':values,'binSha256':built['sha256'],
                'inputs':built['inputHashes'],'execution':stats,'flashBytes':built['flashBinBytes'],
                'staticRamBytes':built['staticRamBytes']}
            print(target.name,values,flush=True)
        report['status']='passed native observation'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/char-array-oracle.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()

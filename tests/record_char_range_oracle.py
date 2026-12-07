"""Observe native Char ranges, field layout and constant record padding."""
import json
import compare_targets as native
from run_record_strings import native_values
from emulator_version import engine_info
from compat.targets import TARGETS

ROOT=native.ROOT
WORK=ROOT/'build/char-range-oracle'
MARKER=0x600D0045
EXPECTED=[8,4,8,7,3,0,6,0,2,0,24,1,10,12,20,3,65,0,90,7,0,2,88,2,71,70,2,52,4,65,0,4660]


def main():
    source=ROOT/'tests/fixtures/CharRangeProbe.mpas'
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'probeSha256':native.sizes.sha(source),'targets':{},
            'scope':'Native observation only: direct and ranged Char arrays, nonzero lower bound, record fields and constant initializer padding.'}
    try:
        native.WORK=WORK
        for target in TARGETS.values():
            compiler=native.prepare_native(target)
            out,built=native.build_native(compiler,target,source,[],libraries=['__Lib_String.emcl'])
            values=native_values(out,built,target,compiler,source.stem,32,MARKER)
            assert values==EXPECTED,(target.name,values,EXPECTED)
            report['targets'][target.name]={'values':values,'binSha256':built['sha256'],'inputs':built['inputHashes']}
            print(target.name,values,flush=True)
        report['status']='passed native observation'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/char-range-oracle.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()

"""Observe concatenation, exact aliasing and self-assignment in native ARM code."""
import json
import compare_targets as native
from run_record_strings import native_values
from emulator_version import engine_info
from compat.targets import TARGETS

ROOT=native.ROOT
WORK=ROOT/'build/variable-concat-oracle'
MARKER=0x600D0033
COUNT=45
EXPECTED=[4,65,68,0,90,7,45,13,10,0,3,88,3,33,67,6,65,88,0,6,66,4,68,3,65,67,16,65,0,3,91,65,93,85,171,4,68,0,90,4,66,255,65,66,0]


def main():
    source=ROOT/'tests/fixtures/VariableConcatProbe.mpas'
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'probeSha256':native.sizes.sha(source),'targets':{}}
    try:
        native.WORK=WORK
        for target in TARGETS.values():
            compiler=native.prepare_native(target)
            out,built=native.build_native(compiler,target,source,[],libraries=['__Lib_String.emcl'])
            values,stats=native_values(out,built,target,compiler,source.stem,COUNT,MARKER,include_stats=True)
            assert values==EXPECTED,(target.name,values,EXPECTED)
            report['targets'][target.name]={'values':values,'binSha256':built['sha256'],
                                            'inputs':built['inputHashes'],'execution':stats,
                                            'flashBytes':built['flashBinBytes'],'staticRamBytes':built['staticRamBytes']}
            print(target.name,values,flush=True)
        report['status']='passed native observation'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/variable-concat-oracle.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()

"""Native constant string concatenation and decimal ASCII code observations."""
import json
import compare_targets as native
from run_record_strings import native_values
from emulator_version import engine_info
from compat.targets import TARGETS

ROOT=native.ROOT
WORK=ROOT/'build/constant-string-oracle'
MARKER=0x600D0031
COUNT=31
EXPECTED=[19,83,32,49,115,13,10,0,90,0,0,1,13,0,3,65,66,127,0,4,13,10,85,171,2,65,66,255,65,66,0]


def main():
    source=ROOT/'tests/fixtures/ConstantStringProbe.mpas'
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'probeSha256':native.sizes.sha(source),'targets':{}}
    try:
        native.WORK=WORK
        for target in TARGETS.values():
            compiler=native.prepare_native(target)
            out,built=native.build_native(compiler,target,source,[],libraries=['__Lib_String.emcl'])
            values=native_values(out,built,target,compiler,source.stem,COUNT,MARKER)
            assert values==EXPECTED,(target.name,values,EXPECTED)
            report['targets'][target.name]={'values':values,'binSha256':built['sha256'],
                                            'inputs':built['inputHashes']}
            print(target.name,values,flush=True)
        report['status']='passed native observation'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/constant-string-oracle.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()

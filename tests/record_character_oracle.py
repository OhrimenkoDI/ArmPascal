"""Observe native Char arithmetic, ASCII and control-character literals."""
import json
import compare_targets as native
from run_record_strings import native_values
from emulator_version import engine_info
from compat.targets import TARGETS

ROOT=native.ROOT
WORK=ROOT/'build/character-oracle'
MARKER=0x600D0029
EXPECTED=[1,1,255,256,1,0,1,0,255,48,0,13,66,48,255,65,1,48,265,255,10,4,1,2]


def main():
    source=ROOT/'tests/fixtures/CharacterProbe.mpas'
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'probeSha256':native.sizes.sha(source),'targets':{},
            'compatibilityStatus':'native observations only; character lowering not enabled'}
    try:
        native.WORK=WORK
        for target in TARGETS.values():
            compiler=native.prepare_native(target)
            out,built=native.build_native(compiler,target,source,[])
            values=native_values(out,built,target,compiler,source.stem,24,MARKER)
            assert values==EXPECTED,(target.name,values,EXPECTED)
            report['targets'][target.name]={'values':values,'binSha256':built['sha256'],
                                            'inputs':built['inputHashes']}
            print(target.name,values,flush=True)
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/character-oracle.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()

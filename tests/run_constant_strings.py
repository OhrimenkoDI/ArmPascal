"""Compare constant string concatenation against the pinned native oracle."""
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/'tmp/testdeps'))
import apc
from arm_emulator import execute_target
from emulator_version import engine_info
from compat.targets import TARGETS
from compare_sizes import sha
from record_constant_string_oracle import EXPECTED,COUNT,MARKER


def main():
    source=ROOT/'tests/fixtures/ConstantStringProbe.mpas'
    oracle=json.loads((ROOT/'reports/constant-string-oracle.json').read_text())
    assert oracle['status']=='passed native observation' and oracle['probeSha256']==sha(source)
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'probeSha256':sha(source),'oracleSha256':sha(ROOT/'reports/constant-string-oracle.json'),'targets':{},
            'scope':'Constant-only plus expressions: ASCII literals and decimal codes 1..127; 255 bytes, 32 parts maximum'}
    try:
        for target in TARGETS.values():
            assert oracle['targets'][target.name]['values']==EXPECTED
            for profile in ['debug','release']:
                out=ROOT/'build/constant-string-tests'/target.name/profile
                built=apc.build(source,[],out,profile,target=target.name)
                actual,stats=execute_target(out,source.stem,COUNT,MARKER,target)
                assert actual==EXPECTED,(target.name,profile,actual,EXPECTED)
                report['targets'][target.name+'-'+profile]={'values':actual,'binSha256':built['sha256'],
                    'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],'execution':stats}
                print(target.name,profile,len(actual),'native constant-string matches',flush=True)
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/constant-string-tests.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()

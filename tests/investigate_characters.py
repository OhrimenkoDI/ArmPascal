"""Experimental byte lowering for one fixed probe, NOT a production translator."""
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import apc
from compat.frontend import tokenize
from compat.targets import TARGETS
from arm_emulator import execute_target
from emulator_version import engine_info
from record_character_oracle import EXPECTED,MARKER
from compare_sizes import sha


def main():
    source=ROOT/'tests/fixtures/CharacterProbe.mpas'
    oracle=json.loads((ROOT/'reports/character-oracle.json').read_text())
    assert oracle['status']=='passed' and oracle['probeSha256']==sha(source)
    text=source.read_text(encoding='ascii')
    tokens=[t for t in tokenize(text) if t.kind not in ('space','comment')]
    edits=[]
    for i,t in enumerate(tokens):
        if t.kind=='id' and t.text.lower()=='char': edits.append((t.start,t.end,'byte'))
        elif t.kind=='literal':
            value=t.text[1:-1].replace("''", "'")
            assert len(value)==1 and ord(value)<128
            edits.append((t.start,t.end,f'byte({ord(value)})'))
        elif t.text=='#':
            following=tokens[i+1]
            assert following.kind=='number' and 0<=int(following.text)<=255
            edits.append((t.start,following.end,f'byte({following.text})'))
    for start,end,value in reversed(sorted(edits)): text=text[:start]+value+text[end:]
    work=ROOT/'build/character-investigation'
    copied=work/'inputs'/source.name
    copied.parent.mkdir(parents=True,exist_ok=True)
    copied.write_bytes(text.replace('\n','\r\n').encode('ascii'))
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'originalProbeSha256':sha(source),'experimentalProbeSha256':sha(copied),
            'scope':'Byte substitution and ordinal literals in this fixture only; NOT enabled in compat.frontend',
            'targets':{},'expectedDifferences':{
                '4':'SizeOf(Character+1): native reports 1 despite a possible value of 256',
                '10':'Escaped apostrophe: native byte(quoted apostrophe) returns 0, ordinal conversion gives 39'}}
    try:
        for target in TARGETS.values():
            for profile in ['debug','release']:
                out=work/target.name/profile
                built=apc.build(copied,[],out,profile,target=target.name)
                actual,stats=execute_target(out,source.stem,24,MARKER,target)
                differences={str(i):{'native':n,'experimental':v} for i,(n,v) in enumerate(zip(EXPECTED,actual)) if n!=v}
                assert set(differences)=={'4','10'},(target.name,profile,actual,differences)
                assert actual[10]==39
                report['targets'][target.name+'-'+profile]={'values':actual,'matches':22,'differences':differences,
                    'binSha256':built['sha256'],'execution':stats}
                print(target.name,profile,differences,flush=True)
        report['status']='passed investigation; two known differences, not compatibility acceptance'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/character-investigation.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()

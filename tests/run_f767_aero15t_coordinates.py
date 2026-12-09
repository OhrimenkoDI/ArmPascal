"""Compare the entire generated coordinate table to archived ROM."""

import json
import re

import apc
from arm_emulator import execute_target
from audit_aero15t_dtcm_startup import LISTING, LISTING_SHA
from audit_aero15t_frontend import SNAPSHOT
from compat.aero15t_real_declarations import plan_coordinate_table
from compat.corpus import sha
from compat.project import read_source
from compat.targets import get_target
from run_f767_goz_window_legacy_math import write


WORK = apc.ROOT / 'build/f767-aero15t-coordinates'
NAME, MARKER = 'Aero15tCoordinateProbe', 0x600D0079
BLOCK, MODEL = (SNAPSHOT/'Model'/name for name in ('uBlockModel.mpas','uModelData.mpas'))


def program():
    sources = [read_source(path)[0] for path in (BLOCK,MODEL)]
    edits = {}
    plan_coordinate_table((BLOCK,MODEL),sources,edits,[])
    block, model = sources
    for first,last,replacement in sorted(edits[BLOCK],reverse=True):
        block = block[:first]+replacement+block[last:]
    declarations = block[block.index('type',block.index('implementation')):block.index('var',block.index('cXY'))]
    constants = [re.search(rf'^ *{name}\s*=[^;]+;',model,re.M | re.I)[0].strip()
                 for name in ('cBaseX','cBaseY')]
    return f"""program {NAME};
const {' '.join(constants)}
{declarations}
var Results: array[0..8] of DWord;
begin
  memcpy(@Results[0],@cXY[1],32);
  Results[8] := $600D0079;
  while true do;
end.
"""


def main():
    assert sha(LISTING)==LISTING_SHA
    code=LISTING.read_text(encoding='cp1251')
    expected=[int(value,16) for value in re.findall(r'^0x[\dA-F]+\s+0x([\dA-F]+)\s*;uBlockModel_cXY\+\d+',code,re.M)]
    assert len(expected)==8
    source=write(WORK/(NAME+'.mpas'),program())
    target=get_target('STM32F767ZI')
    profiles={}
    for profile in ('debug','release'):
        out=WORK/profile
        result=apc.build(source,[],out,profile,target=target.name)
        actual,_=execute_target(out,NAME,8,MARKER,target)
        assert actual==expected,[hex(word) for word in actual]
        profiles[profile]={'coordinateWords':[hex(word) for word in actual], 'sha256':result['sha256']}
        print(profile,'all 32 coordinate bytes match archive',flush=True)
    (WORK/'machine.json').write_text(json.dumps(profiles,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()

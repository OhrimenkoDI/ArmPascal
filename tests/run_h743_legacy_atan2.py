"""Compare the H743 legacy atan2 entry point with mPARM and math.atan2."""

import json
import math
import struct

import apc
import compare_targets as native
from arm_emulator import execute_target
from compat.targets import get_target
from run_record_strings import native_values


WORK = apc.ROOT / 'build/h743-legacy-atan2'
NAME = 'H743Atan2Probe'
TARGET = get_target('STM32H743VI')
MARKER = 0x600D00CE
POINTS = ((1,0),(0,1),(-1,0),(0,-1),(3,4),(-3,4),(-3,-4),(3,-4),
          (2,1),(1,2),(0.5,-0.75),(-0.75,0.5))
LINES = '\n'.join(f'  Yaw:=Atan2({float(x)},{float(y)}); memcpy(@Results[{i}], @Yaw, 4);'
                  for i,(x,y) in enumerate(POINTS))
SOURCE = f"""program {NAME};
var Yaw: Real; Results: array[0..{len(POINTS)}] of DWord;
begin
{LINES}
  Results[{len(POINTS)}]:={MARKER};
  while true do;
end.
"""


def radians(bits):
    return struct.unpack('<f',struct.pack('<I',bits))[0]


def verify(bits):
    for (x,y),value in zip(POINTS,bits):
        want = math.atan2(y,x)
        assert abs(radians(value)-want)<1e-6,(x,y,radians(value),want)


def main():
    WORK.mkdir(parents=True,exist_ok=True)
    source = WORK / (NAME + '.mpas')
    source.write_bytes(SOURCE.replace('\n','\r\n').encode('ascii'))
    native.WORK = WORK / 'native'
    compiler = native.prepare_native(TARGET)
    native_out, legacy = native.build_native(
        compiler,TARGET,source,[],options=('-SSA','-O11111114'),
        libraries=('__Lib_String.emcl','__Lib_Trigon.emcl'))
    baseline = native_values(native_out,legacy,TARGET,compiler,NAME,len(POINTS),MARKER)
    verify(baseline)
    report = {}
    for profile in ('debug','release'):
        out = WORK / profile
        built = apc.build(source,[],out,profile,target=TARGET.name,libraries=('legacy-atan2-h743',))
        values,_ = execute_target(out,NAME,len(POINTS),MARKER,TARGET)
        verify(values)
        report[profile] = {'sha256':built['sha256'],'exactMatches':sum(a==b for a,b in zip(values,baseline)),
                           'maxErrorRadians':max(abs(radians(a)-radians(b)) for a,b in zip(values,baseline))}
        print(profile,report[profile])
    out = WORK / 'release-legacy-fpscr'
    built = apc.build(source,[],out,'release',target=TARGET.name,
                      libraries=('legacy-atan2-h743',),legacy_fpscr=True)
    values,_ = execute_target(out,NAME,len(POINTS),MARKER,TARGET)
    assert values==baseline,(values,baseline)
    report['release-legacy-fpscr'] = {'sha256':built['sha256'],'exactMatches':len(values)}
    print('release-legacy-fpscr',report['release-legacy-fpscr'])
    (WORK / 'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()

"""Verify the explicit HAL Move fix against positive native copy traces."""
import argparse
import hashlib
import json
from pathlib import Path

import apc
from compat.fixes import GOZ_WINDOW_MOVE_HEADER,goz_window_move_edits,prepare_fixed_sources
from compat.project import read_source
from run_goz_window_move_audit import FLASH_BASE,RETURN,observe


ROOT = Path(__file__).resolve().parents[1]
HAL = ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window/Ethernet/HAL_STM32F7xx.mpas'
WORK = ROOT/'build/f767-hal-move'
MATRIX_DELTAS = (0x202,0,-1,-3,-5,1,2,3,4,15)
PROBE = """program MoveFixProbe;
uses MoveAdapter;
var SourceBytes,TargetBytes:array[4] of byte; MoveSize:dword;
begin
  MoveAdapter.Move(@SourceBytes[0],@TargetBytes[0],MoveSize);
  while true do;
end.
"""


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native-bin',type=Path,help='Replay the full positive-length matrix from GOZWindow.bin')
    options=parser.parse_args()
    original=read_source(HAL)[0]
    original_bytes=HAL.read_bytes()
    fixed,remaining,applied=prepare_fixed_sources([HAL],[original],('goz-window-move',))
    assert not remaining and len(applied)==1 and len(fixed[0])==len(original)
    (start,end,_),=goz_window_move_edits(original)
    assert fixed[0][:start]==original[:start] and fixed[0][end:]==original[end:]
    first=original.index(GOZ_WINDOW_MOVE_HEADER)
    unit='unit MoveAdapter;\r\n'+GOZ_WINDOW_MOVE_HEADER+'\r\nimplementation\r\n'+fixed[0][first:end]+'\r\nend.\r\n'
    inputs=WORK/'inputs'
    inputs.mkdir(parents=True,exist_ok=True)
    source,adapter=inputs/'MoveFixProbe.mpas',inputs/'MoveAdapter.mpas'
    source.write_bytes(PROBE.replace('\n','\r\n').encode('ascii'))
    adapter.write_bytes(unit.encode('ascii'))
    native=json.loads((ROOT/'reports/goz-window-move-audit-tests.json').read_text(encoding='utf-8'))
    result={'target':native['target'],'nativeImageSha256':native['imageSha256'],'sourceFix':applied[0],
            'hardwareTested':False,'profiles':{}}
    matrix={}
    if options.native_bin:
        image=options.native_bin.read_bytes()
        if hashlib.sha256(image).hexdigest()!=native['imageSha256']:
            raise ValueError('The supplied native BIN differs from the audited image')
        for size in range(1,65):
            for delta in MATRIX_DELTAS:
                matrix[size,delta]=observe(image,size,delta,budget=1500)
        result['positiveMatrix']={'minimumSize':1,'maximumSize':64,'destinationDeltas':list(MATRIX_DELTAS),
                                  'observationsPerProfile':len(matrix)}
    for profile in ('debug','release'):
        out=WORK/profile
        built=apc.build(source,[adapter],out,profile,target=native['target'])
        image=(out/(source.stem+'.bin')).read_bytes()
        symbols=[line.split() for line in (out/(source.stem+'.symbols.txt')).read_text().splitlines()]
        entry,=(int(fields[0],16) for fields in symbols if len(fields)==3
                and fields[2].startswith('MOVEADAPTER_$$_MOVE$'))
        assert FLASH_BASE<=entry<RETURN
        rows={}
        for label,reference in native['scenarios'].items():
            row=observe(image,reference['size'],reference['destinationDelta'],entry=entry,end=RETURN)
            row.pop('remainingTail')
            assert row['returned'],(profile,label,row)
            if label=='zero':
                assert row['accesses']=={} and row['destinationHex']=='a5',(profile,label,row)
            else:
                for key in ('accesses','destinationHex'):
                    assert row[key]==reference[key],(profile,label,key,row,reference)
            rows[label]=row
        for (size,delta),reference in matrix.items():
            row=observe(image,size,delta,entry=entry,end=RETURN,budget=1500)
            for key in ('returned','accesses','destinationHex'):
                assert row[key]==reference[key],(profile,size,delta,key,row,reference)
        result['profiles'][profile]={'binSha256':built['sha256'],'entry':f'0x{entry:08X}','scenarios':rows}
    assert HAL.read_bytes()==original_bytes
    (ROOT/'reports/f767-hal-move-fix-tests.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(native['target'],len(native['scenarios']),'Move observations per ARM profile passed')


if __name__=='__main__':
    main()

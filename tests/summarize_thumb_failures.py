"""Preserve measured pre-fix failures; does not compile, emulate or access hardware."""
from pathlib import Path
import json,hashlib
ROOT=Path(__file__).resolve().parents[1];sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    before=ROOT/'build/thumb-stack-investigation/before'
    trace=json.loads((before/'trace.json').read_text(encoding='utf-8-sig'))
    assert trace['completed'] is False and trace['finalPC']=='0x1000000'
    assert trace['writesToSavedReturn'][1]=={'pc':'0x8000ab2','sp':'0x20001ef0','address':'0x20001f80','size':4,'value':'0x1000001'}
    assert sha(before/'standard-debug/USBStandardControlProbe000.bin')==trace['imageSha256']
    minimal=ROOT/'build/thumb-stack-investigation/minimal-before'
    rows=json.loads((minimal/'results.json').read_bytes())
    for row in rows:
        assert row['passed']==(row['target']=='STM32F401CC')
        folder=minimal/row['target']/row['name']/row['profile']
        assert sha(folder/(row['name']+'.bin'))==row['imageSha256']
        row['sourceSha256']=sha(minimal/'input'/(row['name']+'.mpas'))
    assert len(rows)==24
    index_root=ROOT/'build/thumb-index-investigation'
    index=json.loads((index_root/'before.json').read_bytes())
    assert [r['passed'] for r in index]==[False,True]
    assert index[0]['actual']==[18,19,2779096485,99]
    for row in index:assert sha(index_root/'before'/row['profile']/'ThumbIndexProbe.bin')==row['imageSha256']
    result={'status':'confirmed pre-fix defects','hardwareTested':False,
      'baselineCompilerSha256':sha(before/'ppcrossarm.exe'),
      'scope':'Read-only audit of captured emulator failures. No claim that these are the user-reported mikroPascal defect. Index reproduction used old compiler with current compact RTL; the incorrect STR is in the test procedure itself.',
      'sourceHashes':{'tests/summarize_thumb_failures.py':sha(Path(__file__))},
      'savedReturnOverwrite':trace,'longFrameCases':rows,'localIndexCases':index,
      'localIndexSourceSha256':sha(index_root/'ThumbIndexProbe.mpas')}
    (ROOT/'reports/thumb-failure-investigation.json').write_bytes((json.dumps(result,indent=2)+'\n').encode());print('24 long-frame controls and two local-index cases verified')
if __name__=='__main__':main()

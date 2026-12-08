"""Read-only evidence audit of record Length tests and four real F401 runs."""
from pathlib import Path
import json,hashlib,struct
ROOT=Path(__file__).resolve().parents[1]
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()

def main():
    inputs={}
    def read(name):
        p=ROOT/'reports'/name;inputs[name]=sha(p);return json.loads(p.read_bytes())
    software=read('length-field-tests.json');validation=read('length-field-validation.json');hardware=read('hardware-f401-length-field-tests.json')
    assert software['status']==validation['status']=='passed' and hardware['status']=='passed on physical F401'
    assert hardware['softwareReportSha256']==validation['lengthFieldReportSha256']==inputs['length-field-tests.json']
    for r in (software,validation,hardware):
        assert r['compilerSha256']==sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe')
        assert all(sha(ROOT/p)==h for p,h in r['sourceHashes'].items())
    assert all(sha(ROOT/p)==h for p,h in software['inputHashes'].items())
    for job in validation['jobs']:
        assert sha(ROOT/job['log'])==job['logSha256']
        if 'report' in job:assert sha(ROOT/'reports'/job['report'])==job['reportSha256']
    for row in software['images']:
        out=ROOT/'build/length-field-tests'/row['target']/row['probe']/row['profile']
        assert sha(out/(row['probe']+'.bin'))==row['imageSha256'] and row['values']==software['expected']
    native=ROOT/'build/length-field-tests/native'
    assert sha(native/'STM32F401CC/mikroPascal/NativeLengthFieldProbe.bin')==software['native']['imageSha256']
    assert sha(native/'compiler/mPARM.exe')==software['native']['compilerSha256']
    logs=0
    for row in hardware['cases']:
        out=ROOT/'build/length-field-tests/STM32F401CC'/row['probe']/row['profile'];folder=out/'hardware'
        image=out/(row['probe']+'.bin');hw=row['hardware']
        assert sha(image)==row['imageSha256']==hw['imageSha256']
        assert hw['probeSerial']=='37FF71064E573436A69C1B43' and hw['identity']['deviceIdRegister']&0xfff==0x423 and hw['identity']['flashKiB']==256
        assert hw['cfsr']==hw['hfsr']==0 and hw['completionPoisonedBeforeReset'] and hw['resultReadbackRepeated']
        assert row['expected']==row['actual']==software['expected'] and row['completionMarker']==0x600D009B
        for p,h in hw['logs'].items():assert sha(folder/p)==h;logs+=1
        expected={'program':image.read_bytes(),'results':struct.pack('<18I',*row['actual'],row['completionMarker'])}
        for kind,attempts in hw['readbackAttempts'].items():
            data=[]
            for attempt in attempts:
                p=folder/attempt['file'];assert sha(p)==attempt['sha256'];data.append(p.read_bytes());assert len(data[-1])==attempt['bytes']
            assert len(data)>=2 and data[-1]==data[-2]
            if kind in expected:assert data[-1]==expected[kind]
            elif kind=='faults':assert struct.unpack('<6I',data[-1])[:2]==(0,0)
            else:raise AssertionError(kind)
    assert len(hardware['cases'])==4 and logs==40
    result={'status':'passed','hardwareAccessed':False,'sourceHashes':{'tests/verify_length_field_evidence.py':sha(Path(__file__))},'inputReports':inputs,
      'summary':{'softwareImages':24,'nativeImages':1,'physicalRunsAudited':4,'hardwareLogsChecked':logs}}
    (ROOT/'reports/length-field-evidence-audit.json').write_bytes((json.dumps(result,indent=2)+'\n').encode());print(result['summary'])

if __name__=='__main__':main()

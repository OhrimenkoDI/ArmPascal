"""Read-only audit of current regression graph and all newly run F401 readbacks."""
from pathlib import Path
import json,hashlib,struct
ROOT=Path(__file__).resolve().parents[1];sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    inputs={};count=logs=0
    def read(name):
        path=ROOT/'reports'/name;inputs[name]=sha(path);return json.loads(path.read_bytes())
    manifest=read('serial-sbit-regressions.json');assert manifest['status']=='passed'
    compiler=sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe');assert manifest['fpcSha256']==compiler
    for p,h in manifest['sourceHashes'].items():assert sha(ROOT/p)==h,p
    folders={'hardware-f401-interrupt-tests.json':'hardware-f401-interrupts',
      'hardware-f401-nvic-tests.json':'hardware-f401-nvic','hardware-f401-systick-tests.json':'hardware-f401-systick',
      'hardware-f401-const-pointer-tests.json':'const-pointer-tests/STM32F401CC',
      'hardware-f401-usb-state-tests.json':'usb-device-state-tests/STM32F401CC'}
    def audit(image,folder,hw,expected):
        nonlocal count,logs
        assert hw['probeSerial']=='37FF71064E573436A69C1B43'
        assert hw['identity']['deviceIdRegister']&0xfff==0x423 and hw['identity']['flashKiB']==256
        assert hw['cfsr']==hw['hfsr']==0
        assert hw['completionPoisonedBeforeReset'] and hw['resultReadbackRepeated']
        assert sha(image)==hw['imageSha256']
        for p,h in hw['logs'].items():assert sha(folder/p)==h;logs+=1
        data_expected={'program':image.read_bytes(),'results':struct.pack('<'+str(len(expected))+'I',*expected)}
        for kind,attempts in hw['readbackAttempts'].items():
            data=[]
            for attempt in attempts:
                p=folder/attempt['file'];assert sha(p)==attempt['sha256'];data.append(p.read_bytes());assert len(data[-1])==attempt['bytes']
            assert len(data)>=2 and data[-1]==data[-2]
            if kind in data_expected:assert data[-1]==data_expected[kind]
            elif kind=='faults':assert struct.unpack('<6I',data[-1])[:2]==(0,0)
            else:raise AssertionError(kind)
        count+=1
    for job in manifest['reports']:
        report=read(job['report']);assert inputs[job['report']]==job['reportSha256'];assert report['status']==job['status']
        for p,h in report.get('sourceHashes',{}).items():assert sha(ROOT/p)==h,(job['report'],p)
        for p,h in report.get('legacyHashes',{}).items():assert sha(ROOT/p)==h,p
        if 'fpcSha256' in report:assert report['fpcSha256']==compiler
        if not job['hardwareExecuted']:continue
        assert report['hardwareTested']
        name=job['report']
        if name=='record-extraction-after.json':
            for row in report['images']:
                if 'hardware' not in row:continue
                out=ROOT/'build/record-extraction-tests/after'/row['target']/row['profile'];hw=row['hardware']
                assert hw['actual']==report['expected'];audit(out/'RecordExtractionProbe.bin',out/'hardware',hw['metadata'],[*hw['actual'],hw['completion']])
            continue
        for row in report['cases']:
            if name in folders:
                out=ROOT/'build'/folders[name]
                if 'form' in row:out=out/row['form']
                out=out/row['profile']
            elif name=='hardware-f401-usb-setup-tests.json':out=ROOT/'build/usb-setup-tests/STM32F401CC/batch-000'/row['profile']
            elif name=='hardware-f401-thumb-stack-tests.json':out=ROOT/'build/thumb-stack-tests/STM32F401CC'/row['probe']/row['profile']
            elif name=='hardware-f401-usb-descriptor-tests.json':out=ROOT/'build/usb-descriptor-tests/STM32F401CC'/(row['family']+'-'+format(row['batch'],'03d'))/row['profile']
            else:
                folder=name.removeprefix('hardware-f401-').removesuffix('.json')
                out=ROOT/'build'/folder/'STM32F401CC'/f"batch-{row['batch']:03d}"/row['profile']
            candidates=[p for p in out.glob('*.bin') if sha(p)==row['imageSha256']];assert len(candidates)==1,(name,row,out)
            assert row['actual']==row['expected']
            audit(candidates[0],out/'hardware',row['hardware'],[*row['actual'],row['completionMarker']])
    result={'status':'passed','hardwareAccessed':False,'sourceHashes':{'tests/verify_serial_sbit_evidence.py':sha(Path(__file__))},
      'inputReports':inputs,'summary':{'regressionReportsChecked':len(manifest['reports']),'physicalRunsAudited':count,'hardwareLogsChecked':logs}}
    (ROOT/'reports/serial-sbit-evidence-audit.json').write_bytes((json.dumps(result,indent=2)+'\n').encode());print(result['summary'])
if __name__=='__main__':main()

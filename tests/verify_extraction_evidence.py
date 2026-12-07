"""Read-only hash/readback audit of the optimizer fix and USB SETUP evidence."""
import json,hashlib,struct
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    inputs={};images=logs=physical=0
    def read(name):
        path=ROOT/'reports'/name;inputs[name]=sha(path);return json.loads(path.read_bytes())
    def audit(image,folder,metadata,actual):
        nonlocal images,logs,physical
        assert metadata['probeSerial']=='37FF71064E573436A69C1B43'
        assert metadata['identity']['deviceIdRegister']&0xfff==0x423 and metadata['identity']['flashKiB']==256
        assert metadata['cfsr']==metadata['hfsr']==0
        assert sha(image)==metadata['imageSha256'];images+=1;physical+=1
        for name,digest in metadata['logs'].items():assert sha(folder/name)==digest;logs+=1
        expected={'program':image.read_bytes(),'results':struct.pack('<'+str(len(actual))+'I',*actual)}
        for kind,attempts in metadata['readbackAttempts'].items():
            data=[]
            for attempt in attempts:
                path=folder/attempt['file'];assert sha(path)==attempt['sha256']
                data.append(path.read_bytes());assert len(data[-1])==attempt['bytes']
            assert len(data)>=2 and data[-1]==data[-2]
            if kind in expected:assert data[-1]==expected[kind]
    before=read('hardware-record-extract-before.json')
    assert before['status'].startswith('incorrect Release result reproduced')
    for row in before['cases']:
        out=ROOT/'build/record-extract-investigation/STM32F401CC'/row['mode']
        audit(out/'RecordExtractProbe.bin',out/'hardware-before',row['hardware'],[*row['actual'],0x600D0092])
        assert row['matchesOracle']==(row['mode']!='release') and row['matchesEmulation']
    fixed=read('record-extraction-after.json');assert fixed['status']=='passed'
    for row in fixed['images']:
        out=ROOT/'build/record-extraction-tests/after'/row['target']/row['profile'];image=out/'RecordExtractionProbe.bin'
        assert sha(image)==row['imageSha256'] and row['actual']==fixed['expected'];images+=1
        if 'hardware'in row:
            hw=row['hardware'];assert hw['actual']==fixed['expected'] and hw['completion']==0x600D0093
            audit(image,out/'hardware',hw['metadata'],[*hw['actual'],hw['completion']])
    usb=read('usb-setup-tests.json');assert usb['status']=='passed' and usb['summary']['images']==396
    for row in usb['images']:
        image=ROOT/'build/usb-setup-tests'/row['target']/f"batch-{row['batch']:03d}"/row['profile']/f"USBSetupProbe{row['batch']:03d}.bin"
        assert sha(image)==row['imageSha256'];images+=1
    hwusb=read('hardware-f401-usb-setup-tests.json');assert hwusb['status']=='passed on physical F401'
    assert hwusb['softwareReportSha256']==inputs['usb-setup-tests.json']
    for row in hwusb['cases']:
        out=ROOT/'build/usb-setup-tests/STM32F401CC/batch-000'/row['profile']
        assert row['actual']==row['expected'] and row['completionMarker']==0x600D0091
        audit(out/'USBSetupProbe000.bin',out/'hardware',row['hardware'],[*row['actual'],row['completionMarker']])
    for report in (fixed,usb,hwusb):
        assert report['fpcSha256']==sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe')
        for path,digest in report['sourceHashes'].items():assert sha(ROOT/path)==digest,path
    manifest_path=ROOT/'reports/extraction-regressions.json'
    if manifest_path.exists() and json.loads(manifest_path.read_bytes())['status']=='passed':
        manifest=read('extraction-regressions.json')
        folders={'hardware-f401-interrupt-tests.json':'hardware-f401-interrupts',
                 'hardware-f401-nvic-tests.json':'hardware-f401-nvic',
                 'hardware-f401-systick-tests.json':'hardware-f401-systick',
                 'hardware-f401-const-pointer-tests.json':'const-pointer-tests/STM32F401CC',
                 'hardware-f401-usb-state-tests.json':'usb-device-state-tests/STM32F401CC'}
        for job in manifest['reports']:
            if not job['hardwareExecuted']:continue
            data=read(job['report']);assert inputs[job['report']]==job['reportSha256'] and data['hardwareTested']
            for row in data['cases']:
                out=ROOT/'build'/folders[job['report']]
                if 'form'in row:out=out/row['form']
                out=out/row['profile'];candidates=[p for p in out.glob('*.bin') if sha(p)==row['imageSha256']]
                assert len(candidates)==1,(job['report'],row['profile'],candidates)
                assert row['actual']==row['expected']
                audit(candidates[0],out/'hardware',row['hardware'],[*row['actual'],row['completionMarker']])
    result={'status':'passed','hardwareAccessed':False,'scope':'Read-only audit of existing actual hardware evidence; no new execution.',
        'sourceHashes':{'tests/verify_extraction_evidence.py':sha(Path(__file__))},'inputReports':inputs,
        'summary':{'imageReferencesChecked':images,'physicalRunsAudited':physical,'hardwareLogsChecked':logs}}
    (ROOT/'reports/extraction-evidence-audit.json').write_bytes((json.dumps(result,indent=2)+'\n').encode());print(result['summary'])
if __name__=='__main__':main()

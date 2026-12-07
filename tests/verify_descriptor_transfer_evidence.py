"""Read-only validation of descriptor-transfer images, source hashes and physical readbacks."""
import json,struct
import run_usb_descriptor_transfer as sw
ROOT=sw.ROOT

def main():
    inputs={};images=logs=0
    def read(name):
        p=ROOT/'reports'/name;inputs[name]=sw.sha(p);return json.loads(p.read_bytes())
    software=read('usb-descriptor-transfer-tests.json');hardware=read('hardware-f401-usb-descriptor-transfer-tests.json')
    assert software['status']=='passed' and hardware['status']=='passed on physical F401'
    assert hardware['softwareReportSha256']==inputs['usb-descriptor-transfer-tests.json']
    assert software['datasetSha256']==sw.digest(sw.scenarios())
    groups=sw.batches();seen=set()
    for report in (software,hardware):
        assert report['fpcSha256']==sw.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe')
        for collection in ('sourceHashes','legacyHashes'):
            for path,digest in report[collection].items():assert sw.sha(ROOT/path)==digest,path
    for row in software['images']:
        key=(row['target'],row['batch'],row['profile']);assert key not in seen;seen.add(key)
        index=row['batch'];name=f'USBDescriptorTransferProbe{index:03d}';rows=groups[index]
        out=sw.WORK/row['target']/f'batch-{index:03d}'/row['profile']
        assert sw.sha(out/(name+'.bin'))==row['imageSha256'];images+=1
        source=sw.WORK/'input'/f'batch-{index:03d}'/(name+'.mpas')
        assert sw.sha(source)==row['sourceSha256'] and sw.digest(rows)==row['caseDataSha256']
        expected=[v for r in rows for v in sw.reference(r)]+[0,0]
        assert sw.digest(expected)==row['expectedSha256'] and len(expected)==row['checkedValues']
    assert len(seen)==len(groups)*len(sw.TARGETS)*2
    hwseen=set()
    for row in hardware['cases']:
        key=(row['batch'],row['profile']);assert key not in hwseen;hwseen.add(key)
        index=row['batch'];name=f'USBDescriptorTransferProbe{index:03d}'
        out=sw.WORK/'STM32F401CC'/f'batch-{index:03d}'/row['profile'];folder=out/'hardware'
        expected=[v for r in groups[index] for v in sw.reference(r)]+[0,0]
        assert row['expected']==row['actual']==expected and row['completionMarker']==sw.MARKER
        hw=row['hardware'];image=out/(name+'.bin')
        assert sw.sha(image)==row['imageSha256']==hw['imageSha256'];images+=1
        assert hw['probeSerial']=='37FF71064E573436A69C1B43'
        assert hw['identity']['deviceIdRegister']&0xfff==0x423 and hw['identity']['flashKiB']==256
        assert hw['cfsr']==hw['hfsr']==0
        assert hw['completionPoisonedBeforeReset'] and hw['resultReadbackRepeated']
        for path,digest in hw['logs'].items():assert sw.sha(folder/path)==digest;logs+=1
        values=[*expected,sw.MARKER]
        for kind,attempts in hw['readbackAttempts'].items():
            data=[]
            for attempt in attempts:
                path=folder/attempt['file'];assert sw.sha(path)==attempt['sha256']
                data.append(path.read_bytes());assert len(data[-1])==attempt['bytes']
            assert len(data)>=2 and data[-1]==data[-2]
            if kind=='program':assert data[-1]==image.read_bytes()
            elif kind=='results':assert data[-1]==struct.pack('<'+str(len(values))+'I',*values)
            elif kind=='faults':assert struct.unpack('<6I',data[-1])[:2]==(0,0)
            else:raise AssertionError(kind)
    assert len(hwseen)==len(groups)*2
    result={'status':'passed','hardwareAccessed':False,'inputReports':inputs,
      'sourceHashes':{'tests/verify_descriptor_transfer_evidence.py':sw.sha(ROOT/'tests/verify_descriptor_transfer_evidence.py')},
      'summary':{'imageReferencesChecked':images,'physicalRunsAudited':len(hwseen),'hardwareLogsChecked':logs}}
    (ROOT/'reports/usb-descriptor-transfer-evidence-audit.json').write_bytes((json.dumps(result,indent=2)+'\n').encode())
    print(result['summary'])
if __name__=='__main__':main()

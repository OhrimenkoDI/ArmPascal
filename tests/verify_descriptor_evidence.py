"""Read-only hash and readback audit; does not access the programmer."""
import json,struct
import run_usb_descriptors as sw
ROOT=sw.ROOT
def expected(family,rows):return [v for r in rows for v in (sw.reference(r)[0] if family=='span' else sw.lookup(family,r))]
def main():
    inputs={};images=logs=0
    def read(name):
        p=ROOT/'reports'/name;inputs[name]=sw.sha(p);return json.loads(p.read_bytes())
    software=read('usb-descriptor-tests.json');hardware=read('hardware-f401-usb-descriptor-tests.json')
    assert software['status']=='passed' and hardware['status']=='passed on physical F401'
    assert hardware['softwareReportSha256']==inputs['usb-descriptor-tests.json']
    groups={(f,i):rows for f,i,rows in sw.cases()};seen=set();hwseen=set()
    def paths(row):
        family,index=row['family'],row['batch']
        name=f'USBDescriptorSpan{index:03d}' if family=='span' else f'USBLookup{family}{index:03d}'
        out=sw.WORK/row.get('target','STM32F401CC')/f'{family}-{index:03d}'/row['profile']
        return name,out,sw.WORK/'input'/name/(name+'.mpas')
    for report in (software,hardware):
        assert report['fpcSha256']==sw.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe')
        for collection in ('sourceHashes','legacyHashes'):
            for path,digest in report[collection].items():assert sw.sha(ROOT/path)==digest,path
    for row in software['images']:
        key=(row['target'],row['family'],row['batch'],row['profile']);assert key not in seen;seen.add(key)
        name,out,source=paths(row);rows=groups[(row['family'],row['batch'])];values=expected(row['family'],rows)
        assert sw.sha(out/(name+'.bin'))==row['imageSha256'];images+=1
        assert sw.sha(source)==row['sourceSha256'] and sw.digest(rows)==row['caseDataSha256']
        assert sw.digest(values)==row['expectedSha256'] and len(values)==row['checkedValues']
    assert len(seen)==len(groups)*len(sw.TARGETS)*2
    for row in hardware['cases']:
        key=(row['family'],row['batch'],row['profile']);assert key not in hwseen;hwseen.add(key)
        name,out,source=paths(row);folder=out/'hardware';values=expected(row['family'],groups[key[:2]])
        assert row['expected']==row['actual']==values and row['completionMarker']==sw.MARKER
        assert sw.sha(source)==row['sourceSha256']
        hw=row['hardware'];image=out/(name+'.bin')
        assert sw.sha(image)==row['imageSha256']==hw['imageSha256'];images+=1
        assert hw['probeSerial']=='37FF71064E573436A69C1B43'
        assert hw['identity']['deviceIdRegister']&0xfff==0x423 and hw['identity']['flashKiB']==256
        assert hw['cfsr']==hw['hfsr']==0 and hw['completionPoisonedBeforeReset'] and hw['resultReadbackRepeated']
        for path,digest in hw['logs'].items():assert sw.sha(folder/path)==digest;logs+=1
        oracle=[*values,sw.MARKER]
        for kind,attempts in hw['readbackAttempts'].items():
            data=[]
            for attempt in attempts:
                path=folder/attempt['file'];assert sw.sha(path)==attempt['sha256']
                data.append(path.read_bytes());assert len(data[-1])==attempt['bytes']
            assert len(data)>=2 and data[-1]==data[-2]
            if kind=='program':assert data[-1]==image.read_bytes()
            elif kind=='results':assert data[-1]==struct.pack('<'+str(len(oracle))+'I',*oracle)
            elif kind=='faults':assert struct.unpack('<6I',data[-1])[:2]==(0,0)
            else:raise AssertionError(kind)
    assert len(hwseen)==len(groups)*2
    result={'status':'passed','hardwareAccessed':False,'inputReports':inputs,
      'sourceHashes':{'tests/verify_descriptor_evidence.py':sw.sha(ROOT/'tests/verify_descriptor_evidence.py')},
      'summary':{'imageReferencesChecked':images,'physicalRunsAudited':len(hwseen),'hardwareLogsChecked':logs}}
    (ROOT/'reports/usb-descriptor-evidence-audit.json').write_bytes((json.dumps(result,indent=2)+'\n').encode());print(result['summary'])
if __name__=='__main__':main()

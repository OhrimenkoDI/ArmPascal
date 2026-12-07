"""Read-only inventory of the copied Servo USB boundary; no compilation/hardware."""
import hashlib,json,re
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
SOURCE='legacy-snapshots/autonomy-20261206/ServoEEPROM/uUSBOTGCDC401.mpas'
SOURCE_SHA='40da70676bf0ac983edef12cb17dbd05982a81a6f45e3c401159d6fdcc9f32c5'
LISTING='legacy-snapshots/listings-20261207/ServoEEPROM/ServoEEPROM.lst'
LISTING_SHA='a9c92f39c57e1dd9833b17e3e8c9cdfdc424121d8ab85f6d91905a21a227cfe1'
PUBLIC=('USBOTGCDCInit','USBOTGCDCProcess','USBOTGCDCAvailable','USBOTGCDCReadByte','USBOTGCDCConfigured','SendBufUSBOTGCDC')
LABELS=('_Gen_Enable','_Gen_Read','_Gen_Write','_USB_Polling_Proc','_USBOTGCDCConfigured','__Lib_USB_32F4xx_USBD_SetAddress','__Lib_USB_32F4xx_USBD_SetConfig')
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()

def main():
    source=ROOT/SOURCE;listing=ROOT/LISTING
    assert sha(source)==SOURCE_SHA and sha(listing)==LISTING_SHA
    manifest=json.loads((source.parent/'corpus-manifest.json').read_bytes())
    assert next(f['sha256'] for f in manifest['files'] if f['path']==source.name)==SOURCE_SHA
    inventory=json.loads((ROOT/'reports/legacy-listing-inventory.json').read_bytes())
    assert next(r['sha256'] for r in inventory['files'] if r['project']=='ServoEEPROM')==LISTING_SHA
    text=source.read_text(encoding='cp1251');lines=text.splitlines();assembly=listing.read_text(encoding='cp1251').splitlines()
    report={'status':'completed static audit','createdUtc':datetime.now(timezone.utc).isoformat(),
        'hardwareTested':False,'codeGenerated':False,
        'scope':'Read-only copied sources and saved listing; independently identify required API and semantic gaps. This is not a USB implementation, ARM execution or proof of a historical build matching all current inputs.',
        'sourceHashes':{'tools/audit_usb_replacement.py':sha(Path(__file__)),SOURCE:SOURCE_SHA,LISTING:LISTING_SHA},
        'publicAPI':[],'externals':[],'listingEntries':[]}
    interface=text.split('implementation',1)[0]
    for name in PUBLIC:
        declaration=re.search(r'(?im)^(?:procedure|function)\s+'+name+r'\b[^;]*;',interface)
        assert declaration,name
        calls=[]
        for filename in ('ServoEEPROM.mpas','uCLI6.mpas'):
            path=source.parent/filename;report['sourceHashes'][path.relative_to(ROOT).as_posix()]=sha(path)
            for number,line in enumerate(path.read_text(encoding='cp1251').splitlines(),1):
                if re.search(r'\b'+name+r'\s*\(',line,re.I):calls.append({'file':filename,'line':number})
        report['publicAPI'].append({'name':name,'declaration':declaration[0],'line':text[:declaration.start()].count('\n')+1,'callSites':calls})
    for match in re.finditer(r'(?im)^\s*(_Lib_USB_\w+)\s*:\s*([^;]+);\s*external;',interface):
        report['externals'].append({'name':match[1],'kind':'variable','line':text[:match.start()].count('\n')+1})
    for match in re.finditer(r'(?im)^function\s+(_Lib_USB_\w+)\([^)]*\)\s*:\s*\w+;\s*external;',interface):
        report['externals'].append({'name':match[1],'kind':'function','line':text[:match.start()].count('\n')+1})
    assert len(report['externals'])==8,report['externals']
    for label in LABELS:
        start=assembly.index(label+':');end=assembly.index('; end of '+label,start)
        body='\n'.join(assembly[start:end+1])
        report['listingEntries'].append({'label':label,'firstLine':start+1,'lastLine':end+1,
            'normalizedTextSha256':hashlib.sha256(body.encode('cp1251')).hexdigest()})
    predicate='result := ((OTG_FS_DEVICE_FS_DCFG shr 4) and 0x7F) <> 0;'
    assert sum(predicate in line for line in lines)==1
    report['configuredPredicate']={'sourceLine':next(i for i,line in enumerate(lines,1) if predicate in line),
        'expression':predicate,'classification':'Application API semantic mismatch, not a demonstrated compiler defect',
        'registerField':'OTG_FS_DCFG.DAD bits 10:4 are device address, not configuration state',
        'observedCaller':'ServoEEPROM uses this function for its status LED; intended LED meaning remains a user decision',
        'counterexample':{'address':5,'configuration':0,'rawDcfgAddressBits':5<<4,'legacyPredicate':bool(((5<<4)>>4)&127),'configured':False},
        'evidence':'Source and saved listing implement the address predicate. ST documentation and middleware distinguish Addressed from Configured. The counterexample is a model, not an observed USB session.'}
    report['sources']=[
        {'url':'https://www.st.com/resource/en/reference_manual/dm00096844-stm32f401xb-c-and-stm32f401xd-e-advanced-arm-based-32-bit-mcus-stmicroelectronics.pdf#page=731','locator':'RM0368 Rev6, section22.16.4, DCFG.DAD bits10:4'},
        {'url':'https://github.com/STMicroelectronics/stm32-mw-usb-device/blob/master/Core/Src/usbd_ctlreq.c','locator':'USBD_SetAddress / USBD_SetConfig; reference inspected 2026-12-07; mutable upstream URL, not a vendored dependency'}]
    report['notes']=[
        'Do not expose or emulate closed _Lib_USB symbols in the replacement. Preserve the six application-facing calls through an explicit owned-unit selection.',
        'The saved Gen_Read/Gen_Write listing checks a software state byte equal to3 before transfer; USBOTGCDCConfigured only checks DCFG address. Saved label locations are evidence, not a stable ABI contract.',
        'SendBufUSBOTGCDC retries while sent=0 without a timeout/disconnect result. Record this policy choice rather than silently changing the immutable source.',
        'Hardware test access is currently compute/core IRQ only; full application also drives PWM/DMA. Do not execute it just because it links.',
        'ST-Link connection does not establish a USB data connection to the target, a known oscillator, or valid48MHz USB clock. These remain bring-up prerequisites.']
    assert sha(source)==SOURCE_SHA and sha(listing)==LISTING_SHA
    output=ROOT/'reports/usb-replacement-audit.json'
    output.write_bytes((json.dumps(report,indent=2,ensure_ascii=False)+'\n').encode())
    print('USB boundary:',len(report['publicAPI']),'public functions,',len(report['externals']),'closed externals,',len(report['listingEntries']),'listing spans; original sources unchanged; no compilation/hardware.')

if __name__=='__main__':main()

"""Bounded descriptor spans and lookup against independent bytes and legacy copies."""
import json,hashlib,struct
from datetime import datetime,timezone
from unittest.mock import patch
import apc
import run_record_layout as layout
from compat.targets import TARGETS
from compat.corpus import verify_snapshot
from emulator_version import engine_info
from unicorn import UC_HOOK_MEM_READ,UC_HOOK_MEM_WRITE,UC_MEM_WRITE
ROOT=apc.ROOT;WORK=ROOT/'build/usb-descriptor-tests';MARKER=0x600D0095;BATCH=24
UNIT=ROOT/'libraries/usb/ArmUSBDescriptors.mpas'
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
digest=lambda x:hashlib.sha256(json.dumps(x,separators=(',',':')).encode()).hexdigest()
SERVO=ROOT/'legacy-snapshots/autonomy-20261206/ServoEEPROM/USBdsc.mpas'
H743=ROOT/'legacy-snapshots/autonomy-20261206/RFGrountH743/USB/uUSBDescCDC.mpas'
LEGACY={SERVO:'7ce50223a5982d55b822b3e166b2397865ec8e390c43051a0e85067a2c6cb8bd',H743:'429f0fcdb17f100e4cb69ca0ea2a04197f643a78d2d5207e83ebac9c7aaf7df1'}

def scenarios():
    rows=[]
    bases=[(1,18,[18,1,0,2,2,0,0,64]),(2,67,[9,2,67,0,2,1,0,128]),(3,6,[6,3,9,4,17,4,0,0])]
    def add(kind,cap,mode,lang,raw):
        row=(kind,cap,mode,lang,*raw)
        if row not in rows:rows.append(row)
    for kind,cap,raw in bases:
        add(kind,cap,0,0x409,raw)
        for value in (0,1,2,3,4,8,9,17,18,19,66,67,68,253,254,255):
            r=raw.copy();r[0]=value;add(kind,cap,0,0x409,r)
        for value in (0,1,2,3,4,8,9,17,18,19,66,67,68,254,255,256):add(kind,value,0,0x409,raw)
        for value in (0,1,2,3,4,6,7,128,255):add(value,cap,0,0x409,raw)
        for value in (0,1,2,3,255):
            r=raw.copy();r[1]=value;add(kind,cap,0,0x409,r)
        add(kind,cap,1,0x409,raw);add(kind,65535,2,0x409,raw)
        for lang in (0,1,0x409,0x411,0xFFFF):add(kind,cap,0,lang,raw)
    for total in (0,1,8,9,10,66,67,68,255,256,257,65535):
        add(2,256,0,0x409,[9,2,total&255,total>>8,2,1,0,128])
    for header in (2,4,6,254,255):
        for lang in (0,0x409,0x411,0xFFFF):add(3,256,0,lang,[header,3,9,4,17,4,0,0])
    return rows

def span(raw,cap,kind,mode):
    # Parse complete header bytes with Python, independently of target pointer steps.
    if kind not in (1,2,3) or mode or cap<2:return None,[]
    trace=[1,2];n,t=raw[:2]
    if t!=kind or not 2<=n<=cap:return None,trace
    if kind==1:return (18 if n==18 else None),trace
    if kind==3:return (n if n%2==0 else None),trace
    if n!=9:return None,trace
    trace += [3,4];total=int.from_bytes(raw[2:4],'little')
    return (total if 9<=total<=cap else None),trace

def reference(row):
    kind,cap,mode,lang,*head=row;raw=bytes(head)+bytes(248)
    n,trace=span(raw,cap,kind,mode);found=False
    if lang:
        size,reads=span(raw,cap,3,mode);trace+=reads
        if size is not None and size>=4:
            for offset in range(2,size,2):
                trace += [offset+1,offset+2]
                if int.from_bytes(raw[offset:offset+2],'little')==lang:found=True;break
    return [int(n is not None),0xABCD if n is None else n,int(found),0xC3,0x3C],trace

def specs(family):
    config=bytes.fromhex('09 02 43 00 02 01 00 80 32 09 04 00 00 01 02 02 01 00 05 24 00 10 01 05 24 01 00 01 04 24 02 02 05 24 06 00 01 07 05 82 03 08 00 10 09 04 01 00 02 0A 00 00 00 07 05 01 02 40 00 00 07 05 81 02 40 00 00')
    device=bytes.fromhex('12 01 00 02 02 00 00 40 BC 2D '+('02' if family=='servo' else '03')+' 04 00 01 01 02 03 01')
    strings=['Okhrimenko','ServoEEPROM VCP' if family=='servo' else 'RFGrountH743 VCP','F401-CDC-00001' if family=='servo' else 'H743-CDC-00001']
    texts=[bytes([len(s)*2+2,3])+s.encode('utf-16le') for s in strings]
    return [device,config,bytes.fromhex('04 03 09 04'),*texts]

def requests():
    return [(kind*256+index,lang) for kind in (1,2,3) for index in (0,1,2,3,4,255) for lang in (0,0x409,0x411,65535)]+[(k*256,0) for k in (0,4,6,7,255)]

def lookup(family,row):
    value,lang=row;kind,index=divmod(value,256);slot=None
    if kind in (1,2) and index==0 and lang==0:slot=kind-1
    if kind==3 and index==0:slot=2
    if kind==3 and 1<=index<=3 and lang==0x409:slot=2+index
    if slot is None:return [0,0xABCD,1]
    raw=specs(family)[slot];return [1,len(raw),1,*raw]

def write(name,text):
    p=WORK/'input'/name/(name+'.mpas');p.parent.mkdir(parents=True,exist_ok=True)
    p.write_bytes(text.replace('\n','\r\n').encode('ascii'));return p

def prepare_span(index,rows):
    name=f'USBDescriptorSpan{index:03d}';expected=[v for r in rows for v in reference(r)[0]];count=len(expected)
    inputs=','.join(str(v) for r in rows for v in r)
    source=f'''program {name};uses ArmUSBDescriptors;
const Inputs:array[{len(rows)*12}]of word=({inputs});
var Raw:array[258]of byte;Gate:byte;Entry:TUSBDescriptorEntry;
 Results:array[0..{count}]of dword;I,J,B,C,N:word;Ok,Found:boolean;
procedure Mark(var Flag:byte;Value:byte);begin Flag:=Value;end;
begin C:=0;Mark(Gate,0);
 for I:=0 to {len(rows)-1} do begin
  B:=I*12;Raw[0]:=$C3;Raw[257]:=$3C;
  for J:=1 to 256 do Raw[J]:=0;
  for J:=0 to 7 do Raw[J+1]:=byte(Inputs[B+4+J]);
  Entry.Address:=dword(@Raw[1]);Entry.Capacity:=Inputs[B+1];
  if Inputs[B+2]=1 then Entry.Address:=0;
  if Inputs[B+2]=2 then Entry.Address:=$FFFFFFF0;
  N:=$ABCD;Mark(Gate,1);Ok:=USBDescriptorSpan(Entry,byte(Inputs[B]),N);
  Found:=USBDescriptorHasLanguage(Entry,Inputs[B+3]);Mark(Gate,0);
  Results[C]:=0;if Ok then Results[C]:=1;inc(C);
  Results[C]:=N;inc(C);Results[C]:=0;if Found then Results[C]:=1;inc(C);
  Results[C]:=Raw[0];inc(C);Results[C]:=Raw[257];inc(C);
 end;
 Results[{count}]:=${MARKER:X};while true do;end.
'''
    return write(name,source),[UNIT],expected

def prepare_lookup(family,index,rows):
    servo=family=='servo';legacy=SERVO if servo else H743
    names=['device_dsc','configDescriptor1','strd1','strd2','strd3','strd4'] if servo else ['USBDeviceDesc','USBConfigDesc','USBStrLangID','USBStrManufacturer','USBStrProduct','USBStrSerial']
    fields=['Device','Configuration','Languages','Manufacturer','Product','Serial']
    expected=[v for row in rows for v in lookup(family,row)];count=len(expected)
    name=f'USBLookup{family}{index:03d}';unit='USBdsc' if servo else 'uUSBDescCDC'
    body=[]
    for field,n in zip(fields,names):body.append(f'Catalog.{field}.Address:=dword(@{n});Catalog.{field}.Capacity:=SizeOf({n});')
    body.append('Catalog.TextLanguage:=$0409;C:=0;')
    for value,lang in rows:
        # Independent expected address selection is verified inside the target;
        # every byte of a successful descriptor is also returned to the host.
        exp=lookup(family,(value,lang));kind,idx=divmod(value,256)
        slot=kind-1 if kind in (1,2) else 2+idx
        body+=['View.Address:=$12345678;View.Count:=$ABCD;',f'Ok:=USBFindDescriptor(Catalog,{value},{lang},View);',
         'Results[C]:=0;if Ok then Results[C]:=1;inc(C);Results[C]:=View.Count;inc(C);Results[C]:=0;']
        if exp[0]:body.append(f'if View.Address=dword(@{names[slot]}) then Results[C]:=1;inc(C);')
        else:body.append('if View.Address=$12345678 then Results[C]:=1;inc(C);')
        if exp[0]:body += [f'P:=@{names[slot]};for J:=0 to {exp[1]-1} do begin Results[C]:=P^;inc(P);inc(C);end;']
    source=f'''program {name};uses {unit},ArmUSBDescriptors;
var Catalog:TUSBDescriptorCatalog;View:TUSBDescriptorView;
 Results:array[0..{count}]of dword;C,J:word;Ok:boolean;P:^byte;
begin
'''+ '\n'.join(body)+f'\nResults[{count}]:=${MARKER:X};while true do;end.\n'
    return write(name,source),[legacy,UNIT],expected

def cases():
    result=[];allrows=scenarios()
    for i in range(0,len(allrows),BATCH):result.append(('span',i//BATCH,allrows[i:i+BATCH]))
    for family in ('servo','h743'):
        rows=requests()
        for i in range(0,len(rows),BATCH):result.append((family,i//BATCH,rows[i:i+BATCH]))
    return result

def prepare(family,index,rows):return prepare_span(index,rows) if family=='span' else prepare_lookup(family,index,rows)

def observe(out,name,count,target,family,rows):
    trace=[];original=layout.Uc
    if family!='span':return layout.observe(out,name,count,MARKER,target)
    symbols={p[2]:int(p[0],16) for line in (out/(name+'.symbols.txt')).read_text().splitlines() if len(p:=line.split())==3}
    address=lambda suffix:next(v for k,v in symbols.items() if k.endswith('_$$_'+suffix))
    raw=address('RAW');gate=address('GATE')
    def factory(*args,**kwargs):
        cpu=original(*args,**kwargs);model=cpu.ctl_set_cpu_model
        def access(uc,kind,addr,size,value,user):
            if raw<=addr<raw+258 and bytes(uc.mem_read(gate,1))==b'\1':
                assert kind!=UC_MEM_WRITE,'descriptor was written'
                assert size==1,'descriptor load wider than Byte'
                trace.append(addr-raw)
        def set_model(value):model(value);cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,access)
        cpu.ctl_set_cpu_model=set_model;return cpu
    with patch.object(layout,'Uc',factory):actual,stats=layout.observe(out,name,count,MARKER,target)
    expected=[v for r in rows for v in reference(r)[1]]
    assert trace==expected,(target.name,name,'read trace differs',trace[:30],expected[:30])
    stats['descriptorReads']={'byteLoads':len(trace),'traceSha256':digest(trace),'noInputWrites':True}
    return actual,stats

def main():
    for p,h in LEGACY.items():assert sha(p)==h;verify_snapshot(p.parent if p==SERVO else p.parent.parent)
    tracked=['tests/run_usb_descriptors.py','tests/run_record_layout.py','apc.py','libraries/usb/ArmUSBDescriptors.mpas']
    tracked+=sorted(p.relative_to(ROOT).as_posix() for p in (ROOT/'compat').glob('*.py'))
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareTested':False,
      'scope':'Read-only descriptor span/language/catalog lookup. Full unchanged ServoEEPROM and H743 descriptor units. One configuration, three text strings, one text language; no class/endpoint validation, USB transfer or peripheral.',
      'sourceHashes':{p:sha(ROOT/p) for p in tracked},'legacyHashes':{p.relative_to(ROOT).as_posix():h for p,h in LEGACY.items()},
      'fpcSha256':sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),'emulator':engine_info(),'datasetSha256':digest(cases()),'images':[]}
    output=ROOT/'reports/usb-descriptor-tests.json'
    try:
        prepared=[(f,i,rows,*prepare(f,i,rows)) for f,i,rows in cases()]
        for target in TARGETS.values():
            for family,index,rows,source,units,expected in prepared:
                for profile in ('debug','release'):
                    out=WORK/target.name/f'{family}-{index:03d}'/profile;built=apc.build(source,units,out,profile,target=target.name)
                    actual,stats=observe(out,source.stem,len(expected),target,family,rows)
                    assert actual==expected,(target.name,family,index,profile,[(i,a,b) for i,(a,b) in enumerate(zip(actual,expected)) if a!=b][:12])
                    report['images'].append({'target':target.name,'family':family,'batch':index,'profile':profile,'imageSha256':built['sha256'],
                      'sourceSha256':sha(source),'expectedSha256':digest(expected),'caseDataSha256':digest(rows),'cases':len(rows),
                      'checkedValues':len(expected),'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],'execution':stats})
            print(target.name,'descriptor spans and both immutable legacy units pass',flush=True)
        report['summary']={'images':len(report['images']),'spanScenarios':len(scenarios()),'lookupRequestsPerLegacyUnit':len(requests()),
          'checkedValues':sum(r['checkedValues'] for r in report['images'])};report['status']='passed'
        for p,h in LEGACY.items():assert sha(p)==h;verify_snapshot(p.parent if p==SERVO else p.parent.parent)
    except Exception as exc:report.update(status='failed',error=str(exc));raise
    finally:output.write_bytes((json.dumps(report,indent=2)+'\n').encode())
if __name__=='__main__':main()

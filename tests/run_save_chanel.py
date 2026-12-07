"""Byte-identical SaveChanel from the ServoEEPROM snapshot, computation only."""
import json,struct,hashlib
import compare_targets as native
from compat.frontend import tokenize
from compat.targets import get_target
from emulator_version import engine_info
import apc
from unicorn import (Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS,
    UC_HOOK_MEM_WRITE,UC_HOOK_MEM_READ,UC_MEM_READ,UC_PROT_READ,UC_PROT_EXEC)
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_XPSR

ROOT=native.ROOT;WORK=ROOT/'build/save-chanel-tests'
SNAPSHOT=ROOT/'legacy-snapshots/autonomy-20261206/ServoEEPROM/uTim3DMA401.mpas'
SNAPSHOT_SHA='8220aa19fd8d9d1f84132a0c7c96d1cafccb49770035e5a3040fb46457e040d8'
MARKER=0x600D0085
INPUTS=list(range(2048))+[2048,2049,4095,32767,32768,65535]


def extract():
    data=SNAPSHOT.read_bytes();assert hashlib.sha256(data).hexdigest()==SNAPSHOT_SHA
    manifest=json.loads((SNAPSHOT.parent/'corpus-manifest.json').read_text(encoding='utf-8'))
    assert next(f['sha256'] for f in manifest['files'] if f['path']==SNAPSHOT.name)==SNAPSHOT_SHA
    text=data.decode('cp1251');tokens=[t for t in tokenize(text) if t.kind not in ('space','comment')]
    keys=[t.text.lower() for t in tokens];impl=keys.index('implementation')
    start=next(i for i in range(impl,len(keys)-1) if keys[i:i+2]==['procedure','savechanel'])
    body=next(i for i in range(start,len(keys)) if keys[i]=='begin')
    depth=1
    for end in range(body+1,len(keys)):
        if keys[end]=='begin':depth+=1
        elif keys[end]=='end':depth-=1
        if not depth:break
    assert keys[end+1]==';'
    a,b=tokens[start].start,tokens[end+1].end
    raw=data[a:b];assert raw.isascii()
    info={'byteStart':a,'byteEndExclusive':b,'firstLine':tokens[start].line,
          'lastLine':tokens[end].line,'sha256':hashlib.sha256(raw).hexdigest()}
    return raw,info


def reference(value):
    tail=[0xa500+i for i in range(16,75)]
    if value>=2048:frame=[0]*16
    else:
        payload=value<<1
        checksum=(payload^(payload>>4)^(payload>>8))&15
        bits=[(value>>i)&1 for i in range(10,-1,-1)]+[0]+[(checksum>>i)&1 for i in range(3,-1,-1)]
        frame=[65 if bit else 32 for bit in bits]
    return frame+tail+[value]


def prepare(raw):
    header='''program SaveChanelProbe;
type tarTIM=array[0..74]of word;
var VarCW1,VarCW0:word;Channel:tarTIM;
    Results:array[0..77]of dword;Seed:dword;I,InputValue:word;
'''
    suffix='''
begin
  VarCW1:=65;VarCW0:=32;Results[76]:=0;Results[77]:=0;
  for Seed:=0 to 2053 do begin
    if Seed<2048 then InputValue:=Seed else case Seed of
      2048:InputValue:=2048;2049:InputValue:=2049;2050:InputValue:=4095;
      2051:InputValue:=32767;2052:InputValue:=32768;2053:InputValue:=65535;
    end;
    for I:=0 to 74 do Channel[I]:=$A500+I;
    SaveChanel(Channel,InputValue);
    for I:=0 to 74 do Results[I]:=Channel[I];
    Results[75]:=InputValue;Results[76]:=Seed+1;
  end;
  Results[77]:=$600D0085;while true do;
end.
'''
    p=WORK/'inputs/SaveChanelProbe.mpas';p.parent.mkdir(parents=True,exist_ok=True)
    # Original span remains byte-for-byte; only the new surrounding harness is CRLF.
    p.write_bytes(header.replace('\n','\r\n').encode('ascii')+raw+suffix.replace('\n','\r\n').encode('ascii'))
    assert raw in p.read_bytes()
    return p


def observe(out,built,target,compiler,fpc):
    config=native.machine(target,None if fpc else compiler)
    cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS);cpu.ctl_set_cpu_model(config['cpuModel'])
    for base,size in config['regions']:cpu.mem_map(base,size)
    for base,size in config['ramRegions']:cpu.mem_write(base,b'\xa5'*size)
    cpu.mem_map(0x22000000,0x2000000)
    image=(out/'SaveChanelProbe.bin').read_bytes();cpu.mem_write(config['flashBase'],image)
    cpu.mem_protect(config['flashBase'],(len(image)+4095)//4096*4096,UC_PROT_READ|UC_PROT_EXEC)
    if fpc:
        symbols={p[2]:int(p[0],16) for line in (out/'SaveChanelProbe.symbols.txt').read_text().splitlines() if len(p:=line.split())==3}
        def symbol(name):return next(v for k,v in symbols.items() if k.endswith('_$$_'+name.upper()))
    else:
        def symbol(name):return next(s['address'] for s in built['symbols'] if s['name']=='_'+name)
    results=symbol('Results');frame=results+76*4;done=results+77*4
    sp,reset=struct.unpack('<II',image[:8]);cpu.reg_write(UC_ARM_REG_SP,sp);cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
    state={'frames':0,'done':False,'aliasReads':0};digest=hashlib.sha256();examples={}
    def alias(uc,access,address,size,value,user):
        assert access==UC_MEM_READ and size==4 and address%4==0
        offset=address-0x22000000;original=0x20000000+(offset>>5);bit=(offset>>2)&7
        assert target.ram_base<=original<target.stack_top
        uc.mem_write(address,((uc.mem_read(original,1)[0]>>bit)&1).to_bytes(4,'little'))
        state['aliasReads']+=1
    def captured(uc,access,address,size,value,user):
        if address==frame and size==4 and value:
            assert value==state['frames']+1 and value<=len(INPUTS)
            raw=bytes(uc.mem_read(results,76*4));actual=list(struct.unpack('<76I',raw))
            source=INPUTS[value-1];expected=reference(source)
            assert actual==expected,(target.name,fpc,source,[(i,a,b) for i,(a,b) in enumerate(zip(actual,expected)) if a!=b][:6])
            digest.update(raw);state['frames']+=1
            if source in (0,1,15,16,1023,1024,2047,2048,65535):examples[str(source)]=actual[:16]
        if address==done and size==4 and value==MARKER:state['done']=True;uc.emu_stop()
    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,alias,begin=0x22000000,end=0x23ffffff)
    cpu.hook_add(UC_HOOK_MEM_WRITE,captured,begin=frame,end=frame+3)
    cpu.hook_add(UC_HOOK_MEM_WRITE,captured,begin=done,end=done+3)
    cpu.emu_start(reset,0,count=50000000)
    assert state.pop('done') and state['frames']==len(INPUTS),state
    if fpc:assert state['aliasReads']==2048*15
    return dict(**state,checkedValues=len(INPUTS)*76,allValuesSha256=digest.hexdigest(),examples=examples)


def main():
    raw,span=extract();source=prepare(raw)
    tracked=['tests/run_save_chanel.py','compat/ram_scopes.py','compat/sbits.py','compat/ram_bits.py',
        'compat/frontend.py','compat/armbuild.py','tests/compare_targets.py','apc.py']
    report={'status':'running','hardwareTested':False,'snapshotSha256':SNAPSHOT_SHA,
        'snapshot':str(SNAPSHOT.relative_to(ROOT)),'copiedSpan':span,'probeSha256':native.sizes.sha(source),
        'sourceHashes':{p:native.sizes.sha(ROOT/p) for p in tracked},'emulator':engine_info(),
        'fpcSha256':native.sizes.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
        'scope':'Byte-identical SaveChanel routine in an independent computation harness; all 2048 accepted values and six rejected inputs, all 75 channel words and caller parameter checked. No timer/DMA/IRQ/clock/pin test and not a complete project.',
        'targets':{}}
    expected_hash=hashlib.sha256(b''.join(struct.pack('<76I',*reference(v)) for v in INPUTS)).hexdigest()
    report['expectedSha256']=expected_hash
    try:
        for name in ('STM32F401CC','STM32F401RC','STM32F401RE'):
            target=get_target(name);native.WORK=WORK/'native';compiler=native.prepare_native(target)
            rows=report['targets'][name]={}
            for label,options in [('native',()),('native-O5-SSA',('-O11111115','-SSA')),('debug',None),('release',None)]:
                fpc=options is None
                if fpc:
                    out=WORK/name/label;built=apc.build(source,[],out,label,target=name)
                else:
                    native.WORK=WORK/'native'/label;out,built=native.build_native(compiler,target,source,[],options=options)
                data=observe(out,built,target,compiler,fpc);assert data['allValuesSha256']==expected_hash
                rows[label]={**data,'binSha256':built['sha256'],'flashBytes':built['flashBytes' if fpc else 'flashBinBytes'],
                    'staticRamBytes':built['staticRamBytes']}
                if not fpc:rows[label]['compilerInputs']=built['inputHashes']
                print(name,label,len(INPUTS),'SaveChanel frames match independent oracle',flush=True)
        assert extract()[1]==span
        report['status']='passed extracted computation; full driver not supported'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/save-chanel-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':main()

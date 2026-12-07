"""Observe native bit assignments and actual MMIO access traces; no hardware."""
import json,re,struct
import compare_targets as native
from compat.targets import TARGETS
from emulator_version import engine_info
import apc
from compat.frontend import translate,CompatibilityError
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS,UC_HOOK_MEM_READ,UC_HOOK_MEM_WRITE,UC_HOOK_CODE,UC_MEM_READ,UC_PROT_READ,UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_XPSR,UC_ARM_REG_PC

ROOT=native.ROOT;WORK=ROOT/'build/bit-investigation';MARKER=0x600D0076
COUNT=45


def prepare():
    source='''program NativeBitProbe;
const Inputs:array[0..7]of byte=(0,1,2,3,128,255,254,127);
var OutputBit:sbit at GPIOA_ODR.2;InputBit:sbit at GPIOA_IDR.B1;
Results:array[0..45]of dword;Phase:dword;Payload:byte;SampleIndex:word;
RamByte:byte;RamWord:word;RamLong:dword;
begin
  SampleIndex:=0;
  while SampleIndex<8 do begin
    Payload:=Inputs[SampleIndex];Phase:=SampleIndex+1;
    GPIOA_ODR:=$A5A50000;OutputBit:=Payload;Results[SampleIndex]:=GPIOA_ODR;
    GPIOA_ODR:=$A5A50004;OutputBit:=Payload;Results[SampleIndex+8]:=GPIOA_ODR;
    Inc(SampleIndex);
  end;
  Phase:=20;GPIOA_ODR:=$A5A50000;
  OutputBit:=1;Results[16]:=GPIOA_ODR;
  OutputBit:=0;Results[17]:=GPIOA_ODR;
  OutputBit:=not OutputBit;Results[18]:=GPIOA_ODR;
  OutputBit:=not OutputBit;Results[19]:=GPIOA_ODR;
  Phase:=21;Results[20]:=InputBit;Results[21]:=InputBit;
  Results[22]:=InputBit+InputBit;Results[23]:=InputBit or InputBit;
  Phase:=22;OutputBit:=InputBit;Results[24]:=GPIOA_ODR;
  Phase:=23;RamByte:=$A5;RamByte.0:=0;RamByte.B7:=0;Results[25]:=RamByte;
  RamByte.7:=1;RamByte.B0:=1;Results[26]:=RamByte;
  Results[27]:=RamByte.7;Results[28]:=RamByte.B1;
  RamWord:=$A55A;RamWord.B15:=0;RamWord.0:=1;Results[29]:=RamWord;
  Results[30]:=RamWord.15;Results[31]:=RamWord.B0;
  RamLong:=$80000000;RamLong.B31:=0;RamLong.0:=1;Results[32]:=RamLong;
  RamLong.31:=1;Results[33]:=RamLong;Results[34]:=RamLong.B31;
  Payload:=2;RamByte.0:=Payload;Results[35]:=RamByte;
  Payload:=3;RamByte.0:=Payload;Results[36]:=RamByte;
  RamByte.0:=not RamByte.0;Results[37]:=RamByte;
  Results[38]:=SizeOf(RamByte);Results[39]:=SizeOf(RamWord);
  Phase:=24;Results[40]:=not RamByte.0;Results[41]:=not RamByte.B7;
  Results[42]:=not InputBit;Results[43]:=not byte(InputBit);Results[44]:=byte(not InputBit);
  Results[45]:=$600D0076;while true do;
end.
'''
    p=WORK/'inputs/NativeBitProbe.mpas';p.parent.mkdir(parents=True,exist_ok=True)
    p.write_bytes(source.replace('\n','\r\n').encode('ascii'));return p


def addresses(compiler,target):
    device,_,_=native.native_config(target)
    text=(compiler/'Defs'/(device+'.mpas')).read_text(encoding='cp1251')
    result={}
    for name in ('GPIOA_IDR','GPIOA_ODR'):
        match=re.search(r'\b'+name+r'\s*:\s*dword;\s*absolute\s*(0x[0-9A-Fa-f]+)',text,re.I)
        assert match,(target.name,name);result[name]=int(match[1],16)
    return result


def observe(out,built,target,compiler,*,fpc=False):
    config=native.machine(target,None if fpc else compiler);regs=addresses(compiler,target)
    cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS);cpu.ctl_set_cpu_model(config['cpuModel'])
    for address,size in config['regions']:cpu.mem_map(address,size)
    for address,size in config['ramRegions']:cpu.mem_write(address,b'\xa5'*size)
    # RM0368 section 2.3.3: explicitly modeled Cortex-M4 bit-band aliases.
    # Unicorn generic memory has no STM32 alias behavior. Never enable on M7.
    if target.cpu=='cortex-m4':
        cpu.mem_map(0x22000000,0x2000000);cpu.mem_map(0x42000000,0x2000000)
    name='ExplicitBitPort' if fpc else 'NativeBitProbe'
    image=(out/(name+'.bin')).read_bytes();cpu.mem_write(config['flashBase'],image)
    cpu.mem_protect(config['flashBase'],len(image)//4096*4096+4096,UC_PROT_READ|UC_PROT_EXEC)
    if fpc:
        symbols={p[2]:int(p[0],16) for line in (out/(name+'.symbols.txt')).read_text().splitlines() if len(p:=line.split())==3}
        def symbol(name):return next(v for k,v in symbols.items() if k.endswith('_$$_'+name.upper()))
    else:
        def symbol(name):return next(r['address'] for r in built['symbols'] if r['name']=='_'+name)
    results=symbol('Results');phase=symbol('Phase')
    sp,reset=struct.unpack('<II',image[:8]);cpu.reg_write(UC_ARM_REG_SP,sp);cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
    state={'phase':0,'inputReads':0,'done':False};trace=[]
    execution={'instructions':0,'minimumSp':sp}
    def code(uc,pc,size,user):
        execution['instructions']+=1;execution['minimumSp']=min(execution['minimumSp'],uc.reg_read(UC_ARM_REG_SP))
    def memory(uc,access,address,size,value,user):
        if access!=UC_MEM_READ and address==phase:state['phase']=value
        bus_address=address;bit=None;mechanism='register'
        if target.cpu=='cortex-m4' and (0x22000000<=address<0x24000000 or 0x42000000<=address<0x44000000):
            assert size==4 and address%4==0,(hex(address),size)
            alias_base=0x22000000 if address<0x40000000 else 0x42000000
            data_base=0x20000000 if address<0x40000000 else 0x40000000
            offset=address-alias_base;byte_address=data_base+(offset>>5);bit=(offset>>2)&7
            address=byte_address&~3;mechanism='bit-band'
            if access==UC_MEM_READ:
                if address==regs['GPIOA_IDR']:
                    word=0x5a5a0000|((state['inputReads']&1)<<1)
                    uc.mem_write(address,struct.pack('<I',word));state['inputReads']+=1
                value=(uc.mem_read(byte_address,1)[0]>>bit)&1
                uc.mem_write(bus_address,struct.pack('<I',value))
            else:
                original=uc.mem_read(byte_address,1)[0]
                uc.mem_write(byte_address,bytes([(original&~(1<<bit))|((value&1)<<bit)]))
            bit+=(byte_address&3)*8
        elif access==UC_MEM_READ and address==regs['GPIOA_IDR']:
            # External pin model changes on every bus read: caching is visible.
            value=0x5a5a0000 | ((state['inputReads']&1)<<1)
            uc.mem_write(address,struct.pack('<I',value));state['inputReads']+=1
        elif access==UC_MEM_READ and address in regs.values():value=int.from_bytes(uc.mem_read(address,size),'little')
        if address in regs.values():
            trace.append({'phase':state['phase'],'access':'read' if access==UC_MEM_READ else 'write',
                          'register':next(k for k,v in regs.items() if v==address),'width':size,'value':value,
                          'address':bus_address,'mechanism':mechanism,'bit':bit,'pc':uc.reg_read(UC_ARM_REG_PC)})
        if access!=UC_MEM_READ and address==results+COUNT*4 and value==MARKER:state['done']=True;uc.emu_stop()
    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory);cpu.hook_add(UC_HOOK_CODE,code)
    cpu.emu_start(reset,0,count=1000000);assert state['done'],state
    execution['observedStackBytes']=sp-execution.pop('minimumSp')
    return {'execution':execution,'values':list(struct.unpack('<'+str(COUNT)+'I',cpu.mem_read(results,COUNT*4))), 'trace':trace,'inputReads':state['inputReads'],'addresses':regs}



def reference(target,regs):
    base=0xa5a50000;payloads=[0,1,2,3,128,255,254,127]
    values=[base|((x&1)<<2) for x in payloads]*2
    values += [base|4,base,base|4,base,0,1,1,1,base,36,165,1,0,9563,0,1,1,0x80000001,1,164,165,164,1,2,1,0,0,255,0]
    trace=[];word=base;reads=0;phase=0
    band=target.cpu=='cortex-m4'
    def event(reg,access,value,bit=None):
        address=regs[reg];mechanism='register'
        if bit is not None and band:address=0x42000000+(address-0x40000000)*32+bit*4;mechanism='bit-band'
        else:bit=None
        trace.append(dict(phase=phase,register=reg,access=access,value=value,width=4,address=address,mechanism=mechanism,bit=bit))
    def set_word(value):
        nonlocal word
        word=value;event('GPIOA_ODR','write',value)
    def read_word():event('GPIOA_ODR','read',word)
    def read_out():
        event('GPIOA_ODR','read',(word>>2)&1 if band else word,2)
        return (word>>2)&1
    def write_out(payload):
        nonlocal word
        if not band:read_word()
        word=(word&~4)|((payload&1)<<2)
        event('GPIOA_ODR','write',payload if band else word,2)
    def read_in():
        nonlocal reads
        bit=reads&1;reads+=1;event('GPIOA_IDR','read',bit if band else 0x5a5a0000|(bit<<1),1)
        return bit
    for i,payload in enumerate(payloads):
        phase=i+1
        for initial in (base,base|4):set_word(initial);write_out(payload);read_word()
    phase=20;set_word(base)
    for payload in (1,0):write_out(payload);read_word()
    for _ in range(2):write_out(read_out()^1);read_word()
    phase=21
    for _ in range(6):read_in()
    phase=22;write_out(read_in());read_word()
    phase=24
    for _ in range(3):read_in()
    return values,trace


def normalize(trace):return [{k:v for k,v in event.items() if k!='pc'} for event in trace]


def explicit_port(source,target,regs,*,narrow_byte_not=True):
    # Exact fixture-specific port, not a production language translator.
    text=source.read_text(encoding='ascii').replace('program NativeBitProbe;','program ExplicitBitPort;')
    text=text.replace('var OutputBit:sbit at GPIOA_ODR.2;InputBit:sbit at GPIOA_IDR.B1;', 'var')
    def bit_read(match):return '('+match[1]+' shr '+str(int(match[2]))+' and 1)'
    ram_pattern=r'(RamByte|RamWord|RamLong)\.(?:B)?(\d+)'
    def assignment(match):
        name,bit,rhs=match[1],int(match[2]),match[3]
        rhs=re.sub(ram_pattern,bit_read,rhs)
        width={'RamByte':8,'RamWord':16,'RamLong':32}[name]
        mask=((1<<width)-1)^(1<<bit)
        return name+':=('+name+' and $'+format(mask,'X')+') or ((('+rhs+') and 1) shl '+str(bit)+');'
    text=re.sub(ram_pattern+r':=([^;]+);',assignment,text)
    text=re.sub(r'not '+ram_pattern,lambda m:'(1 xor '+bit_read(m)+')',text)
    text=re.sub(ram_pattern,bit_read,text)
    text=re.sub(r'Phase:=([^;]+);',r'Write32(dword(@Phase),\1);',text)
    text=text.replace('not InputBit','(ReadInput xor 1)')
    text=text.replace('not OutputBit','(ReadOutput xor 1)')
    text=re.sub(r'OutputBit:=([^;]+);',r'WriteOutput(\1);',text)
    text=re.sub(r'GPIOA_ODR:=([^;]+);',lambda m:'Write32($'+format(regs['GPIOA_ODR'],'X')+','+m[1]+');',text)
    text=text.replace('GPIOA_ODR','Read32($'+format(regs['GPIOA_ODR'],'X')+')').replace('InputBit','ReadInput').replace('OutputBit','ReadOutput')
    if target.cpu=='cortex-m4':
        address=lambda reg,bit:format(0x42000000+(regs[reg]-0x40000000)*32+bit*4,'X')
        helpers='''function ReadInput:dword;begin Result:=Read32($IDR);end;
function ReadOutput:dword;begin Result:=Read32($ODR);end;
procedure WriteOutput(Payload:byte);begin Write32($ODR,Payload);end;
'''.replace('IDR',address('GPIOA_IDR',1)).replace('ODR',address('GPIOA_ODR',2))
    else:
        helpers='''function ReadInput:dword;begin Result:=(Read32($IDR) shr 1) and 1;end;
function ReadOutput:dword;begin Result:=(Read32($ODR) shr 2) and 1;end;
procedure WriteOutput(Payload:byte);var Prior:dword;begin
  Prior:=Read32($ODR);Write32($ODR,(Prior and $FFFFFFFB) or (dword(Payload and 1) shl 2));end;
'''.replace('IDR',format(regs['GPIOA_IDR'],'X')).replace('ODR',format(regs['GPIOA_ODR'],'X'))
    if narrow_byte_not:text=text.replace('not byte(ReadInput)','((not dword(ReadInput)) and 255)')
    text=text.replace('begin\n  SampleIndex:=0;',helpers+'begin\n  SampleIndex:=0;')
    entry=WORK/('ports' if narrow_byte_not else 'byte-not-controls')/target.name/'ExplicitBitPort.mpas';entry.parent.mkdir(parents=True,exist_ok=True)
    entry.write_bytes(text.replace('\n','\r\n').encode('ascii'));return entry


def main():
    source=prepare();native.WORK=WORK/'native'
    try:translate(source.read_text(encoding='ascii'),str(source))
    except CompatibilityError as exc:
        assert exc.code=='MP003' and exc.line==3
        guard={'code':exc.code,'line':exc.line,'automaticSupportEnabled':False}
    else:raise AssertionError('Production sbit guard unexpectedly absent')
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'fpcSha256':native.sizes.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
            'bitBandModelSource':'https://www.st.com/web/en/resource/technical/document/reference_manual/DM00096844.pdf#page=40',
            'scope':'Native and fixture-specific explicit FPC ports; not automatic sbit support. Explicit M4 SRAM/peripheral bit-band alias model. GPIO input alternates per bus read; no peripheral, concurrency or electrical validation. Instructions/stack include startup and observation code; not cycles or board time.',
             'sourceHashes':{p:native.sizes.sha(ROOT/p) for p in ['tests/investigate_bits.py','tests/compare_targets.py',
                'compat/armbuild.py','fpc-arm/board/stm32g030.pp','compat/runtime/MikroTypes.pas','fpc-arm/source/compiler/arm/cgcpu.pas']},
            'inputSha256':native.sizes.sha(source),'productionGuard':guard,'targets':{}}
    try:
        for target in TARGETS.values():
            compiler=native.prepare_native(target);row=report['targets'][target.name]={}
            for name,options in [('default',()),('O5-SSA',('-O11111115','-SSA'))]:
                out,built=native.build_native(compiler,target,source,[],options=options)
                data=observe(out,built,target,compiler)
                expected,trace=reference(target,data['addresses'])
                assert data['values']==expected,(target.name,name,data['values'])
                assert normalize(data['trace'])==trace,(target.name,name,'MMIO trace mismatch')
                assert data['inputReads']==10
                row[name]={'binSha256':built['sha256'],'compilerInputs':built['inputHashes'],'flashBytes':built['flashBinBytes'],
                           'staticRamBytes':built['staticRamBytes'],**data}
                print(target.name,name,str(COUNT)+' values and',len(trace),'MMIO accesses verified',flush=True)
            port=explicit_port(source,target,addresses(compiler,target));row['explicitPort']={'sourceSha256':native.sizes.sha(port)}
            for profile in ('debug','release'):
                out=WORK/'fpc'/target.name/profile;built=apc.build(port,[],out,profile,target=target.name)
                data=observe(out,built,target,compiler,fpc=True)
                assert data['values']==expected,(target.name,profile,data['values'])
                assert normalize(data['trace'])==trace,(target.name,profile,'MMIO trace mismatch',normalize(data['trace']),trace)
                row['explicitPort'][profile]={'binSha256':built['sha256'],'flashBytes':built['flashBytes'],
                    'staticRamBytes':built['staticRamBytes'],**data}
            print(target.name,'explicit ARM port Debug/Release: values and ordered MMIO trace match',flush=True)
            control=explicit_port(source,target,addresses(compiler,target),narrow_byte_not=False)
            widened=0xffffffff if target.cpu=='cortex-m0plus' else 255
            row['byteNotControl']={'sourceSha256':native.sizes.sha(control),'nativeValue':255,'fpcValue':widened,
                'note':'ARMv6-M NOT Byte widening control. Explicit port masks to 8 bits; production adapter unchanged.'}
            different=list(expected);different[43]=widened
            for profile in ('debug','release'):
                out=WORK/'byte-not-control'/target.name/profile;built=apc.build(control,[],out,profile,target=target.name)
                data=observe(out,built,target,compiler,fpc=True)
                assert data['values']==different,(target.name,profile,'NOT Byte control',data['values'])
                assert normalize(data['trace'])==trace
                row['byteNotControl'][profile]={'binSha256':built['sha256'],**data}
            print(target.name,'NOT Byte control checked in Debug/Release',flush=True)

        report['status']='passed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/bit-investigation.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':main()

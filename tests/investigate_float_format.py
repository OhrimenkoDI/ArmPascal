"""Black-box native FloatToStr oracle; IEEE-754 inputs injected as raw bits."""
import json,random,struct
import compare_targets as native
from compat.targets import TARGETS
from emulator_version import engine_info
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS,UC_HOOK_CODE,UC_HOOK_MEM_WRITE,UC_PROT_READ,UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_XPSR,UC_ARM_REG_PC,UC_ARM_REG_R0,UC_ARM_REG_FPSCR

ROOT=native.ROOT;WORK=ROOT/'build/float-format-investigation';MARKER=0x600D0070


def bits(value):return struct.unpack('<I',struct.pack('<f',value))[0]


def inputs():
    values=[0,0x80000000,1,2,0x7fffff,0x800000,0x800001,0x7f7fffff,0xff7fffff]
    for value in [1,-1,1.5,-1.5,0.1,0.01,0.001,0.0001,0.00001,0.000001,0.0000001,
        9.999999,99.99999,999.9999,9999.999,99999.99,999999.9,9999999,99999999,
        123.4567,-123.4567,1.2345678,1.2345674,1.2345675,1.2345676,1e10,1e20,1e30]:
        base=bits(value);values += [base-1,base,base+1]
    for exponent in range(-38,39):values.append(bits(10.0**exponent))
    rng=random.Random(0xF10A7)
    values += [rng.randrange(0x7f800000) for _ in range(256)]
    values += [v|0x80000000 for v in values if not v&0x80000000]
    values += [bits(rng.uniform(-1048576,1048576)) for _ in range(256)]
    for value in [2147483520.0,2147483648.0,-2147483648.0,0.000005,0.999995,0.123455]:
        base=bits(value);values += [base-1,base,base+1]
    return list(dict.fromkeys(values))


def reference_text(raw,nearest):
    value=struct.unpack('<f',struct.pack('<I',raw))[0]
    if not abs(value)<2147483648.0:return None
    magnitude=abs(value);whole=int(magnitude)
    scaled=(magnitude-whole)*100000
    if nearest:scaled=struct.unpack('<f',struct.pack('<f',scaled))[0]
    return ('-' if value<0 else '')+str(whole)+'.'+format(int(scaled),'05d')


def prepare(values,label,wrapped=True):
    source='''program FloatFormatProbe;
const Samples:array[0..LAST]of dword=(VALUES);
var Results:array[0..33]of dword;TextBuffer:string[31];Number:real;
Raw:^dword;I,J:word;
WRAPPER
begin
  Raw:=@Number;I:=0;
  while I<=LAST do begin
    Raw^:=Samples[I];J:=0;while J<32 do begin TextBuffer[J]:=$A5;Inc(J);end;
    CALL
    Results[0]:=I;J:=0;while J<32 do begin Results[J+1]:=TextBuffer[J];Inc(J);end;
    Results[33]:=$600D0070;Inc(I);
  end;
  Results[33]:=$600D0071;while true do;
end.
'''.replace('LAST',str(len(values)-1)).replace('VALUES',','.join('$'+format(v,'08X') for v in values))
    source=source.replace('WRAPPER','procedure FormatOne(Input:real);begin FloatToStr(Input,TextBuffer);end;' if wrapped else '')
    source=source.replace('CALL','FormatOne(Number);' if wrapped else 'FloatToStr(Number,TextBuffer);')
    p=WORK/label/'FloatFormatProbe.mpas';p.parent.mkdir(parents=True,exist_ok=True)
    p.write_bytes(source.replace('\n','\r\n').encode('ascii'));return p


def observe(out,built,target,compiler,values,force_nearest=False):
    config=native.machine(target,compiler);cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(config['cpuModel'])
    for address,size in config['regions']:cpu.mem_map(address,size)
    for address,size in config['ramRegions']:cpu.mem_write(address,b'\xa5'*size)
    image=(out/'FloatFormatProbe.bin').read_bytes();cpu.mem_write(config['flashBase'],image)
    cpu.mem_protect(config['flashBase'],config['regions'][0][1],UC_PROT_READ|UC_PROT_EXEC)
    sp,reset=struct.unpack('<II',image[:8]);cpu.reg_write(UC_ARM_REG_SP,sp);cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
    address=next(s['address'] for s in built['symbols'] if s['name']=='_Results')
    rows=[];state={'instructions':0,'sinceResult':0,'completed':False}
    import re
    listing=(out/'FloatFormatProbe.lst').read_text(encoding='cp1251')
    entry=int(re.search(r'^0x([0-9A-Fa-f]+)',listing.split('_FloatToStr:',1)[1],re.M)[1],16)
    named={s['name']:s['address'] for s in built['symbols']}
    def code(uc,pc,size,user):
        state['instructions']+=1;state['sinceResult']+=1
        if pc==entry:
            fpscr=uc.reg_read(UC_ARM_REG_FPSCR) if target.cpu!='cortex-m0plus' else None
            if 'firstEntry' not in state:
                state['firstEntry']={'r0':hex(uc.reg_read(UC_ARM_REG_R0)),
                    'textBuffer':hex(named['_TextBuffer']),'number':hex(named['_Number']),
                    'fpscr':hex(fpscr) if fpscr is not None else None,
                    'forcedNearest':force_nearest}
            if force_nearest and fpscr is not None:uc.reg_write(UC_ARM_REG_FPSCR,fpscr & ~0x00c00000)
        if state['sinceResult']>250000:state['stopped']='instruction limit for one input';uc.emu_stop()
    def write(uc,access,location,size,value,user):
        if location!=address+33*4:return
        if value==MARKER:
            data=list(struct.unpack('<33I',uc.mem_read(address,33*4)))
            if data[0]!=len(rows):
                state['corruptedInputIndex']=data[0]
                state['numberAndFollowingBytes']=bytes(uc.mem_read(named['_Number'],32)).hex()
                raise AssertionError('Input index changed across FloatToStr: '+str(data[0]))
            raw=bytes(data[1:]);zero=raw.find(b'\0')
            rows.append({'bits':f'{values[data[0]]:08x}','text':raw[:zero].decode('ascii',errors='backslashreplace') if zero>=0 else None,
                'raw':raw.hex(),'nulOffset':zero,'instructionsSincePrevious':state['sinceResult']})
            state['sinceResult']=0
        elif value==MARKER+1:state['completed']=True;uc.emu_stop()
    cpu.hook_add(UC_HOOK_CODE,code);cpu.hook_add(UC_HOOK_MEM_WRITE,write)
    try:cpu.emu_start(reset,0,count=250000*(len(values)+1))
    except Exception as exc:state['stopped']=str(exc)
    if not state['completed']:state['nextInput']=f'{values[len(rows)]:08x}' if len(rows)<len(values) else None
    state['pc']=hex(cpu.reg_read(UC_ARM_REG_PC))
    return {'rows':rows,'execution':state,'binSha256':built['sha256'],'flashBytes':built['flashBinBytes'],
        'staticRamBytes':built['staticRamBytes'],'compilerInputs':built['inputHashes']}


def main():
    regular=inputs();groups={'finite':regular,**{f'special-{v:08x}':[v] for v in [0x7f800000,0xff800000,0x7fc00000,0x7fa00001,0xffc00001]}}
    groups['direct-call-control']=[0]
    groups['nearest-control']=[bits(0.01),bits(0.0001),bits(0.00001)]
    paths={label:prepare(values,label,wrapped=label!='direct-call-control') for label,values in groups.items()}
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),'targets':{},
        'scope':'Native black-box formatting of float32 bit patterns; 250000-instruction per-input guard. Not a hardware timing test.',
        'sourceHashes':{'tests/investigate_float_format.py':native.sizes.sha(ROOT/'tests/investigate_float_format.py')},
        'inputHashes':{label:native.sizes.sha(path) for label,path in paths.items()}}
    try:
        native.WORK=WORK/'native'
        for target in TARGETS.values():
            compiler=native.prepare_native(target);report['targets'][target.name]={}
            for label,values in groups.items():
                native.WORK=WORK/'native'/label
                out,built=native.build_native(compiler,target,paths[label],[])
                row=observe(out,built,target,compiler,values,force_nearest=label=='nearest-control');report['targets'][target.name][label]=row
                print(target.name,label,len(row['rows']),row['execution'],flush=True)
            finite=report['targets'][target.name]['finite']
            print(target.name,'first 12:',[(r['bits'],r['text']) for r in finite['rows'][:12]],flush=True)
        reference=report['targets']['STM32G030F6']
        report['modelChecked']=0
        for target,groups_out in report['targets'].items():
            for label,row in groups_out.items():
                if label!='direct-call-control':
                    assert row['execution']['completed'] and len(row['rows'])==len(groups[label]),(target,label,row['execution'])
                if label in ('finite','nearest-control'):
                    for observation in row['rows']:
                        expected=reference_text(int(observation['bits'],16),target=='STM32G030F6' or label=='nearest-control')
                        if expected is not None:
                            assert observation['text']==expected,(target,label,observation,expected)
                            report['modelChecked']+=1
                if label=='direct-call-control':
                    if target=='STM32G030F6':assert row['execution']['completed']
                    else:
                        assert row['execution']['corruptedInputIndex']==12336,row
                        assert row['execution']['firstEntry']['r0']==row['execution']['firstEntry']['number'],row
                        assert row['execution']['firstEntry']['r0']!=row['execution']['firstEntry']['textBuffer'],row
                if target!='STM32G030F6':
                    assert int(row['execution']['firstEntry']['fpscr'],16)&0x00c00000==0x00c00000
        report['nativeTargetsAgree']=all([(r['bits'],r['raw']) for r in row['finite']['rows']]==[(r['bits'],r['raw']) for r in reference['finite']['rows']] for row in report['targets'].values())
        report['status']='passed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/float-format-investigation.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':main()

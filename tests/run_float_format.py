"""Checked FloatToStr: native oracle strings, intact inputs/tails and checked failures."""
import json,struct
import compare_targets as native
from compat.targets import TARGETS
from compat.frontend import CompatibilityError
from emulator_version import engine_info
from run_strings import execute
from run_record_layout import observe as layout_observe
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS,UC_HOOK_MEM_WRITE,UC_HOOK_CODE,UC_PROT_READ,UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_XPSR
import apc

ROOT=native.ROOT;WORK=ROOT/'build/float-format-tests';MARKER=0x600D0073


def prepare(rows):
    values=[int(row['bits'],16) for row in rows]
    source='''program FloatFormatChecked;
uses FloatFormatHelper;
const Samples:array[0..LAST]of dword=(VALUES);
type TGuard=record Before:dword;Number:real;After:dword;end;
var Results:array[0..101]of dword;Number:real;Guarded:TGuard;
Direct,Forwarded:string[31];OffsetBuffer:array[2..32]of char;
Raw,RecordRaw:^dword;I,J,K:word;
begin
  Raw:=@Number;RecordRaw:=@Guarded.Number;I:=0;
  while I<=LAST do begin
    Raw^:=Samples[I];RecordRaw^:=Samples[I];Guarded.Before:=$A1B2C3D4;Guarded.After:=$11223344;
    Direct:='ZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZ';Forwarded:=Direct;OffsetBuffer:=Direct;
    FloatToStr(Number,Direct);FormatNumber(Number,Forwarded);FloatToStr(Guarded.Number,OffsetBuffer);
    Results[0]:=I;J:=0;while J<32 do begin
      K:=J+2;Results[J+1]:=Direct[J];Results[J+33]:=Forwarded[J];Results[J+65]:=Byte(OffsetBuffer[K]);Inc(J);
    end;
    Results[97]:=Raw^;Results[98]:=RecordRaw^;Results[99]:=Guarded.Before;Results[100]:=Guarded.After;
    Results[101]:=$600D0073;Inc(I);
  end;
  Results[101]:=$600D0074;while true do;
end.
'''.replace('LAST',str(len(values)-1)).replace('VALUES',','.join('$'+format(v,'08X') for v in values))
    helper='unit FloatFormatHelper;procedure FormatNumber(Number:real;var Dest:string);implementation procedure FormatNumber(Number:real;var Dest:string);begin FloatToStr(Number,Dest);end;end.\n'
    paths=[]
    for name,text in [('FloatFormatChecked',source),('FloatFormatHelper',helper)]:
        p=WORK/'inputs'/(name+'.mpas');p.parent.mkdir(parents=True,exist_ok=True)
        p.write_bytes(text.replace('\n','\r\n').encode('ascii'));paths.append(p)
    return paths


def observe(out,target,rows):
    config=native.machine(target);cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(config['cpuModel'])
    for address,size in config['regions']:cpu.mem_map(address,size)
    for address,size in config['ramRegions']:cpu.mem_write(address,b'\xa5'*size)
    image=(out/'FloatFormatChecked.bin').read_bytes();cpu.mem_write(target.flash_base,image)
    cpu.mem_protect(target.flash_base,target.flash_bytes,UC_PROT_READ|UC_PROT_EXEC)
    symbols={p[2]:int(p[0],16) for line in (out/'FloatFormatChecked.symbols.txt').read_text().splitlines() if len(p:=line.split())==3}
    address=next(v for k,v in symbols.items() if k.endswith('_$$_RESULTS'))
    sp,reset=struct.unpack('<II',image[:8]);cpu.reg_write(UC_ARM_REG_SP,sp);cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
    state={'samples':0,'instructions':0,'minimumSp':sp,'completed':False}
    def code(uc,pc,size,user):
        state['instructions']+=1;state['minimumSp']=min(state['minimumSp'],uc.reg_read(UC_ARM_REG_SP))
    def write(uc,access,location,size,value,user):
        if location!=address+101*4:return
        if value==MARKER:
            data=list(struct.unpack('<101I',uc.mem_read(address,404)));index=state['samples'];row=rows[index]
            raw=int(row['bits'],16);text=row['text'].encode('ascii')+b'\0';expected=bytearray(b'Z'*31+b'\0');expected[:len(text)]=text
            want=[index,*expected,*expected,*expected,raw,raw,0xa1b2c3d4,0x11223344]
            assert data==want,(target.name,index,row['bits'],row['text'],[(i,a,b) for i,(a,b) in enumerate(zip(data,want)) if a!=b][:10])
            state['samples']+=1
        elif value==MARKER+1:state['completed']=True;uc.emu_stop()
    cpu.hook_add(UC_HOOK_CODE,code);cpu.hook_add(UC_HOOK_MEM_WRITE,write)
    cpu.emu_start(reset,0,count=20000000)
    assert state['completed'] and state['samples']==len(rows),(target.name,state)
    state['observedStackBytes']=sp-state.pop('minimumSp');state['observations']=len(rows)*101
    return state


def exact_capacity(report):
    source="""program FloatExact;
type TGuard=record Before:dword;Dest:string[7];After:dword;end;
var Results:array[0..10]of dword;Guarded:TGuard;J:word;
begin Guarded.Before:=$11223344;Guarded.After:=$55667788;Guarded.Dest:='ABCDEFG';
FloatToStr(0.0,Guarded.Dest);J:=0;while J<8 do begin Results[J]:=Guarded.Dest[J];Inc(J);end;
Results[8]:=Guarded.Before;Results[9]:=Guarded.After;Results[10]:=$600D0073;while true do;end.
"""
    entry=WORK/'exact/FloatExact.mpas';entry.parent.mkdir(parents=True,exist_ok=True)
    entry.write_bytes(source.replace('\n','\r\n').encode('ascii'))
    report['exactCapacity']={}
    for target in TARGETS.values():
        for profile in ('debug','release'):
            out=WORK/'exact'/target.name/profile;built=apc.build(entry,[],out,profile,target=target.name)
            actual,stats=layout_observe(out,entry.stem,10,MARKER,target)
            assert actual==[*b'0.00000\0',0x11223344,0x55667788],(target.name,profile,actual)
            report['exactCapacity'][target.name+'-'+profile]={'values':actual,'binSha256':built['sha256']}


def negatives(report):
    # G030 execution helper stops at _haltproc; destinations remain unchanged.
    invalid=[0x4f000000,0xcf000000,0x7f7fffff,0x7f800000,0xff800000,0x7fc00000,0x7fa00001]
    for raw in invalid:
        source='''program FloatBadInput;
var Results:array[0..1]of dword;Dest:string[31];Number:real;Raw:^dword;
begin Dest:='ZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZ';Raw:=@Number;Raw^:=BITS;
Results[0]:=123;FloatToStr(Number,Dest);Results[1]:=$600D0073;while true do;end.
'''.replace('BITS','$'+format(raw,'08X'))
        entry=WORK/'negative/FloatBadInput.mpas';entry.parent.mkdir(parents=True,exist_ok=True);entry.write_bytes(source.replace('\n','\r\n').encode('ascii'))
        for profile in ('debug','release'):
            out=WORK/('invalid-'+format(raw,'08x'))/profile;apc.build(entry,[],out,profile,target='STM32G030F6')
            values,cpu,symbols=execute(out,entry.stem,1,MARKER,expect_halt=True)
            address=next(v for k,v in symbols.items() if k.endswith('_$$_DEST'))
            assert values==[123] and bytes(cpu.mem_read(address,32))==b'Z'*31+b'\0'
            report['negative'].append({'bits':hex(raw),'profile':profile,'haltedBeforeAnyStore':True})
    for profile in ('debug','release'):
        entry=WORK/'negative/FloatShort.mpas'
        entry.write_bytes(b'program FloatShort;var Results:array[0..1]of dword;Dest:string[7];procedure Format(var D:string);begin FloatToStr(-1.0,D);end;begin Dest:=\'ABCDEFG\';Results[0]:=123;Format(Dest);Results[1]:=$600D0073;while true do;end.\r\n')
        out=WORK/'short'/profile;apc.build(entry,[],out,profile,target='STM32G030F6')
        values,cpu,symbols=execute(out,entry.stem,1,MARKER,expect_halt=True)
        address=next(v for k,v in symbols.items() if k.endswith('_$$_DEST'))
        assert values==[123] and bytes(cpu.mem_read(address,8))==b'ABCDEFG\0'
        report['negative'].append({'case':'short open string','profile':profile,'haltedBeforeAnyStore':True})
    bad=WORK/'negative/FloatTooShort.mpas';bad.write_bytes(b'program FloatTooShort;var Dest:string[6];\r\nbegin FloatToStr(0.0,Dest);end.\r\n')
    out=WORK/'STM32F401RC/release';assert (out/'build-result.json').exists()
    try:apc.build(bad,[],out,'release',target='STM32F401RC')
    except CompatibilityError as exc:
        assert exc.code=='MP016' and exc.line==2
        assert not (out/'build-result.json').exists()
        report['negative'].append({'case':'short fixed string','code':exc.code,'line':exc.line,'staleMarkerRemoved':True})
    else:raise AssertionError('Too-short fixed destination accepted')


def main():
    oracle_path=ROOT/'reports/float-format-investigation.json';oracle=json.loads(oracle_path.read_text(encoding='utf-8'))
    assert oracle['status']=='passed'
    for p,digest in oracle['sourceHashes'].items():assert native.sizes.sha(ROOT/p)==digest
    rows={name:[r for r in data['finite']['rows'] if int(r['bits'],16)&0x7fffffff<0x4f000000] for name,data in oracle['targets'].items()}
    source,unit=prepare(rows['STM32G030F6'])
    tracked=['tests/run_float_format.py','compat/frontend.py','compat/strings.py','compat/runtime/MikroStrings.pas','tests/run_strings.py','tests/run_record_layout.py']
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),'oracleSha256':native.sizes.sha(oracle_path),'targets':{},'negative':[],
        'sourceHashes':{p:native.sizes.sha(ROOT/p) for p in tracked},'inputHashes':{p.name:native.sizes.sha(p) for p in (source,unit)},
        'scope':'Native logical strings plus NUL; new runtime preserves the tail. Direct global Real, source-unit VAR string, guarded record Real and nonzero Char buffer. Input bits and adjacent guard words checked.'}
    try:
        for target in TARGETS.values():
            report['targets'][target.name]={}
            for profile in ('debug','release'):
                out=WORK/target.name/profile;built=apc.build(source,[unit],out,profile,target=target.name)
                stats=observe(out,target,rows[target.name])
                report['targets'][target.name][profile]={'binSha256':built['sha256'],'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],'execution':stats}
            print(target.name,len(rows[target.name]),'native strings, tails and input guards pass',flush=True)
        exact_capacity(report);negatives(report);report['status']='passed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/float-format-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':main()

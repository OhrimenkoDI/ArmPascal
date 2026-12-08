"""Execute F401 serial bit helpers against an explicit MMIO transaction model.

No programmer access. This validates instructions and register policy, not UART/DMA.
"""
from pathlib import Path
from datetime import datetime,timezone
import json,hashlib,struct
import apc
from compat.targets import TARGETS
from compat.rtl import ensure_compact_rtl
from compat.armbuild import build
from compare_targets import machine
from emulator_version import engine_info
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS,UC_HOOK_MEM_READ,UC_HOOK_MEM_WRITE,UC_MEM_READ,UC_PROT_READ,UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_XPSR

ROOT=Path(__file__).resolve().parents[1];WORK=ROOT/'build/serial-bit-tests'
UNIT=ROOT/'libraries/stm32/ArmSerialBitsF401.pas'
LEGACY=ROOT/'legacy-snapshots/autonomy-20261206/GozStend/uUSART1DMA2p401.mpas'
NAME='SerialBitProbe';MARKER=0x600D0098;SENTINEL=0x13579BDF
CR1,CR2,CR3,SR,HISR,HIFCR=0x4001100C,0x40011010,0x40011014,0x40011000,0x40026404,0x4002640C
CONTROL={(CR1,4),(CR2,11),(CR3,6),(CR3,7)}
FLAG_BITS=(6,10,11,22,26,27)
REGS=(CR1,CR2,CR3,SR,HISR)
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()

def scenarios():
    rows=[]
    def add(op,a,b,v=0,seed=0):rows.append(dict(op=op,address=a,bit=b,value=v,seed=seed))
    for a,b in sorted(CONTROL|{(SR,6)}|{(HISR,b) for b in FLAG_BITS}):
        for seed in (0,0xFFFFFFFF,0xAAAAAAAA,0x55555555):add('read',a,b,seed=seed)
    for a,b in sorted(CONTROL|{(SR,6)}|{(HIFCR,b) for b in FLAG_BITS}):
        for seed in (0,0xFFFFFFFF,0xAAAAAAAA,0x55555555):
            for v in (0,1,2,0xFFFFFFFF):add('write',a,b,v,seed)
    # All unsupported bits of each recognized register and read/write direction.
    for a in (*REGS,HIFCR):
        for b in range(32):
            if (a,b) not in CONTROL|{(SR,6)}|{(HISR,n) for n in FLAG_BITS}:add('read',a,b,seed=0xFFFFFFFF)
            if (a,b) not in CONTROL|{(SR,6)}|{(HIFCR,n) for n in FLAG_BITS}:add('write',a,b,1,0xFFFFFFFF)
    for a in (0,0x20000000,0x40011004,0x40011008,0x40011011,0x40026400,0xFFFFFFFF):
        for op in ('read','write'):add(op,a,6,1,0xFFFFFFFF)
    for a in (*REGS,HIFCR):
        for b in (32,255,0xFFFFFFFF):
            for op in ('read','write'):add(op,a,b,1,0xFFFFFFFF)
    return rows

def oracle(row):
    op,a,b,v,s=(row[k] for k in ('op','address','bit','value','seed'))
    state={reg:s for reg in REGS};trace=[];success=False;output=SENTINEL
    if b<32:
        m=1<<b
        if op=='read' and ((a,b) in CONTROL or (a==SR and b==6) or (a==HISR and b in FLAG_BITS)):
            success=True;output=(s>>b)&1;trace=[['read',a,4,s]]
        if op=='write' and v in (0,1):
            if (a,b) in CONTROL:
                success=True;state[a]=(s&~m)|(v<<b)
                trace=[['write',0x42000000+(a-0x40000000)*32+b*4,4,v]]
            elif a==SR and b==6:
                success=True
                if v==0:state[SR]=s&~m;trace=[['write',SR,4,0x320]]
            elif a==HIFCR and b in FLAG_BITS:
                success=True
                if v==1:state[HISR]=s&~m;trace=[['write',HIFCR,4,m]]
    return [int(success),output],trace,state

def prepare(rows):
    path=WORK/'input'/f'{NAME}.pp';path.parent.mkdir(parents=True,exist_ok=True)
    statements=[]
    for i,r in enumerate(rows):
        call=f"SerialBitRead(A,B,V)" if r['op']=='read' else "SerialBitWrite(A,B,V)"
        statements.append(f"Mark(CurrentCase,{i});A:=${r['address']:X};B:=${r['bit']:X};V:=${(SENTINEL if r['op']=='read' else r['value']):X};"
            f"Results[{i*2}]:=Ord({call});Results[{i*2+1}]:="+('V;' if r['op']=='read' else f'${SENTINEL:X};')+f'Mark(FinishedCase,{i});')
    code=f'''program {NAME};
{{$mode objfpc}}{{$H-}}{{$R-}}{{$Q-}}
uses ArmSerialBitsF401;
var Results:array[0..{len(rows)*2}]of LongWord;
CurrentCase,FinishedCase,Armed,A,B,V:LongWord;
procedure Mark(var Destination:LongWord;Value:LongWord);assembler;nostackframe;
asm
  str r1,[r0]
end;
begin
Mark(Armed,$A14E0001);
{chr(10).join(statements)}
Results[{len(rows)*2}]:=${MARKER:X};while True do;
end.
'''
    path.write_bytes(code.replace('\n','\r\n').encode());return path

def compile_probe(source,target,profile,label='probe',unit_path=None):
    backend=apc.backend();rtl=ensure_compact_rtl(backend,target.arch)
    out=WORK/target.name/label/profile
    cfg={'root':ROOT,'name':NAME,'source':source,'output':out,'compiler':ROOT/'fpc-arm/source/compiler/ppcrossarm.exe',
      'rtl':rtl,'board':ROOT/'fpc-arm/board','unitPaths':[unit_path or UNIT.parent],'target':target.name}
    return out,build(cfg,profile,backend)

def observe(out,target,rows):
    config=machine(target);cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS);cpu.ctl_set_cpu_model(config['cpuModel'])
    for base,size in config['regions']:cpu.mem_map(base,size)
    cpu.mem_map(0x42000000,0x1000000)
    for base,size in config['ramRegions']:cpu.mem_write(base,b'\xa5'*size)
    image=(out/f'{NAME}.bin').read_bytes();cpu.mem_write(target.flash_base,image)
    cpu.mem_protect(target.flash_base,target.flash_bytes,UC_PROT_READ|UC_PROT_EXEC)
    symbols={p[2]:int(p[0],16) for line in (out/f'{NAME}.symbols.txt').read_text().splitlines() if len(p:=line.split())==3}
    def address(name):return next(v for k,v in symbols.items() if k.endswith('_$$_'+name.upper()))
    current,finished,results,armed_address=[address(n) for n in ('CurrentCase','FinishedCase','Results','Armed')]
    sp,reset=struct.unpack('<II',image[:8]);cpu.reg_write(UC_ARM_REG_SP,sp);cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
    index=None;state={};trace=[];completed=[];done=[];alltraces=[];armed=False
    aliases={0x42000000+(a-0x40000000)*32+b*4:(a,b) for a,b in CONTROL}
    def memory(uc,access,addr,size,value,user):
        nonlocal index,state,trace,armed
        read=access==UC_MEM_READ
        if not read and addr==armed_address and size==4 and value==0xA14E0001:
            armed=True
        if not armed:return
        if not read and addr==current:
            assert size==4 and value==len(completed);index=value;trace=[]
            state={reg:rows[index]['seed'] for reg in REGS}
        elif not read and addr==finished:
            assert size==4 and value==index
            expected,wanted,final=oracle(rows[index]);actual=list(struct.unpack('<2I',uc.mem_read(results+index*8,8)))
            assert actual==expected and trace==wanted and state==final,(index,rows[index],actual,expected,trace,wanted,state,final)
            completed.append(index);alltraces.append(trace.copy());index=None
        elif not read and addr==results+len(rows)*8 and value==MARKER:
            assert len(completed)==len(rows);done.append(True);uc.emu_stop()
        elif 0x40000000<=addr<0x60000000:
            assert index is not None and size==4,('unexpected MMIO',addr,size,index)
            if read:
                assert addr in REGS,('illegal MMIO read',addr,index)
                value=state[addr];uc.mem_write(addr,struct.pack('<I',value))
            else:
                if addr in aliases:
                    a,b=aliases[addr];assert value in (0,1);state[a]=(state[a]&~(1<<b))|(value<<b)
                elif addr==HIFCR:state[HISR]&=~value
                elif addr==SR:state[SR]&=(~0x360|value)&0xFFFFFFFF
                else:raise AssertionError(('illegal MMIO write',addr,value,index))
            trace.append(['read' if read else 'write',addr,size,value])
    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory)
    cpu.emu_start(reset,0,count=4000000);assert done,('completion missing',index,len(completed))
    return {'scenariosExecuted':len(completed),'mmioTransactions':sum(map(len,alltraces)),
      'transactionTraces':alltraces,'checkedValues':len(rows)*2,'outputsSha256':hashlib.sha256(cpu.mem_read(results,len(rows)*8)).hexdigest()}

def main():
    rows=scenarios();source=prepare(rows)
    tracked=['tests/run_serial_bits.py','libraries/stm32/ArmSerialBitsF401.pas','compat/armbuild.py','compat/rtl.py','compat/targets.py','tests/compare_targets.py','tests/emulator_version.py']
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareTested':False,
      'scope':'Actual ARM instructions in an explicit MMIO model. No peripheral, DMA, GPIO, USB or ST-Link execution. Not integrated into the legacy translator.',
      'fpcSha256':sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),'emulator':engine_info(),
      'sourceHashes':{p:sha(ROOT/p) for p in tracked},'legacyHashes':{LEGACY.relative_to(ROOT).as_posix():sha(LEGACY)},
      'sourceSha256':sha(source),'scenarios':rows,'images':[],'rejectedTargets':[],'detectedMutations':[]}
    try:
        for target in TARGETS.values():
            for profile in ('debug','release'):
                if target.name not in ('STM32F401CC','STM32F401RC','STM32F401RE'):
                    try:compile_probe(source,target,profile,'wrong-target')
                    except RuntimeError as exc:
                        assert 'ArmSerialBitsF401 requires STM32F401CC/RC/RE' in str(exc),str(exc)
                        report['rejectedTargets'].append({'target':target.name,'profile':profile,'beforeExecution':True})
                    else:raise AssertionError('unsupported CPU accepted')
                    continue
                out,built=compile_probe(source,target,profile)
                execution=observe(out,target,rows)
                report['images'].append({'target':target.name,'profile':profile,'imageSha256':built['sha256'],
                  'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],**execution})
                print(target.name,profile,len(rows),'serial register scenarios passed',flush=True)
        # Deliberately broken copies show that the observer detects the two
        # dangerous register-policy substitutions. Never modify production unit.
        mutations=[('w1c-read-modify-write','StoreRegister(Address, Mask);','StoreRegister(Address, LoadRegister(Address) or Mask);'),
          ('w0c-clear-neighbor-flags','StoreRegister(Address, $320);','StoreRegister(Address, 0);')]
        for label,before,after in mutations:
            unitdir=WORK/'mutations'/label;unitdir.mkdir(parents=True,exist_ok=True)
            text=UNIT.read_text();assert text.count(before)==1
            altered=unitdir/UNIT.name;altered.write_bytes(text.replace(before,after).replace('\n','\r\n').encode('ascii'))
            target=TARGETS['STM32F401CC'];out,built=compile_probe(source,target,'release',label,unitdir)
            try:observe(out,target,rows)
            except AssertionError as exc:
                if label=='w1c-read-modify-write':assert exc.args[0][0]=='illegal MMIO read'
                else:
                    expected=next(i for i,r in enumerate(rows) if r['op']=='write' and r['address']==SR and r['value']==0)
                    assert exc.args[0][0]==expected
                report['detectedMutations'].append({'mutation':label,'imageSha256':built['sha256'],'mutatedUnitSha256':sha(altered),'detected':True,'reason':str(exc)})
            else:raise AssertionError(('model missed a register-policy mutation',label))
        report['status']='passed';report['summary']={'scenarios':len(rows),'images':len(report['images']),
          'checkedValues':sum(r['checkedValues'] for r in report['images']),'rejectedBuilds':len(report['rejectedTargets'])}
    except Exception as exc:report.update(status='failed',error=str(exc));raise
    finally:(ROOT/'reports/serial-bit-tests.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())
if __name__=='__main__':main()

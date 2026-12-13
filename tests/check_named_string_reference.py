"""SD40. Inspect named strings and direct literals passed by reference on a model."""
from pathlib import Path
import tempfile,sys,json,struct
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests'),str(ROOT/'tmp/testdeps')]
import compare_targets as native
from compat.targets import get_target
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP, UC_ARM_REG_XPSR
if __name__ != '__main__':
    raise RuntimeError('Run as a standalone probe')
if not __debug__:
    raise RuntimeError('Assertions required')
target=get_target('STM32H743VI')
name='ConstCase'
marker=0x600DC154
base=ROOT/'build/const-1541'
base.mkdir(parents=True,exist_ok=True)
job=Path(tempfile.mkdtemp(prefix='case-',dir=base))
print(job,flush=True)
signature='function Observe(var InputText, VersionText: string[80]): Boolean;'
source=f"""program ConstCase;
const VERSION = 'Rel-001';
var Results: array[0..17] of DWord;
    Buf: string[80];
    I, Calls, Successes: Word;
{signature}
var N,Slot: Word;
begin
  Slot:=Calls*7;
  Inc(Calls);
  Results[Slot]:=Byte(InputText[0]);
  Results[Slot+1]:=Byte(VersionText[0]);
  N:=Length(VersionText);
  Results[Slot+2]:=N;
  VersionText[0]:='Y';
  Results[Slot+3]:=Byte(VersionText[0]);
  Results[Slot+4]:=Byte(InputText[0]);
  InputText[0]:='X';
  Results[Slot+5]:=Byte(InputText[0]);
  Results[Slot+6]:=Byte(VersionText[0]);
  Result:=True;
end;
begin
  Calls:=0;
  Successes:=0;
  Buf:='ABC';
  for I:=0 to 1 do
    if Observe(Buf, VERSION) then Inc(Successes);
  Results[14]:=Calls;
  Results[15]:=Successes;
  Results[16]:=Byte(Buf[0]);
  Results[17]:=$600DC154;
  while true do;
end.
"""
from unicorn import UC_PROT_READ,UC_PROT_EXEC,UC_HOOK_MEM_WRITE_PROT,UcError,UC_ERR_WRITE_PROT
from unicorn.arm_const import UC_ARM_REG_PC
native.WORK=job/'native'
compiler=native.prepare_native(target)
records=[]
for case in ('constant_write','constant_read','literal_write','split_write','unit_write'):
 casepath=job/case
 casepath.mkdir()
 body=source
 units=[]
 if case=='constant_read':body=body.replace("  VersionText[0]:='Y';","")
 if case=='literal_write':body=body.replace('Observe(Buf, VERSION)',"Observe(Buf, 'Rel-001')")
 if case in ('split_write','unit_write'):
  body=body.replace('var InputText, VersionText:','var InputText:string[80]; var VersionText:')
 if case=='unit_write':
  unit=casepath/'Values.mpas'
  unit.write_bytes(b"unit Values;\r\nconst VERSION = 'Rel-001';\r\nimplementation\r\nend.\r\n")
  units.append(unit)
  body=body.replace("const VERSION = 'Rel-001';","uses Values;")
 path=casepath/(name+'.mpas')
 path.write_bytes(body.replace('\n','\r\n').encode('ascii'))
 native.WORK=casepath/'native'
 try:
  out,image=native.build_native(compiler,target,path,units,options=('-SSA','-O11111114'),libraries=('__Lib_String.emcl',))
 except RuntimeError as err:
  print(str(err)[-740:])
  raise SystemExit(2)
 symbols={s['name']:s['address'] for s in image['symbols']}
 config=native.machine(target,compiler)
 cpu=Uc(UC_ARCH_ARM, UC_MODE_THUMB|UC_MODE_MCLASS)
 cpu.ctl_set_cpu_model(config['cpuModel'])
 for addr,size in config['regions']:cpu.mem_map(addr,size)
 for addr,size in config['ramRegions']:cpu.mem_write(addr,b'\xa5'*size)
 data=(out/(name+'.bin')).read_bytes()
 cpu.mem_write(config['flashBase'],data)
 cpu.mem_protect(config['flashBase'],config['regions'][0][1],UC_PROT_READ|UC_PROT_EXEC)
 sp,reset=struct.unpack_from('<II',data)
 cpu.reg_write(UC_ARM_REG_SP,sp)
 cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
 trace=[]
 def enter(uc,pc,width,user):
  addresses=[uc.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1)]
  values=[bytes(uc.mem_read(p,8)).hex() for p in addresses]
  trace.append({'pointers':[hex(p) for p in addresses],'values':values})
 def stop(uc,op,addr,size,value,user):
  if addr==symbols['_Results']+17*4 and value==marker:uc.emu_stop()
 entry=symbols['_Observe']
 cpu.hook_add(UC_HOOK_CODE,enter,begin=entry,end=entry)
 cpu.hook_add(UC_HOOK_MEM_WRITE,stop)
 fault=[]
 def denied(uc,op,addr,size,value,user):
  fault.append([hex(uc.reg_read(UC_ARM_REG_PC)),hex(addr),size,value])
  return False
 cpu.hook_add(UC_HOOK_MEM_WRITE_PROT,denied)
 try:
  cpu.emu_start(reset,0,count=2000000)
 except UcError as error:
  if error.errno!=UC_ERR_WRITE_PROT:raise
 observed=list(struct.unpack('<18I',cpu.mem_read(symbols['_Results'],72)))
 print(case,trace,fault,observed,flush=True)
 if case in ('constant_write','split_write','unit_write'):
  assert len(trace)==1 and len(fault)==1 and observed[:3]==[65,82,7]
  assert trace[0]['pointers'][1]==fault[0][1] and fault[0][2:]==[1,89]
 else:
  assert len(trace)==2 and not fault and observed[-1]==marker
  second=82 if case=='constant_read' else 89
  assert observed[:17]==[65,82,7,second,65,88,second,88,82,7,second,88,88,second,2,2,88]
 for frame in trace:
  first,second_address=(int(address,16) for address in frame['pointers'])
  assert any(addr<=first<addr+size for addr,size in config['ramRegions'])
  if case=='literal_write':
   assert any(addr<=second_address<addr+size for addr,size in config['ramRegions'])
  else:
   assert config['flashBase']<=second_address<config['flashBase']+len(data)
  assert frame['values'][1]=='52656c2d30303100'
 report={'case':case,'fault':fault,'hardwareTested':False,'target':target.name,'sha256':image['sha256'],'observed':observed,'trace':trace}
 (casepath/'observation.json').write_text(json.dumps(report,indent=2)+'\n')
 records.append(report)
(job/'verified.json').write_text(json.dumps(records,indent=2)+'\n')

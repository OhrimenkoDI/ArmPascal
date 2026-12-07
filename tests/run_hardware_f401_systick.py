"""Opt-in real F401 core SysTick test through production frontend/runtime/startup."""
import argparse,json
from datetime import datetime,timezone
import apc
import f401_flash_runner as flash
from run_nvic import write

ROOT=apc.ROOT;WORK=ROOT/'build/hardware-f401-systick';MARKER=0x600D0088

def prepare():
    source='''program HardwareSysTickProbe;
var Results:array[0..52]of dword;
  ResultIndex,Mode,Count,ISRFlag,ActiveVector,Timeout:dword;
procedure TickHandler;iv IVT_INT_SysTick;ics ICS_AUTO;
begin
  if Mode=2 then ENABLE_bit:=0 else STK_CTRL:=0;
  if Mode=1 then ISRFlag:=STK_CTRL.COUNTFLAG;
  if Mode=3 then STK_VAL:=$FFFFFF;
  ActiveVector:=Read32($E000ED04) and $1FF;
  Inc(Count);
end;
procedure Save(Value:dword);
begin Results[ResultIndex]:=Value;Inc(ResultIndex);end;
procedure Scenario;
var A,B:dword;
begin
  STK_CTRL:=0;Write32($E000ED04,$02000000);
  Count:=0;ISRFlag:=0;ActiveVector:=0;
  STK_LOAD:=10000;STK_VAL:=0;STK_CTRL:=7;
  for Timeout:=0 to 100000 do if Read32(dword(@Count))=1 then break;
  if Read32(dword(@Count))<>1 then STK_CTRL:=0;
  A:=STK_CTRL;B:=STK_CTRL;
  Save(Read32(dword(@Count)));Save(ISRFlag);Save(ActiveVector);Save(A);Save(B);
  A:=STK_LOAD;Save(A);
  STK_VAL:=$FFFFFF;A:=STK_VAL;Save(A);A:=STK_CTRL;Save(A);
  A:=ENABLE_bit;Save(A);A:=TICKINT_bit;Save(A);A:=CLKSOURCE_bit;Save(A);
  STK_LOAD:=$FFFFFF;A:=STK_LOAD;Save(A);STK_LOAD:=0;A:=STK_LOAD;Save(A);
end;
begin
  ResultIndex:=0;
  for Mode:=0 to 3 do Scenario;
  STK_CTRL:=0;STK_VAL:=0;Write32($E000ED04,$02000000);
  Results[52]:=$600D0088;
  while true do;
end.
'''
    expected=[]
    for mode in range(4):
        control=6 if mode==2 else 0
        expected += [1,1 if mode==1 else 0,15,0x10000 if mode==0 else control,control,10000,0,control,0,1 if mode==2 else 0,1 if mode==2 else 0,0xffffff,0]
    assert len(expected)==52
    return write(WORK/'input/HardwareSysTickProbe.mpas',source),expected

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--execute',action='store_true');args=parser.parse_args()
    tracked=['tests/run_hardware_f401_systick.py','tests/run_nvic.py','tests/f401_flash_runner.py','tests/f401_ram_runner.py','libraries/stm32/MikroSysTickF401.pas','compat/systick.py','compat/libraries.py','compat/frontend.py','compat/interrupts.py','compat/data/f401-vectors.json','compat/armbuild.py','apc.py']
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareTested':False,
        'scope':'Physical SysTick expiry and production IV/ICS handler; CTRL/COUNTFLAG read, CTRL field RMW, VAL clearing and 24-bit LOAD boundaries. Core only; no GPIO/peripheral timer/FPU or measured-speed claim.',
        'sourceHashes':{p:flash.sha(ROOT/p) for p in tracked},'fpcSha256':flash.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),'cases':[]}
    output=ROOT/'reports'/('hardware-f401-systick-tests.json' if args.execute else 'hardware-f401-systick-builds.json')
    try:
        source,expected=prepare()
        for profile in ('debug','release'):
            out=WORK/profile;built=apc.build(source,[],out,profile,target='STM32F401CC',libraries=['systick-f401'])
            image=out/(source.stem+'.bin')
            symbols={p[2]:int(p[0],16) for line in (out/(source.stem+'.symbols.txt')).read_text().splitlines() if len(p:=line.split())==3}
            assert [b['vectorIndex'] for b in built['interruptBindings']]==[15]
            address=next(v for k,v in symbols.items() if k.endswith('_$$_RESULTS'))
            row={'profile':profile,'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],'sourceSha256':flash.sha(source),'imageSha256':flash.sha(image),'bindings':built['interruptBindings'],'runtimeLibraries':built['runtimeLibraries'],'expected':expected,'hardwareTested':False}
            if args.execute:
                report['hardwareAttempted']=True
                actual,metadata=flash.run(image,symbols,address,len(expected)+1,out/'hardware')
                assert actual[-1]==MARKER,('Missing completion',hex(actual[-1]))
                assert actual[:-1]==expected,[(i,a,b) for i,(a,b) in enumerate(zip(actual,expected)) if a!=b]
                row.update(hardwareTested=True,hardware=metadata,actual=actual[:-1],completionMarker=actual[-1]);report['hardwareTested']=True
            report['cases'].append(row)
            print(profile,'4 real SysTick scenarios, 52 values '+('passed on physical F401' if args.execute else 'built only'),flush=True)
        report['summary']={'images':2,'plannedScenarios':8,'plannedValues':104,'scenarios':8 if args.execute else 0,'exceptionDeliveries':8 if args.execute else 0,'checkedValues':104 if args.execute else 0}
        report['status']='passed on physical F401' if args.execute else 'built; hardware not accessed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:output.write_bytes((json.dumps(report,indent=2)+'\n').encode())

if __name__=='__main__':main()

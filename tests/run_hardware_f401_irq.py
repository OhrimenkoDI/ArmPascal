"""Physical F401 NVIC/exception test; explicit research startup, not iv/ics support."""
import argparse,json,struct
from datetime import datetime,timezone
from unittest.mock import patch
import apc
from compat import armbuild
from compat.rtl import ensure_compact_rtl
from compat.targets import get_target
import investigate_f401_isr as research
import f401_flash_runner as flash

ROOT=apc.ROOT;WORK=ROOT/'build/hardware-f401-irq';MARKER=0x600D0085


def prepare():
    expected=[]
    for stack in (0,1):
        for nested in (0,1):
            for seed in (0,1,7,65535):
                values=[0xabc000+v if seed==0 else research.oracle(seed+v)+v for v in (44,45,15)]
                active=0x30000000 if nested else 0x20000000
                expected += [1,1,1,*values,44,45,15,active,active,nested,0,stack*2,0,
                             seed+100,seed+107,seed+115,512,0]
    source=r'''program HardwareIRQProbe;
{$mode objfpc}{$H-}
var Results:array[0..320]of longword;ResultIndex:longword;
  Seed,NestedMode,StackMode:longword;
  CountA,CountB,CountT,ValueA,ValueB,ValueT:longword;
  IPSRA,IPSRB,IPSRT,ActiveB,ActiveT,OuterSawInner:longword;
function ReadIPSR:longword;assembler;nostackframe;
asm mrs r0,ipsr end;
function ReadCONTROL:longword;assembler;nostackframe;
asm mrs r0,control end;
function ReadSP:longword;assembler;nostackframe;
asm mov r0,sp end;
procedure Barrier;assembler;nostackframe;
asm dsb;isb end;
procedure MaskIRQ;assembler;nostackframe;
asm cpsid i end;
procedure UnmaskIRQ;assembler;nostackframe;
asm cpsie i;dsb;isb end;
procedure RunOnPSP;external name 'APC_RunOnPSP';
procedure WaitFor(Address:ptruint);
var Timeout:longword;
begin
  for Timeout:=0 to 100000 do if Read32(Address)=1 then exit;
end;
procedure Touch(var Value:longword);
begin Value:=Value xor $55AA;end;
function Compute(NumberValue:longword):longword;
var Pad:array[0..15]of longword;I:word;Total:longword;
begin
  for I:=0 to 15 do Pad[I]:=NumberValue+I*3;
  Touch(Pad[7]);Total:=0;
  for I:=0 to 15 do Total:=Total+Pad[I]*(I+1);
  result:=Total;
end;
procedure TickHandler;public name 'APC_ISR_15';
begin
  IPSRT:=ReadIPSR;ActiveT:=Read32($E000E300);Inc(CountT);
  if Seed=0 then begin ValueT:=$ABC00F;exit;end;
  ValueT:=Compute(Seed+15)+15;
end;
procedure InnerHandler;public name 'APC_ISR_45';
begin
  IPSRB:=ReadIPSR;ActiveB:=Read32($E000E300);Inc(CountB);
  Write32($E000ED04,$04000000);Barrier;WaitFor(ptruint(@CountT));
  if Seed=0 then begin ValueB:=$ABC02D;exit;end;
  ValueB:=Compute(Seed+45)+45;
end;
procedure OuterHandler;public name 'APC_ISR_44';
var Pad:array[0..15]of longword;I:word;Total:longword;
begin
  IPSRA:=ReadIPSR;Inc(CountA);
  for I:=0 to 15 do Pad[I]:=Seed+44+I*3;
  Write32($E000E200,$20000000);Barrier;
  if NestedMode=1 then WaitFor(ptruint(@CountB));
  OuterSawInner:=Read32(ptruint(@CountB));
  if Seed=0 then begin ValueA:=$ABC02C;exit;end;
  Touch(Pad[7]);Total:=0;
  for I:=0 to 15 do Total:=Total+Pad[I]*(I+1);
  ValueA:=Total+44;
end;
procedure Save(Value:longword);
begin Results[ResultIndex]:=Value;Inc(ResultIndex);end;
procedure Scenario;public name 'APC_SCENARIO';
var Guard:array[0..15]of longword;I:word;BeforeSP,AfterSP:longword;
begin
  for I:=0 to 15 do Guard[I]:=Seed+100+I;
  CountA:=0;CountB:=0;CountT:=0;ValueA:=0;ValueB:=0;ValueT:=0;
  IPSRA:=0;IPSRB:=0;IPSRT:=0;ActiveB:=0;ActiveT:=0;OuterSawInner:=0;
  MaskIRQ;
  Write32($E000E180,$30000000);Write32($E000E280,$30000000);
  Write32($E000ED04,$02000000);
  Write32($E000ED0C,$05FA0000);
  Write32($E000ED14,Read32($E000ED14) or $200);
  Write32($E000E41C,$0000C080);
  if NestedMode=1 then Write32($E000E41C,$00004080);
  Write32($E000ED20,$20000000);
  Write32($E000E100,$30000000);
  BeforeSP:=ReadSP;UnmaskIRQ;
  Write32($E000E200,$10000000);Barrier;
  WaitFor(ptruint(@CountA));WaitFor(ptruint(@CountB));WaitFor(ptruint(@CountT));
  Barrier;AfterSP:=ReadSP;
  Save(CountA);Save(CountB);Save(CountT);Save(ValueA);Save(ValueB);Save(ValueT);
  Save(IPSRA);Save(IPSRB);Save(IPSRT);Save(ActiveB);Save(ActiveT);Save(OuterSawInner);
  Save(ReadIPSR);Save(ReadCONTROL and 2);Save(AfterSP-BeforeSP);
  Save(Guard[0]);Save(Guard[7]);Save(Guard[15]);
  Save(Read32($E000ED14) and $200);Save(Read32($E000ED04) and $1FF);
end;
var S,N,K:longword;
const Seeds:array[0..3]of longword=(0,1,7,65535);
begin
  ResultIndex:=0;
  for S:=0 to 1 do for N:=0 to 1 do for K:=0 to 3 do begin
    StackMode:=S;NestedMode:=N;Seed:=Seeds[K];
    if S=0 then Scenario else RunOnPSP;
  end;
  Write32($E000E180,$30000000);Write32($E000E280,$30000000);
  Results[320]:=$600D0085;
  while true do;
end.
'''
    WORK.mkdir(parents=True,exist_ok=True)
    p=WORK/'HardwareIRQProbe.pas';p.write_bytes(source.replace('\n','\r\n').encode('ascii'))
    assert len(expected)==320
    return p,expected


def board(target,original):
    startup,unit=research.research_board(target,original)
    startup+='''
.section .text.apc_psp,"ax",%progbits
.global APC_RunOnPSP
.type APC_RunOnPSP,%function
.thumb_func
APC_RunOnPSP:
  push {r4,lr}
  mrs r4,control
  ldr r0,=0x2000e000
  msr psp,r0
  movs r0,#2
  msr control,r0
  isb
  bl APC_SCENARIO
  msr control,r4
  isb
  pop {r4,pc}
.size APC_RunOnPSP,.-APC_RunOnPSP
.ltorg
'''
    return startup,unit


def build(source,profile):
    target=get_target('STM32F401CC');backend=apc.backend()
    rtl=ensure_compact_rtl(backend,target.arch);out=WORK/profile
    cfg={'root':ROOT,'name':source.stem,'source':source,'output':out,
         'compiler':ROOT/'fpc-arm/source/compiler/ppcrossarm.exe','rtl':rtl,
         'board':ROOT/'fpc-arm/board','unitPaths':[source.parent],'target':target.name}
    original=armbuild.board_sources
    with backend.project_lock(out),patch.object(armbuild,'board_sources',lambda t:board(t,original)):
        built=armbuild.build(cfg,profile,backend)
    symbols={p[2]:int(p[0],16) for line in (out/(source.stem+'.symbols.txt')).read_text().splitlines() if len(p:=line.split())==3}
    assert symbols['_bss_end']<0x2000d000,'Reserved PSP stack overlaps static data'
    image=out/(source.stem+'.bin');data=image.read_bytes()
    for v in (15,44,45):
        vector=struct.unpack_from('<I',data,v*4)[0]
        assert vector==symbols[f'APC_ENTRY_{v}']|1
        start=(vector&~1)-0x08000000
        assert data[start:start+10]==bytes.fromhex('10b56c4624f007008546')
        assert data[start+14:start+18]==bytes.fromhex('a54610bd')
    return image,symbols,built


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--execute',action='store_true');args=parser.parse_args()
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareTested':False,
        'productionIvIcsSupported':False,'scope':'Software-pended TIM2/TIM3 IRQ slots and SysTick exception; real NVIC priorities, nested/queued delivery, early exit, MSP/PSP, local canaries and return to thread. No timer peripheral, GPIO, FPU or timing claim.',
        'sourceHashes':{p:flash.sha(ROOT/p) for p in ['tests/run_hardware_f401_irq.py','tests/investigate_f401_isr.py','tests/f401_flash_runner.py','compat/armbuild.py']},
        'reference':'https://www.st.com/resource/en/programming_manual/DM00046982-.pdf',
        'stStartup':research.source_slots(get_target('STM32F401CC'))[1],'cases':[]}
    output=ROOT/'reports/hardware-f401-irq-tests.json'
    try:
        source,expected=prepare()
        for profile in ('debug','release'):
            image,symbols,built=build(source,profile)
            address=next(v for k,v in symbols.items() if k.endswith('_$$_RESULTS'))
            row={'profile':profile,'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],
                 'sourceSha256':flash.sha(source),'startupSha256':flash.sha(image.parent/'core-board/startup.s'),
                 'imageSha256':flash.sha(image),'expected':expected,'hardwareTested':False}
            if args.execute:
                report['hardwareAttempted']=True
                actual,metadata=flash.run(image,symbols,address,len(expected)+1,image.parent/'hardware')
                assert actual[-1]==MARKER,('Missing completion',hex(actual[-1]))
                assert actual[:-1]==expected,[(i,a,b) for i,(a,b) in enumerate(zip(actual,expected)) if a!=b][:15]
                row.update(hardwareTested=True,hardware=metadata,actual=actual[:-1],completionMarker=actual[-1])
                report['hardwareTested']=True
            report['cases'].append(row)
            print(profile,'16 NVIC scenarios, 320 values '+('passed on physical F401' if args.execute else 'built only'),flush=True)
        report['summary']={'images':2,'scenarios':32,'exceptionDeliveries':96,'checkedValues':640}
        report['status']='passed on physical F401' if args.execute else 'built; hardware not accessed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:output.write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()

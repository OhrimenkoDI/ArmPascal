"""Legacy local serial sbit syntax through the production adapter and ARM code."""
import json
from datetime import datetime,timezone
import apc
import run_serial_bits as model
from compat.targets import TARGETS
from compat.frontend import CompatibilityError
ROOT=model.ROOT;WORK=ROOT/'build/serial-sbit-tests';NAME=model.NAME

def scenarios():
    rows=[]
    for r in model.scenarios():
        adjusted={**r,'value':r['value']&1}
        if model.oracle(adjusted)[0][0]:rows.append({**r,'form':'plain'})
    for r in rows.copy():
        if r['op']=='read':
            rows.extend([{**r,'form':'if'},{**r,'form':'not-if'},{**r,'form':'while'}])
            if (r['seed']>>r['bit'])&1:rows.append({**r,'form':'until'})
    for address,bit in ((model.CR2,11),(model.SR,6),(model.HIFCR,10)):
        for value in range(256):rows.append(dict(op='write',address=address,bit=bit,value=value,seed=0xFFFFFFFF,form='plain'))
    return rows

def prepare(rows):
    names={model.CR1:'USART1_CR1',model.CR2:'USART1_CR2',model.CR3:'USART1_CR3',model.SR:'USART1_SR',model.HISR:'DMA2_HISR',model.HIFCR:'DMA2_HIFCR'}
    aliases={(r['address'],r['bit']):f"Bit_{r['address']:X}_{r['bit']}" for r in rows}
    declarations='\n'.join(f'{alias}:sbit at {names[a]}.B{b};' for (a,b),alias in sorted(aliases.items()))
    statements=[]
    for i,r in enumerate(rows):
        alias=aliases[r['address'],r['bit']]
        if r['op']=='write':operation=f"V:=${r['value']:X};{alias}:=V;Results[{2*i+1}]:=${model.SENTINEL:X};"
        elif r['form']=='plain':operation=f'Results[{2*i+1}]:={alias};'
        elif r['form']=='while':operation=f'Results[{2*i+1}]:=0;while {alias} do begin Results[{2*i+1}]:=1;break;end;'
        elif r['form']=='until':operation=f'repeat Results[{2*i+1}]:=1;until {alias};'
        else:
            condition=alias if r['form']=='if' else f'not ({alias})'
            operation=f'if {condition} then Results[{2*i+1}]:=1 else Results[{2*i+1}]:=0;'
        statements.append(f'Mark(CurrentCase,{i});Results[{2*i}]:=1;'+operation+f'Mark(FinishedCase,{i});')
    text=f'''program {NAME};
var
{declarations}
Results:array[0..{len(rows)*2}]of dword;
CurrentCase,FinishedCase,Armed,V:dword;
procedure Mark(var Destination:dword;Value:dword);
begin Destination:=Value;end;
begin
Mark(Armed,$A14E0001);
{chr(10).join(statements)}
Results[{len(rows)*2}]:=${model.MARKER:X};while true do;
end.
'''
    source=WORK/'input'/f'{NAME}.mpas';source.parent.mkdir(parents=True,exist_ok=True)
    source.write_bytes(text.replace('\n','\r\n').encode());return source

def main():
    rows=scenarios();source=prepare(rows)
    tracked=['tests/run_serial_sbits.py','tests/run_serial_bits.py','libraries/stm32/ArmSerialBitsF401.pas','apc.py']
    tracked+=sorted(p.relative_to(ROOT).as_posix() for p in (ROOT/'compat').glob('*.py'))
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareTested':False,
      'fpcSha256':model.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),'emulator':model.engine_info(),
      'sourceHashes':{p:model.sha(ROOT/p) for p in tracked},'sourceSha256':model.sha(source),'scenarios':rows,'images':[],'rejectedTargets':[],
      'scope':'Production legacy translation, actual ARM instructions and explicit MMIO model. No peripheral hardware execution.'}
    original=model.oracle
    def oracle(row):
        # Preserve the independent register oracle; only source-level low-bit
        # assignment and NOT condition change the expected input/output values.
        values,trace,state=original({**row,'value':row['value']&1})
        if row['form']=='not-if':values[1]^=1
        return values,trace,state
    try:
        model.oracle=oracle
        for target in TARGETS.values():
            for profile in ('debug','release'):
                out=WORK/target.name/profile
                if target.name not in ('STM32F401CC','STM32F401RC','STM32F401RE'):
                    try:apc.build(source,[],out,profile,target=target.name)
                    except CompatibilityError as exc:
                        assert exc.code=='MP022';report['rejectedTargets'].append({'target':target.name,'profile':profile,'code':exc.code,'beforeExecution':True})
                    else:raise AssertionError('unsupported CPU accepted serial bindings')
                    continue
                built=apc.build(source,[],out,profile,target=target.name)
                execution=model.observe(out,target,rows)
                report['images'].append({'target':target.name,'profile':profile,'imageSha256':built['sha256'],
                  'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],**execution})
                print(target.name,profile,len(rows),'legacy serial sbit scenarios passed',flush=True)
        report['status']='passed';report['summary']={'scenarios':len(rows),'images':len(report['images']),
          'checkedValues':sum(r['checkedValues'] for r in report['images']),'rejectedBuilds':len(report['rejectedTargets'])}
    except Exception as exc:report.update(status='failed',error=str(exc));raise
    finally:
        model.oracle=original
        (ROOT/'reports/serial-sbit-tests.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())
if __name__=='__main__':main()

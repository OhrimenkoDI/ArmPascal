"""One explicit source-error correction in a derived uTiming copy, never the snapshot."""
import json
import apc
from compat.corpus import verify_snapshot
from compat.frontend import CompatibilityError
from compat.targets import get_target
from run_systick import observe,write,sha,CTRL,LOAD,VAL,MARKER

ROOT=apc.ROOT;WORK=ROOT/'build/systick-legacy';SNAPSHOT=ROOT/'legacy-snapshots/autonomy-20261206/GozStend'
ORIGINAL_SHA='36c49ad9f5ef4394c0c96d9346b078353d27e8e9f9c6c8da1078ab6e8d038e40'

def corrected_unit():
    verify_snapshot(SNAPSHOT)
    original=SNAPSHOT/'uTiming.mpas';assert sha(original)==ORIGINAL_SHA
    raw=original.read_bytes();old=b'STK_LOAD:=0xFFFFFFFF;';new=b'STK_LOAD:=0x00FFFFFF;'
    assert raw.count(old)==1
    derived=WORK/'input/uTiming.mpas';derived.parent.mkdir(parents=True,exist_ok=True);derived.write_bytes(raw.replace(old,new))
    assert original.read_bytes()==raw
    return original,derived,{'originalSha256':ORIGINAL_SHA,'derivedSha256':sha(derived),'line':49,'before':old.decode(),'after':new.decode(),
        'scope':'Explicit derived-copy experiment after user acknowledged source error; assumes intended maximum 24-bit reload. Not an automatic compiler rewrite or confirmation of intended timer period.'}

def expected(mode,initial):
    ctrl=initial;load=0x654321;val=0x123456;traces=[]
    def read(address):
        nonlocal ctrl
        value={CTRL:ctrl,LOAD:load,VAL:val}[address];traces.append(('read',address,4,value))
        if address==CTRL:ctrl &= 7
        return value
    def store(address,value):
        nonlocal ctrl,load,val
        traces.append(('write',address,4,value))
        if address==CTRL:ctrl=(ctrl&0x10000)|value
        elif address==LOAD:load=value
        else:val=0;ctrl &= 7
    def bit(index,value):
        previous=read(CTRL)&7;store(CTRL,(previous&~(1<<index))|(value<<index))
    if mode==0:
        bit(0,0);bit(1,0);store(VAL,0xffffff);store(LOAD,0xffffff);bit(2,1);bit(0,1);bit(1,1)
    elif mode==1:store(VAL,0xffffff)
    else:store(LOAD,0xffffff);store(VAL,0);bit(0,1);bit(1,1);bit(2,1)
    values=[55 if mode==2 else 0,read(CTRL),read(CTRL),read(LOAD),read(VAL)]
    return values,traces

def main():
    tracked=['tests/run_systick_legacy.py','tests/run_systick.py','libraries/stm32/MikroSysTickF401.pas','compat/systick.py','compat/libraries.py','compat/frontend.py','compat/interrupts.py','compat/armbuild.py','apc.py']
    report={'status':'running','hardwareTested':False,'scope':'Isolated real uTiming unit in a derived build copy; ARM MMIO accesses with non-ticking model. No full GozStend execution or timer/IRQ hardware claim.',
        'sourceHashes':{p:sha(ROOT/p) for p in tracked},'images':[]}
    output=ROOT/'reports/systick-legacy-tests.json'
    try:
        original,derived,correction=corrected_unit();report['correction']=correction
        source=write(WORK/'input/SysTickProbe.mpas',f'''program SysTickProbe;
uses uTiming;
var Results:array[0..5]of dword;Mode,InputValue:dword;
procedure RunProbe;
begin
  HiTimer:=InputValue;
  case Mode of
    0:InitMainTimer;
    1:SetTimer;
    2:Set_System_Tick;
  end;
  Results[0]:=HiTimer;Results[1]:=STK_CTRL;Results[2]:=STK_CTRL;
  Results[3]:=STK_LOAD;Results[4]:=STK_VAL;Results[5]:=${MARKER:X};
end;
begin RunProbe;while true do;end.
''')
        try:apc.build(source,[original],WORK/'original-rejected','release',target='STM32F401RC',libraries=['systick-f401'])
        except CompatibilityError as exc:
            assert exc.code=='MP024' and exc.line==49,(exc.code,exc.line)
            report['originalRejection']={'code':exc.code,'line':exc.line,'column':exc.column,'message':exc.message}
            assert not (WORK/'original-rejected/build-result.json').exists()
        else:raise AssertionError('Accepted original invalid reload')
        for name in ('STM32F401CC','STM32F401RC','STM32F401RE'):
            for profile in ('debug','release'):
                out=WORK/name/profile;built=apc.build(source,[derived],out,profile,target=name,libraries=['systick-f401'])
                rows=[observe(out,get_target(name),mode,bits|(flag<<16),input_value=55,oracle=expected,read_count=5) for mode in range(3) for bits in range(8) for flag in range(2)]
                assert [b['vectorIndex'] for b in built['interruptBindings']]==[15]
                report['images'].append({'target':name,'profile':profile,'binSha256':built['sha256'],'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],'cases':rows})
                print(name,profile,len(rows),'derived uTiming cases passed',flush=True)
        verify_snapshot(SNAPSHOT);assert sha(original)==ORIGINAL_SHA
        report['summary']={'images':6,'cases':288,'checkedValues':1440,'snapshotUnchanged':True};report['status']='passed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:output.write_bytes((json.dumps(report,indent=2)+'\n').encode())

if __name__=='__main__':main()

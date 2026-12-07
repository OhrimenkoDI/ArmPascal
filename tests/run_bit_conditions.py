"""Eager Boolean predicates: native ARM versus production and independent bus model."""
import json
import compare_targets as native
import investigate_bits as oracle
from compat.targets import TARGETS
from emulator_version import engine_info
import apc

ROOT=native.ROOT;WORK=ROOT/'build/bit-condition-tests'

# Pascal inputs and an independent truth/bus model. Python bitwise Boolean
# operators deliberately evaluate both operands; no Python and/or shortcuts.
CASES=[
 ('(ProbeState=0) and (InputBit=0)',lambda m:(m.state==0)&(m.input()==0)),
 ('(ProbeState=0) or (InputBit=1)',lambda m:(m.state==0)|(m.input()==1)),
 ('(InputBit=0) and (ProbeState=100)',lambda m:(m.input()==0)&(m.state==100)),
 ('(InputBit=1) or (ProbeState=100)',lambda m:(m.input()==1)|(m.state==100)),
 ('(InputBit=0) and (InputBit=1)',lambda m:(m.input()==0)&(m.input()==1)),
 ('(InputBit=1) and (InputBit=0)',lambda m:(m.input()==1)&(m.input()==0)),
 ('(InputBit=0) or (InputBit=1)',lambda m:(m.input()==0)|(m.input()==1)),
 ('(InputBit=1) or (InputBit=0)',lambda m:(m.input()==1)|(m.input()==0)),
 ('(InputBit=0) xor (OutputBit=1)',lambda m:(m.input()==0)^(m.output()==1)),
 ('(OutputBit=0) xor (InputBit=1)',lambda m:(m.output()==0)^(m.input()==1)),
 ('(InputBit=0) and (OutputBit=1)',lambda m:(m.input()==0)&(m.output()==1)),
 ('(OutputBit=0) and (InputBit=1)',lambda m:(m.output()==0)&(m.input()==1)),
 ('(InputBit=0) or (OutputBit=1)',lambda m:(m.input()==0)|(m.output()==1)),
 ('(OutputBit=0) or (InputBit=1)',lambda m:(m.output()==0)|(m.input()==1)),
 ('(InputBit=0) and (OutputBit=1) and (InputBit=0) and ((ProbeState=0) or (ProbeState=100))',lambda m:(m.input()==0)&(m.output()==1)&(m.input()==0)&((m.state==0)|(m.state==100))),
 ('((InputBit=1) or (OutputBit=0)) and ((InputBit=0) or (ProbeState=100))',lambda m:((m.input()==1)|(m.output()==0))&((m.input()==0)|(m.state==100))),
 ('(InputBit=0) or (OutputBit=1) and (InputBit=1)',lambda m:(m.input()==0)|((m.output()==1)&(m.input()==1))),
 ('((ProbeState=0) and (ProbeState=100)) or (InputBit=0)',lambda m:((m.state==0)&(m.state==100))|(m.input()==0)),
 ('((ProbeState=0) or (ProbeState=100)) and (InputBit=1)',lambda m:((m.state==0)|(m.state==100))&(m.input()==1)),
 ('(ProbeState.0=0) and (InputBit=0)',lambda m:((m.state&1)==0)&(m.input()==0)),
 ('(InputBit=1) or (ProbeState.1=1)',lambda m:(m.input()==1)|(((m.state>>1)&1)==1)),
 ('(0=1) and (InputBit=0)',lambda m:(0==1)&(m.input()==0)),
 ('(0=0) and (InputBit=0)',lambda m:(0==0)&(m.input()==0)),
 ('(0=1) or (InputBit=0)',lambda m:(0==1)|(m.input()==0)),
 ('(0=0) or (InputBit=0)',lambda m:(0==0)|(m.input()==0)),
 ('(InputBit=0) and (0=1)',lambda m:(m.input()==0)&(0==1)),
 ('(InputBit=0) and (0=0)',lambda m:(m.input()==0)&(0==0)),
 ('(InputBit=0) or (0=1)',lambda m:(m.input()==0)|(0==1)),
 ('(InputBit=0) or (0=0)',lambda m:(m.input()==0)|(0==0)),
]
COUNT=len(CASES)*6+2


def write(path,text):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(text.replace('\r\n','\n').replace('\n','\r\n').encode('ascii'));return path


def source():
    body=[]
    for i,(expression,_) in enumerate(CASES):
        body.append(f'SetPhase(BaseIndex+{i}+1);if {expression} then Results[BaseIndex+{i}]:=1 else Results[BaseIndex+{i}]:=0;')
    return '''program NativeBitProbe;
const States:array[0..2]of byte=(0,100,3);
var InputBit:sbit at GPIOA_IDR.B1;OutputBit:sbit at GPIOA_ODR.B2;
Results:array[0..COUNT]of dword;Phase:dword;
ProbeState,OutputValue:byte;StateIndex,BaseIndex,Counter:word;
procedure SetPhase(Value:dword);begin Phase:=Value;end;
procedure RunCases;
begin
BODY
end;
begin
BaseIndex:=0;StateIndex:=0;
while StateIndex<3 do begin
  ProbeState:=States[StateIndex];OutputValue:=0;
  while OutputValue<2 do begin
    SetPhase(900);OutputBit:=OutputValue;RunCases;
    BaseIndex:=BaseIndex+CASES;Inc(OutputValue);
  end;
  Inc(StateIndex);
end;
SetPhase(901);Counter:=0;
while (Counter<2) and (InputBit=1) do Inc(Counter);
Results[COUNTMINUS2]:=Counter;
SetPhase(902);Counter:=0;
repeat Inc(Counter);until (Counter>=2) or (InputBit=0);
Results[COUNTMINUS1]:=Counter;
Results[COUNT]:=$600D0076;while true do;
end.
'''.replace('COUNTMINUS2',str(COUNT-2)).replace('COUNTMINUS1',str(COUNT-1)).replace('COUNT',str(COUNT)).replace('CASES',str(len(CASES))).replace('BODY','\n'.join(body))


class Model:
    def __init__(self,target,regs):
        self.band=target.cpu=='cortex-m4';self.regs=regs;self.trace=[]
        self.reads=0;self.word=0;self.phase=0;self.state=0
    def event(self,reg,access,value,bit):
        address=self.regs[reg]
        self.trace.append(dict(phase=self.phase,register=reg,access=access,value=value,width=4,
            address=0x42000000+(address-0x40000000)*32+bit*4 if self.band else address,
            mechanism='bit-band' if self.band else 'register',bit=bit if self.band else None))
    def input(self):
        bit=self.reads&1;self.reads+=1
        self.event('GPIOA_IDR','read',bit if self.band else 0x5a5a0000|(bit<<1),1)
        return bit
    def output(self):
        self.event('GPIOA_ODR','read',(self.word>>2)&1 if self.band else self.word,2)
        return (self.word>>2)&1
    def set_output(self,value):
        if not self.band:self.event('GPIOA_ODR','read',self.word,2)
        self.word=(self.word&~4)|(value<<2)
        self.event('GPIOA_ODR','write',value if self.band else self.word,2)


def expected(target,regs):
    model=Model(target,regs);values=[]
    for state in (0,100,3):
        model.state=state
        for output in (0,1):
            model.phase=900;model.set_output(output)
            for _,evaluate in CASES:
                model.phase=len(values)+1;values.append(int(evaluate(model)))
    model.phase=901;counter=0
    while (counter<2)&(model.input()==1):counter+=1
    values.append(counter);model.phase=902;counter=0
    while True:
        counter+=1
        if (counter>=2)|(model.input()==0):break
    values.append(counter)
    return values,model.trace,model.reads


def main(native_only=False):
    oracle.COUNT=COUNT;native.WORK=WORK/'native';text=source()
    fixture=ROOT/'tests/fixtures/BitConditionProbe.mpas'
    assert fixture.read_text(encoding='ascii')==text
    forms={}
    for form in ('program','unit'):
        units=[];body=text
        if form=='unit':
            body=body.replace('program NativeBitProbe;','unit BitConditionUnit;procedure RunProbe;',1)
            body=body.replace('procedure SetPhase(','implementation\nprocedure SetPhase(',1)
            body=body.replace('begin\nBaseIndex:=0;','procedure RunProbe;\nbegin\nBaseIndex:=0;',1)
            body=body.rstrip()[:-4]+'end;\nend.\n'
            units=[write(WORK/'inputs'/form/'BitConditionUnit.mpas',body)]
            body='program NativeBitProbe;uses BitConditionUnit;begin RunProbe;end.'
        ns=write(WORK/'inputs'/form/'native/NativeBitProbe.mpas',body)
        fs=write(WORK/'inputs'/form/'fpc/ExplicitBitPort.mpas',body.replace('program NativeBitProbe;','program ExplicitBitPort;',1))
        forms[form]=(ns,fs,units)
    tracked=['tests/run_bit_conditions.py','tests/fixtures/BitConditionProbe.mpas','compat/sbits.py','compat/ram_scopes.py','compat/ram_bits.py',
        'compat/frontend.py','compat/sbit_bindings.py','compat/gpio.py','apc.py','tests/investigate_bits.py']
    report={'status':'running','nativeOnly':native_only,'hardwareTested':False,'emulator':engine_info(),
        'fpcSha256':native.sizes.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
        'sourceHashes':{p:native.sizes.sha(ROOT/p) for p in tracked},'targets':{},
        'scope':'Explicit comparisons combined by eager Boolean AND/OR/XOR, program/unit, IF/WHILE/UNTIL. Independent truth and ordered GPIO bus model. Alternating input on every bus read. No calls, arbitrary Boolean storage, hardware or timing guarantees.'}
    try:
        for target in TARGETS.values():
            compiler=native.prepare_native(target);row=report['targets'][target.name]={}
            values,trace,reads=expected(target,oracle.addresses(compiler,target))
            row['independentReference']={'values':values,'trace':trace,'inputReads':reads}
            for form,(ns,fs,units) in forms.items():
                group=row[form]={}
                jobs=[('native',()),('native-O4-SSA',('-O11111114','-SSA')),('native-O5-SSA',('-O11111115','-SSA'))]
                if not native_only:jobs += [('debug',None),('release',None)]
                for label,options in jobs:
                    fpc=options is None
                    if fpc:
                        out=WORK/target.name/form/label;built=apc.build(fs,units,out,label,target=target.name)
                    else:
                        native.WORK=WORK/'native'/form/label
                        out,built=native.build_native(compiler,target,ns,units,options=options)
                    data=oracle.observe(out,built,target,compiler,fpc=fpc)
                    group[label]={'binSha256':built['sha256'],'flashBytes':built['flashBytes' if fpc else 'flashBinBytes'],
                        'staticRamBytes':built['staticRamBytes'],**data}
                    if not fpc:group[label]['compilerInputs']=built['inputHashes']
                    assert data['values']==values,(target.name,form,label,'values',[(i,a,b) for i,(a,b) in enumerate(zip(data['values'],values)) if a!=b])
                    assert data['inputReads']==reads,(target.name,form,label,'reads',data['inputReads'],reads)
                    assert oracle.normalize(data['trace'])==trace,(target.name,form,label,'bus order',len(data['trace']),len(trace))
            if not native_only:
                # NOT of a compound predicate is checked against the independent
                # inverse truth model; this is not native-source equivalence.
                # The existing native G030 comparison-NOT linker defect is
                # tracked separately by run_sbits.py.
                control=text.replace('program NativeBitProbe;','program ExplicitBitPort;',1)
                for expression,_ in CASES:
                    control=control.replace('if '+expression+' then','if not ('+expression+') then')
                entry=write(WORK/'inputs/negated/ExplicitBitPort.mpas',control)
                group=row['negated-control']={}
                inverted=[v^1 for v in values[:-2]]+values[-2:]
                for profile in ('debug','release'):
                    out=WORK/target.name/'negated'/profile
                    built=apc.build(entry,[],out,profile,target=target.name)
                    data=oracle.observe(out,built,target,compiler,fpc=True)
                    assert data['values']==inverted,(target.name,profile,'NOT values')
                    assert oracle.normalize(data['trace'])==trace,(target.name,profile,'NOT GPIO order')
                    group[profile]={'binSha256':built['sha256'],'sourceSha256':native.sizes.sha(entry),
                        'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],**data}
            print(target.name,'eager conditions, values and exact GPIO order pass',flush=True)
        report['status']='passed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/('build/bit-condition-native-oracle.json' if native_only else 'reports/bit-condition-tests.json')).write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    import sys
    main('--native-only' in sys.argv)

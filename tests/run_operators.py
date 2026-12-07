"""Execute overloaded numeric record operators against independent math oracles."""
import json
import struct
from pathlib import Path
import compare_targets as native
from run_record_layout import observe
from compat.targets import TARGETS
from emulator_version import engine_info
import apc

ROOT=native.ROOT
WORK=ROOT/'build/operator-tests'
MARKER=0x600D0055


def qmul(a,b):
    # Hamilton product from scalar/vector dot and cross operations.
    w,v=a[0],a[1:];s,u=b[0],b[1:]
    dot=sum(x*y for x,y in zip(v,u))
    cross=[v[(i+1)%3]*u[(i+2)%3]-v[(i+2)%3]*u[(i+1)%3] for i in range(3)]
    return [w*s-dot,*[w*u[i]+s*v[i]+cross[i] for i in range(3)]]


def mmul(a,b):return [sum(a[row*3+k]*b[k*3+col] for k in range(3)) for row in range(3) for col in range(3)]
def plus(a,b):return [x+y for x,y in zip(a,b)]
def minus(a,b):return [x-y for x,y in zip(a,b)]
def scale(a,s):return [x*s for x in a]
def cmul(a,b):
    z=complex(*a)*complex(*b)
    return [z.real,z.imag]


def prepare():
    identity=[1,0,0,0,1,0,0,0,1]
    cases=[
        {'complex':([1.5,-2],[-0.5,4]),'quaternion':([1,2,3,4],[0.5,-1,2,-0.5]),
         'matrix':([1,2,3,0,-1,4,2,0,0.5],[-2,1,0,3,0,2,1,4,-1]),'scale':-0.5},
        {'complex':([0,0],[2,-3]),'quaternion':([0,1,0,0],[0,0,1,0]),
         'matrix':(identity,[2,-1,4,0,3,0,-2,1,0.5]),'scale':2},
        {'complex':([-1.25,0.5],[0.25,-0.75]),'quaternion':([1,0,0,0],[-1,0.25,-0.5,2]),
         'matrix':([0]*9,identity),'scale':0},
        {'complex':([16,-8],[-4,2]),'quaternion':([0,0,0,0],[1,-1,2,-2]),
         'matrix':([0.25,-0.5,0.75,1,-1.25,1.5,-1.75,2,-2.25],[-1,2,0.5,3,-4,-0.25,1,0,2]),'scale':1.5},
    ]
    lines=['program OperatorProbe;','uses ArmMath;',
           'type TRealBits=record case byte of 0:(Number:real);1:(Bits:dword);end;',
           'var Results:array[0..1023]of dword; ResultIndex:word; Raw:TRealBits;',
           '    ComplexLeft,ComplexRight,ComplexValue:TComplex;',
           '    QuaternionLeft,QuaternionRight,QuaternionValue:TQuaternion;',
           '    MatrixLeft,MatrixRight,MatrixValue:TMatrix3;',
           'procedure SaveReal(NumberValue:real);begin Raw.Number:=NumberValue;Results[ResultIndex]:=Raw.Bits;Inc(ResultIndex);end;',
           'procedure SaveComplex(const Item:TComplex);begin SaveReal(Item.Re);SaveReal(Item.Im);end;',
           'procedure SaveQuaternion(const Item:TQuaternion);begin SaveReal(Item.W);SaveReal(Item.X);SaveReal(Item.Y);SaveReal(Item.Z);end;',
           'procedure SaveMatrix(const Item:TMatrix3);var I,J:integer;begin for I:=0 to 2 do for J:=0 to 2 do SaveReal(Item.Elements[I,J]);end;',
           'begin ResultIndex:=0;']
    expected=[];labels=[]
    def real(value):return repr(float(value))
    specs=[('complex','Complex',['Re','Im'],cmul),('quaternion','Quaternion',['W','X','Y','Z'],qmul),
           ('matrix','Matrix',[f'Elements[{i},{j}]' for i in range(3) for j in range(3)],mmul)]
    for ci,case in enumerate(cases):
        for kind,prefix,fields,multiply in specs:
            a,b=case[kind];s=case['scale']
            for side,values in [('Left',a),('Right',b)]:
                for field,value in zip(fields,values):lines.append(f'{prefix}{side}.{field}:={real(value)};')
            operations=[('add',f'{prefix}Left+{prefix}Right',plus(a,b)),
                        ('subtract',f'{prefix}Left-{prefix}Right',minus(a,b)),
                        ('negate',f'-{prefix}Left',scale(a,-1)),
                        ('multiply',f'{prefix}Left*{prefix}Right',multiply(a,b)),
                        ('reverse',f'{prefix}Right*{prefix}Left',multiply(b,a)),
                        ('rightScale',f'{prefix}Left*{real(s)}',scale(a,s)),
                        ('leftScale',f'{real(s)}*{prefix}Left',scale(a,s)),
                        ('precedence',f'{prefix}Left+{prefix}Right*{prefix}Left',plus(a,multiply(b,a))),
                        ('parentheses',f'({prefix}Left+{prefix}Right)*{prefix}Left',multiply(plus(a,b),a))]
            for label,expression,result in operations:
                lines.append(f'{prefix}Value:={expression};Save{prefix}({prefix}Value);')
                expected.extend(result);labels.extend(f'{ci}/{kind}/{label}/{field}' for field in fields)
            lines.append(f'{prefix}Value:={prefix}Left;{prefix}Value:={prefix}Value*{prefix}Value;Save{prefix}({prefix}Value);')
            expected.extend(multiply(a,a));labels.extend(f'{ci}/{kind}/selfAssign/{field}' for field in fields)
            # Confirm const inputs were not overwritten by hidden result storage.
            for side,values in [('Left',a),('Right',b)]:
                lines.append(f'Save{prefix}({prefix}{side});')
                expected.extend(values);labels.extend(f'{ci}/{kind}/unchanged{side}/{field}' for field in fields)
    for prefix,value in [('Complex',[1.25,2.5]),('Quaternion',[1,-2,3,-4])]:
        ctor='Complex(1.25,-2.5)' if prefix=='Complex' else 'Quaternion(1.0,2.0,-3.0,4.0)'
        lines.append(f'{prefix}Value:=Conjugate{prefix}({ctor});Save{prefix}({prefix}Value);')
        expected.extend(value);labels.extend(f'constructorConjugate/{prefix}/{i}' for i in range(len(value)))
    lines.append('MatrixValue:=MatrixIdentity;SaveMatrix(MatrixValue);')
    expected.extend(identity);labels.extend(f'identity/{i}' for i in range(9))
    assert len(expected)<1024
    lines.extend([f'Results[{len(expected)}]:=0x{MARKER:X};','while True do;end.'])
    # Keep only the required result storage, to fit the 8 KiB G030 comfortably.
    lines[3]=lines[3].replace('0..1023',f'0..{len(expected)}')
    path=WORK/'inputs/OperatorProbe.mpas';path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(('\r\n'.join(lines)+'\r\n').encode())
    return path,expected,labels,cases


def main():
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
        'scope':'Global FPC record operators +, binary/unary -, record and scalar *; Hamilton WXYZ quaternions; row/column matrix products. Exact finite binary-fraction datasets; signed zero signs not compared. No NaN/Inf/denormal/external ABI or hardware/FPU claim.',
        'fpcSha256':native.sizes.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
        'scriptSha256':native.sizes.sha(Path(__file__)),'targets':{}}
    try:
        source,expected,labels,cases=prepare()
        unit=ROOT/'libraries/math/ArmMath.mpas'
        demo=ROOT/'examples/operators/OperatorDemo.mpas'
        report['inputHashes']={str(p.relative_to(ROOT)):native.sizes.sha(p) for p in (unit,demo)}
        report['generatedProbeSha256']=native.sizes.sha(source)
        report['observerSha256']=native.sizes.sha(ROOT/'tests/run_record_layout.py')
        report['parameterParserSha256']=native.sizes.sha(ROOT/'compat/records.py')
        report['datasets']=cases;report['expected']=expected;report['labels']=labels
        report['observationsPerProfile']=len(expected)
        report['negativeCases']={}
        for name,expression in [('MixedTypes','CA+QA'),('UndefinedDivision','MA/MA')]:
            bad=WORK/'inputs'/(name+'.mpas')
            bad.write_bytes(('program '+name+';\r\nuses ArmMath;\r\nvar CA:TComplex;QA:TQuaternion;MA:TMatrix3;\r\nbegin\r\nCA:='+expression+';\r\nend.\r\n').encode())
            bad_out=WORK/'negative'/name
            try:apc.build(bad,[unit],bad_out,'release',target='STM32G030F6')
            except RuntimeError as exc:
                message=str(exc)
                assert str(bad)+'(5,' in message and 'not overloaded' in message.lower(),message
                assert not (bad_out/'build-result.json').exists()
                report['negativeCases'][name]={'diagnostic':message,'sourceSha256':native.sizes.sha(bad)}
            else:raise AssertionError((name,'invalid operator expression accepted'))
        for target in TARGETS.values():
            row={'profiles':{}};report['targets'][target.name]=row
            for profile in ['debug','release']:
                out=WORK/target.name/profile
                built=apc.build(source,[unit],out,profile,target=target.name)
                bits,stats=observe(out,source.stem,len(expected),MARKER,target,
                    watch_symbols=['FPC_GETMEM','SYSTEM_$$_REALLOCMEM','SYSTEM_$$_ALLOCMEM'])
                assert not any(stats['watchedCalls'].values()),('Unexpected allocation',stats['watchedCalls'])
                stats['remainingRamAfterObservedStack']=target.ram_bytes-built['staticRamBytes']-stats['observedStackBytes']
                assert stats['remainingRamAfterObservedStack']>=1024,('Insufficient measured RAM margin',stats)
                actual=list(struct.unpack('<'+str(len(bits))+'f',struct.pack('<'+str(len(bits))+'I',*bits)))
                errors=[(labels[i],value,expected[i]) for i,value in enumerate(actual) if value!=expected[i]]
                assert not errors,(target.name,profile,errors[:10])
                demo_out=out/'demo';demo_built=apc.build(demo,[unit],demo_out,profile,target=target.name)
                demo_bits,demo_stats=observe(demo_out,demo.stem,6,0x600D0054,target)
                demo_values=list(struct.unpack('<6f',struct.pack('<6I',*demo_bits)))
                assert demo_values==[-4,12,1,-1,3,0],demo_values
                row['profiles'][profile]={'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],
                    'binSha256':built['sha256'],'values':actual,'execution':stats,
                    'demo':{'values':demo_values,'flashBytes':demo_built['flashBytes'],
                            'staticRamBytes':demo_built['staticRamBytes'],'binSha256':demo_built['sha256'],'execution':demo_stats}}
            print(target.name,len(expected),'operator results and demo passed per profile',flush=True)
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/operator-tests.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()

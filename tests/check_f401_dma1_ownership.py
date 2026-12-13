"""F401 DMA1 client selection. Run only the neutral images on the model."""
import sys,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests'),str(ROOT/'tmp/testdeps')]
import check_f401_i2c_bits as bits
import apc,run_dma_config as config,run_goz_f401_soft_i2c as stand
from compat.targets import get_target
from compat.corpus import verify_snapshot
BASE=bits.BASE
WORK=ROOT/'build/rc-1411'
import re
from compat.project import read_source,read_project
from compat.frontend import tokenize
from compat.project_scope import SourceScope
digest=bits.digest
LIBS=['dma1-config-f401','dma1-buffers-f401','i2c1-f401','tim3-registers-f401']
NAME='SharedProbe'
SRC="""program SharedProbe;
var Words: array[0..3] of Word;
    Results: array[0..1] of DWord;
procedure SelectBus;
begin
  DMA1_S7PAR := @I2C1_DR;
end;
procedure SelectTimer;
begin
  DMA1_S7PAR := @TIM3_CCR3;
  DMA1_S7M0AR := @Words[0];
  DMA1_S7NDTR := 4;
end;
begin
  SelectBus;
  SelectTimer;
  Results[0]:=37;
  Results[1]:=$600D0099;
  while true do;
end.
"""
def mixed(stream):
    return SRC[:SRC.index('procedure')] + f"""begin
  DMA1_S{stream}PAR := @I2C1_DR;
  DMA1_S{stream}M0AR := @Words[0];
  DMA1_S{stream}NDTR := 4;
  Results[0]:=37;
  Results[1]:=$600D0099;
  while true do;
end.
"""
def assemble(key,source,profile):
    source=config.write(WORK/'inputs'/key/(NAME+'.mpas'),source)
    out=WORK/key/profile
    try:
        data=apc.build(source,[],out,profile,target='STM32F401RC',libraries=LIBS)
    except (ValueError,RuntimeError) as e:
        assert not (out/'build-result.json').exists()
        return dict(error=str(e).splitlines()[0].replace(str(ROOT),'<root>'),source=digest(source))
    return dict(bin=data['sha256'],flash=data['flashBytes'],ram=data['staticRamBytes'],source=digest(source))

def project():
    verify_snapshot(BASE)
    assert digest(BASE/'corpus-manifest.json')=='e46482f7bbc5394521fcb5d3cf82c42f49076326dc47794291ba2965086af99e'
    project=BASE/'F401.mppar'
    omit='uADXL345401.mpas'
    rows={}
    for profile in ('debug','release'):
        for mode in ('listed','soft-unadjusted','soft'):
            out=WORK/'project'/mode/profile
            omit_units=[] if mode=='listed' else [omit]
            fixes=[] if mode=='soft-unadjusted' else ['goz-systick-reload']
            libs=stand.LIBRARIES+(['i2c1-f401'] if mode=='listed' else [])
            try:
                meta=apc.build(project,[],out,profile,libraries=libs,fixes=fixes,exclude_units=omit_units)
            except (ValueError,RuntimeError) as err:
                first=str(err).splitlines()[0].replace(str(ROOT),'<root>')
                assert not (out/'build-result.json').exists()
                rows[mode+'-'+profile]=dict(error=first)
                print(first)
                continue
            assert meta['legacyProject']['excludedUnits']==omit_units
            binary,=out.glob('*.bin')
            assert digest(binary)==meta['sha256']
            rows[mode+'-'+profile]=dict(bin=meta['sha256'],flash=meta['flashBytes'],ram=meta['staticRamBytes'],
                                        disassembly=digest(binary.with_suffix('.disasm.txt')))
    verify_snapshot(BASE)
    return rows

def evidence():
    listed=[BASE/f for f in read_project(BASE/'F401.mppar')['files']]
    assert len(listed)==10
    hard=BASE/'uADXL345401.mpas'
    assert hard in listed
    texts={path:read_source(path)[0] for path in listed}
    tokens={path:[t for t in tokenize(s) if t.kind not in ('space','comment')] for path,s in texts.items()}
    keys={path:[t.text.lower() for t in row] for path,row in tokens.items()}
    names={e.token.text.lower() for e in SourceScope(texts[hard],hard,'unit').exports()} | {hard.stem.lower()}
    assert len(names)==9
    assert keys[hard][-4:]==['end',';','end','.']
    assert not {'initialization','finalization','iv','ics','external','asm'}.intersection(keys[hard])
    for path in listed:
        if path!=hard:
            assert not names.intersection(keys[path]),path
    assignments=[]
    for path,row in keys.items():
        for i,k in enumerate(row):
            if k=='dma1_s7par' and row[i+1:i+3]==[':=','@']:
                assignments.append((path.name,tokens[path][i].line,row[i+3]))
    assert [t.line for t in tokens[hard] if t.text.lower()=='i2c1_cr1']==[207]
    assert assignments==[('uADXL345401.mpas',201,'i2c1_dr'),('uTim3DMA401.mpas',281,'tim3_ccr3')]
    main=listed[0]
    calls=[(t.text,t.line) for t in tokens[main] if t.text.lower() in ('tim3dmainit','adxl34sottinit')]
    assert calls==[('ADXL34SottInit',35),('Tim3DMAInit',37)]
    listing=ROOT/'legacy-snapshots/listings-20261207/GozStend/F401.lst'
    entries=json.loads((listing.parents[1]/'manifest.json').read_bytes())['files']
    item,=[entry for entry in entries if ROOT/entry['snapshot']==listing]
    assert digest(listing)==item['sha256']
    old=listing.read_text('cp1251')
    assert all(re.search(r'\bBL\s+_'+name+r'\+0\b',old) for name,_ in calls)
    assert not re.search(r'^_(I2C1_Write_DMA|InitADXL345|ADXL345Init):',old,re.I|re.M)
    return dict(assignments=assignments,publicNames=sorted(names-{hard.stem.lower()}),
                mainCalls=calls,archiveSha256=digest(listing),sources={p.name:digest(p) for p in listed})


def inspect_project(rows):
    for profile in ('debug','release'):
        assert 'uADXL345401.mpas(205,3) Error: MP038:' in rows['listed-'+profile]['error']
        assert 'uTiming.mpas(49,13) Error: MP024:' in rows['soft-unadjusted-'+profile]['error']
        out=WORK/'project'/'soft'/profile
        code=(out/'MyProject.disasm.txt').read_text('ascii')
        calls={}
        for name in ('ADXL34SOTTINIT','TIM3DMAINIT','APCSTARTTIMER3DMA1'):
            sites=[line.split(':',1)[0].strip() for line in code.splitlines() if '\tbl\t' in line and name in line]
            assert sites
            calls[name]=sites
        assert 'UADXL345401' not in code and 'I2C1_WRITE_DMA' not in code
        rows['soft-'+profile]['calls']=calls


def model(key,profile,stream,*,rebound=True):
    out=WORK/key/profile
    words=next(int(s.split()[0],16) for s in (out/(NAME+'.symbols.txt')).read_text().splitlines() if s.endswith('_WORDS'))
    cr=0x40026010+0x18*stream
    read=('read',cr,4,0)
    trace=[read,('write',cr+8,4,0x40005410)]
    if rebound:
        trace.extend([read,('write',cr+8,4,0x4000043C if stream==7 else 0x40000438)])
    trace.extend([read,('write',cr+12,4,words),('write',cr+4,4,4)])
    target=get_target('STM32F401RC')
    assert config.observe(out,target,trace,image_name=NAME)[0]==[37]
    cases=0
    for i,event in enumerate(trace):
        if event==read:
            busy=trace[:i]+[('read',cr,4,1)]
            assert config.observe(out,target,busy,image_name=NAME,halt=True) is None
            cases+=1
    code=(out/(NAME+'.disasm.txt')).read_text('ascii')
    assert 'APCPROGRAMDMA1WORDS' in code and 'APCSTARTTIMER3DMA1' not in code
    assert ('APCDMA1BINDTIMER3PERIPHERAL' in code)==rebound
    return dict(trace=trace,busyStops=cases,disassembly=digest(out/(NAME+'.disasm.txt')))


def independent():
    rows={}
    for name,stmt,error in (
        ('Reload','STK_LOAD:=$FFFFFFFF;', 'MP024: SysTick value sets reserved bits'),
        ('Control','I2C1_CR1:=DataWord;', 'Identifier not found "I2C1_CR1"')):
        text=f'program {name};\nvar DataWord:DWord;\nbegin\n  DataWord:=0;\n  {stmt}\nend.\n'
        src=config.write(WORK/'inputs'/(name+'.mpas'),text)
        for profile in ('debug','release'):
            out=WORK/name/profile
            try:
                apc.build(src,[],out,profile,target='STM32F401RC',libraries=['systick-f401'])
            except (ValueError,RuntimeError) as err:
                first=str(err).splitlines()[0].replace(str(ROOT),'<root>')
                assert error in first and '(5,' in first,first
                assert not (out/'build-result.json').exists()
                rows[name+'-'+profile]=dict(error=first,source=digest(src))
            else:
                raise AssertionError('Recheck the expected non-DMA diagnostic')
            if name=='Control':
                enabled=WORK/'Control-enabled'/profile
                meta=apc.build(src,[],enabled,profile,target='STM32F401RC',libraries=['i2c1-f401','systick-f401'])
                assert '__APCVOLATILESTORE32' in (enabled/'Control.disasm.txt').read_text('ascii')
                rows['Control-enabled-'+profile]=dict(bin=meta['sha256'],source=digest(src))
    return rows


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    rows={}
    for stream in (5,7):
        simple=SRC.replace('S7PAR',f'S{stream}PAR').replace('S7M0AR',f'S{stream}M0AR')
        simple=simple.replace('S7NDTR',f'S{stream}NDTR').replace('CCR3','CCR2' if stream==5 else 'CCR3')
        for profile in ('debug','release'):
            mode=f'bind-{stream}-{profile}'
            rows[mode]=assemble('bind-'+str(stream),simple,profile)
            assert 'bin' in rows[mode],rows[mode]
            rows[mode].update(model('bind-'+str(stream),profile,stream))
            bad=assemble('reject-'+str(stream),mixed(stream),profile)
            assert '(6,3) Error: MP037:' in bad['error'] and 'I2C1_DR' in bad['error']
            rows[f'reject-{stream}-{profile}']=bad
    result=dict(hardwareTested=False,applicationExecuted=False,neutral=rows,independent=independent())
    if '--project' in sys.argv[1:]:
        result['project']=project()
        result['sourceAudit']=evidence()
        inspect_project(result['project'])
        verify_snapshot(BASE)
    (WORK/'verified.json').write_bytes((json.dumps(result,indent=2)+'\n').encode())
    print('Verified',WORK/'verified.json')


if __name__=='__main__':
    main()

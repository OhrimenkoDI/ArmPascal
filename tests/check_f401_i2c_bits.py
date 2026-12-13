"""Audit F401 CR1/CR2 bit-band aliases on both compilers. Only neutral programs run."""
from pathlib import Path
import sys, json, hashlib, re
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests'),str(ROOT/'tmp/testdeps')]
import apc, run_dma_config as config
from compat.corpus import verify_snapshot
from compat.targets import get_target
BASE=ROOT/'build/ordinary-units-1052/projects/private/GozStend'
WORK=ROOT/'build/rc-1340'
LIB='i2c1-f401'
NAME='EnaProbe'
SRC="""program EnaProbe;
var Results: array[0..5] of DWord;
begin
  PE_I2C1_CR1_bit:=0;
  while (PE_I2C1_CR1_bit <> 0) do nop;
  pE_I2C1_CR1_Bit:=1;
  Results[0]:=PE_I2C1_CR1_bit;
  DMAEN_I2C1_CR2_bit:=1;
  Results[1]:=DMAEN_I2C1_CR2_bit;
  ITBUFEN_I2C1_CR2_bit:=0;
  Results[2]:=ITBUFEN_I2C1_CR2_bit;
  ITEVTEN_I2C1_CR2_bit:=0;
  Results[3]:=ITEVTEN_I2C1_CR2_bit;
  ITERREN_I2C1_CR2_bit:=0;
  Results[4]:=ITERREN_I2C1_CR2_bit;
  Results[5]:=$600D0099;
  while true do;
end.
"""

import compare_targets as native
from unittest.mock import patch
import run_record_strings as records
import struct
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
EXPECTED = [1,1,0,0,0]
def events(delay):
    pe = 0x420a8000
    trace = [('write',pe,4,0)] + [('read',pe,4,1)]*delay + [('read',pe,4,0)]
    trace += [('write',pe,4,1),('read',pe,4,1)]
    for address,value in ((0x420a80ac,1),(0x420a80a8,0),(0x420a80a4,0),(0x420a80a0,0)):
        trace.extend([('write',address,4,value),('read',address,4,value)])
    return trace


def vendor(target, source):
    with patch.object(native,'WORK',WORK/'mp'):
        compiler=native.prepare_native(target)
        out,report=native.build_native(compiler,target,source,[])
    for delay in (0,3):
        trace=events(delay)
        observed=[]
        def factory(*args):
            cpu=original(*args)
            start=cpu.emu_start
            def on_mem(uc,access,address,width,value,user):
                op='read' if access==UC_MEM_READ else 'write'
                exp=trace[len(observed)]
                if op=='read':
                    value=exp[3]
                    uc.mem_write(address,struct.pack('<I',value))
                observed.append((op,address,width,value))
                assert observed[-1]==exp,observed
            def run(*args,**kwargs):
                cpu.mem_map(0x42000000,0x1000000)
                cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,on_mem,begin=0x40000000,end=0x5fffffff)
                return start(*args,**kwargs)
            cpu.emu_start=run
            return cpu
        original=records.Uc
        with patch.object(records,'Uc',factory):
            values=records.native_values(out,report,target,compiler,NAME,5,config.MARKER)
        assert observed==trace and values==EXPECTED
    return dict(bin=report['sha256'],compiler=report['inputHashes']['mPARM.exe'])


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def header_audit(suffix):
    path=ROOT/'build/f401-irq-audit'/('stm32f401x'+suffix+'.h')
    reference=json.loads((ROOT/'tests/reference/f401-vector-sources.json').read_bytes())['sources'][path.name]
    assert digest(path)==reference['sha256']
    text=path.read_text('ascii')
    def match(pattern):
        return re.search(pattern,text,re.M)[1]
    normal=int(match(r'^#define PERIPH_BASE\s+(0x[\dA-F]+)UL'),16)
    band=int(match(r'^#define PERIPH_BB_BASE\s+(0x[\dA-F]+)UL'),16)
    assert match(r'^#define APB1PERIPH_BASE\s+(\w+)')=='PERIPH_BASE'
    relative=int(match(r'^#define I2C1_BASE\s+\(APB1PERIPH_BASE \+ (0x[\dA-F]+)UL\)'),16)
    fields={}
    for name in ('PE','DMAEN','ITBUFEN','ITEVTEN','ITERREN'):
        reg='CR1' if name=='PE' else 'CR2'
        offset=int(match(r'__IO uint32_t '+reg+r';\s*/\*!< I2C Control register \d,\s+Address offset: (0x\w+)'),16)
        bit=int(match(r'^#define I2C_'+reg+'_'+name+r'_Pos\s+\((\d+)U\)'))
        assert 0<=bit<32
        alias=band+32*(relative+offset)+4*bit
        fields[name]=dict(address=hex(normal+relative+offset),bit=bit,alias=hex(alias))
    assert {e[1] for e in events(0)}=={int(f['alias'],16) for f in fields.values()}
    assert [int(f['alias'],16) for f in fields.values()]==[0x420a8000,0x420a80ac,0x420a80a8,0x420a80a4,0x420a80a0]
    return dict(header=reference,fields=fields)


def image(target, source, profile):
    out=WORK/'matrix'/target.name/profile
    meta=apc.build(source,[],out,profile,target=target.name,libraries=[LIB])
    assert meta['sha256']==digest(out/(NAME+'.bin'))
    path=out/(NAME+'.disasm.txt')
    code=path.read_text('ascii')
    for operation,opcode in [('STORE',r'str\s+r1, \[r0, #0\]'),('LOAD',r'ldr\s+r0, \[r0, #0\]')]:
        symbol=r'<MIKROCOMPAT_\$\$___APCVOLATILE'+operation+r'32[^>]+>'
        assert len(re.findall(r'\bbl\s+\w+\s+'+symbol,code))==6
        assert re.search(symbol+r':\n[^\n]*\b'+opcode,code)
    for delay in (0,3):
        values,_=config.observe(out,target,events(delay),image_name=NAME,result_count=5)
        assert values==EXPECTED
    return dict(sha256=meta['sha256'],compiler=meta['compilerSha256'],disassembly=digest(path),
                flash=meta['flashBytes'],ram=meta['staticRamBytes'])


def driver(target,source,profile,reference):
    import subprocess
    out=WORK/'cli'/target.name/profile
    project=config.write(source.with_suffix('.mppar'),
                         f'[DEVICE]\nName={target.name}\nClock=84000000\n[FILES]\nFile0={source.name}\nCount=1\n')
    debug=['-DBG'] if profile=='debug' else []
    command=[sys.executable,'-B',str(ROOT/'apc.py'),'mparm','--output',str(out),'--library',LIB,
             '--','-MSF',*debug,'-p'+target.name,'-fo84','-N'+str(project),'-SP'+str(source.parent),source.name]
    process=subprocess.run(command,cwd=ROOT,capture_output=True,timeout=60)
    assert process.returncode==0,(process.stdout,process.stderr)
    meta=json.loads((out/'build-result.json').read_bytes())
    assert meta['target']==target.name and meta['profile']==profile and meta['mparmInvocation']
    assert meta['sha256']==reference['sha256']==digest(out/(NAME+'.bin'))
    assert digest(out/(NAME+'.disasm.txt'))==reference['disassembly']
    for delay in (0,3):
        values,_=config.observe(out,target,events(delay),image_name=NAME,result_count=5)
        assert values==EXPECTED
    return dict(bin=meta['sha256'],disassembly=reference['disassembly'])


def project():
    import run_goz_f401_soft_i2c as stand
    assert digest(BASE/'corpus-manifest.json')=='e46482f7bbc5394521fcb5d3cf82c42f49076326dc47794291ba2965086af99e'
    verify_snapshot(BASE)
    rows={}
    for profile in ('debug','release'):
        for enabled in (False,True):
            key=profile+('-enabled' if enabled else '-original')
            out=WORK/'project'/key
            libs=stand.LIBRARIES+([LIB] if enabled else [])
            try:
                apc.build(BASE/'F401.mppar',[],out,profile,libraries=libs,fixes=['goz-systick-reload'])
            except (ValueError,RuntimeError) as err:
                expected='(205,3) Error: MP038: I2C1 DMA1 stream 7 start requires exclusive ownership and a verified transfer policy' if enabled else (
                    '(201,3) Error: MP036: I2C1 DR address requires i2c1-f401 and DMA1 stream 0, 5, 6 or 7')
                assert str(err).splitlines()[0].endswith('uADXL345401.mpas'+expected), err
                if enabled:
                    assert 'PE_I2C1_CR1_bit' not in str(err)
                assert not (out/'build-result.json').exists()
                rows[key]=str(err).splitlines()[0].replace(str(ROOT),'<root>')
            else:
                raise AssertionError('Recheck the expected project boundary')
    verify_snapshot(BASE)
    return rows


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    source=config.write(WORK/'inputs'/(NAME+'.mpas'),SRC)
    result=dict(hardwareTested=False,source=digest(source),expected=EXPECTED,targets={},
                mmio={d:events(d) for d in (0,3)},headers={s:header_audit(s) for s in ('c','e')})
    for cpu in ('STM32F401CC','STM32F401RC','STM32F401RE'):
        target=get_target(cpu)
        result['targets'][cpu]=dict(native=vendor(target,source),debug=image(target,source,'debug'),
                                    release=image(target,source,'release'))
        row=result['targets'][cpu]
        row['cli']={p:driver(target,source,p,row[p]) for p in ('debug','release')}
    if '--project' in sys.argv[1:]:
        result['projectDiagnostics']=project()
    (WORK/'verified.json').write_bytes((json.dumps(result,indent=2)+'\n').encode())
    print('Verified',WORK/'verified.json')


if __name__=='__main__':
    main()

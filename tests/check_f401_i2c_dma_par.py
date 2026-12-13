"""F401 DMA1 PAR address-only binding. Only neutral firmware runs, in a model."""
from pathlib import Path
import sys, json, re
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests'),str(ROOT/'tmp/testdeps')]
import apc
import check_f401_i2c_bits as bits
import compare_targets as native
import run_record_strings as records
import run_dma_config as config
from compat.targets import get_target
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ

WORK=ROOT/'build/rc-1351'
LIBS=['dma1-config-f401','i2c1-f401']
NAME='ParProbe'
SRC="""program ParProbe;
var Results: array[0..1] of DWord;
begin
  DMA1_S7PAR := @I2C1_DR;
  DMA1_S0PAR := @I2C1_DR;
  dmA1_S5par := @i2c1_DR;
  if true then DMA1_S6PAR := @I2C1_DR else Results[0]:=17;
  Results[0]:=37;
  Results[1]:=$600D0099;
  while true do;
end.
"""
# Hard-coded observations, independently cross-checked against ST headers.
STREAMS={7:0x400260B8,0:0x40026010,5:0x40026088,6:0x400260A0}
DR=0x40005410


def audit(suffix):
    header=ROOT/'build/f401-irq-audit'/('stm32f401x'+suffix+'.h')
    ref=json.loads((ROOT/'tests/reference/f401-vector-sources.json').read_bytes())['sources'][header.name]
    assert bits.digest(header)==ref['sha256']
    text=header.read_text('ascii')
    def offset(name,parent):
        pattern=rf'^#define {name}_BASE\s+\({parent}_BASE \+ (0x[\dA-F]+)UL\)'
        return int(re.search(pattern,text,re.M)[1],16)
    base=int(re.search(r'^#define PERIPH_BASE\s+(0x[\dA-F]+)UL',text,re.M)[1],16)
    assert re.search(r'^#define APB1PERIPH_BASE\s+PERIPH_BASE\b',text,re.M)
    dr=int(re.search(r'__IO uint32_t DR;\s*/\*!< I2C Data register,\s+Address offset: (0x\w+)',text)[1],16)
    assert base+offset('I2C1','APB1PERIPH')+dr==DR
    dma=base+offset('AHB1PERIPH','PERIPH')+offset('DMA1','AHB1PERIPH')
    layout=text.split('} DMA_Stream_TypeDef;')[0].rsplit('typedef struct',1)[1]
    names=re.findall(r'__IO uint32_t (\w+);',layout)
    assert names==['CR','NDTR','PAR','M0AR','M1AR','FCR']
    assert re.search(r'^#define DMA_SxCR_EN_Pos\s+\(0U\)',text,re.M)
    par={}
    for stream,address in STREAMS.items():
        cr=dma+offset('DMA1_Stream'+str(stream),'DMA1')
        assert cr==address
        par[stream]=hex(cr+4*names.index('PAR'))
    return dict(header=ref,par=par,dr=hex(DR))


def events(busy=None):
    trace=[]
    for stream,address in STREAMS.items():
        # Nonzero bits outside EN must not inhibit an address update.
        trace.append(('read',address,4,0x02000400+int(stream==busy)))
        if stream==busy:
            break
        trace.append(('write',address+8,4,DR))
    return trace


def vendor(target,source):
    with patch.object(native,'WORK',WORK/'mp'):
        compiler=native.prepare_native(target)
        out,report=native.build_native(compiler,target,source,[])
    observed=[]
    original=records.Uc
    def factory(*args):
        cpu=original(*args)
        def observe(uc,access,address,width,value,user):
            observed.append(('read' if access==UC_MEM_READ else 'write',address,width,value))
        start=cpu.emu_start
        def run(*pos,**kw):
            cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,observe,begin=0x40000000,end=0x5fffffff)
            return start(*pos,**kw)
        cpu.emu_start=run
        return cpu
    with patch.object(records,'Uc',factory):
        values=records.native_values(out,report,target,compiler,NAME,1,config.MARKER)
    assert observed==events()[1::2] and values==[37],observed
    return dict(bin=report['sha256'],compiler=report['inputHashes']['mPARM.exe'],observed=observed)


def image(target,source,profile):
    out=WORK/'matrix'/target.name/profile
    meta=apc.build(source,[],out,profile,target=target.name,libraries=LIBS)
    assert meta['sha256']==bits.digest(out/(NAME+'.bin'))
    path=out/(NAME+'.disasm.txt')
    code=path.read_text('ascii')
    for operation,opcode in [('STORE',r'str\s+r1, \[r0, #0\]'),('LOAD',r'ldr\s+r0, \[r0, #0\]')]:
        symbol=r'<MIKROCOMPAT_\$\$___APCVOLATILE'+operation+r'32[^>]+>'
        assert len(re.findall(r'\bbl\s+\w+\s+'+symbol,code))==4
        assert re.search(symbol+r':\n[^\n]*\b'+opcode,code)
    values,_=config.observe(out,target,events(),image_name=NAME)
    assert values==[37]
    for busy in STREAMS:
        assert config.observe(out,target,events(busy),image_name=NAME,halt=True) is None
    return dict(bin=meta['sha256'],compiler=meta['compilerSha256'],disassembly=bits.digest(path),
                flash=meta['flashBytes'],ram=meta['staticRamBytes'],haltedWhenBusy=list(STREAMS))


def minimal():
    """Rebuild the original single-address reproducer through both entry points."""
    import subprocess
    target=get_target('STM32F401RC')
    source=config.write(WORK/'minimal'/(NAME+'.mpas'),"""program ParProbe;
var Results: array[0..1] of DWord;
begin
  DMA1_S7PAR := @I2C1_DR;
  Results[0]:=37;
  Results[1]:=$600D0099;
  while true do;
end.
""")
    project=config.write(source.with_suffix('.mppar'),
                         f'[DEVICE]\nName={target.name}\nClock=84000000\n[FILES]\nFile0={source.name}\nCount=1\n')
    result={'source':bits.digest(source)}
    for profile in ('debug','release'):
        api=WORK/'minimal-api'/profile
        cli=WORK/'minimal-cli'/profile
        meta=apc.build(source,[],api,profile,target=target.name,libraries=LIBS)
        debug=['-DBG'] if profile=='debug' else []
        args=[sys.executable,'-B',str(ROOT/'apc.py'),'mparm','--output',str(cli),
              '--library',LIBS[0],'--library',LIBS[1],'--','-MSF',*debug,'-p'+target.name,'-fo84',
              '-N'+str(project),'-SP'+str(source.parent),source.name]
        proc=subprocess.run(args,cwd=ROOT,capture_output=True,timeout=60)
        assert not proc.returncode,(proc.stdout,proc.stderr)
        driver=json.loads((cli/'build-result.json').read_bytes())
        assert driver['target']==target.name and driver['profile']==profile and driver['mparmInvocation']
        assert bits.digest(api/(NAME+'.disasm.txt'))==bits.digest(cli/(NAME+'.disasm.txt'))
        for out in (api,cli):
            assert bits.digest(out/(NAME+'.bin'))==meta['sha256']==driver['sha256']
            values,_=config.observe(out,target,events()[:2],image_name=NAME)
            assert values==[37]
            assert config.observe(out,target,events(7),image_name=NAME,halt=True) is None
        result[profile]=dict(bin=meta['sha256'],disassembly=bits.digest(api/(NAME+'.disasm.txt')),
                             flash=meta['flashBytes'],ram=meta['staticRamBytes'])
    return result


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    source=config.write(WORK/'inputs'/(NAME+'.mpas'),SRC)
    result=dict(hardwareTested=False,source=bits.digest(source),targets={},
                mmio={str(d):events(d) for d in (None,*STREAMS)},headers={s:audit(s) for s in ('c','e')})
    for cpu in ('STM32F401CC','STM32F401RC','STM32F401RE'):
        target=get_target(cpu)
        result['targets'][cpu]=dict(native=vendor(target,source),debug=image(target,source,'debug'),
                                    release=image(target,source,'release'))
    result['minimalRC']=minimal()
    if '--project' in sys.argv[1:]:
        with patch.object(bits,'WORK',WORK):
            result['projectDiagnostics']=bits.project()
    (WORK/'verified.json').write_bytes((json.dumps(result,indent=2)+'\n').encode())
    print('Verified',WORK/'verified.json')


if __name__=='__main__':
    main()

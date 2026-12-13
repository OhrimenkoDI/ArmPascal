"""F401 I2C1 TX binding. Model the bus and exercise argument checks at routine entry."""
from pathlib import Path
import sys, json, re
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests'),str(ROOT/'tmp/testdeps')]
import apc
import check_f401_i2c_bits as bits
import check_f401_i2c_dma_par as par
import compare_targets as native
import run_record_strings as records
import run_dma_config as config
from compat.targets import get_target
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_R1, UC_ARM_REG_R2

WORK=ROOT/'build/rc-1401'
LIBS=[*par.LIBS,'dma1-buffers-f401']
NAME='ByteProbe'
SRC="""program ByteProbe;
var Results: array[0..1] of DWord;
    Block: array[-1..10] of byte;
procedure Bind(tag:Word; payload:^Byte; lengthByte:Byte);
begin
  DMA1_S7PAR := @I2C1_DR;
  DMA1_S7M0AR := payload;
  DMA1_S7NDTR := lengthByte;
end;
begin
  Bind(16,@Block[-1],7);
  Results[0]:=37;
  Results[1]:=$600D0099;
  while true do;
end.
"""
CR=0x400260B8
TX=0x02000440


def audit(suffix):
    info=par.audit(suffix)
    text=(ROOT/'build/f401-irq-audit'/('stm32f401x'+suffix+'.h')).read_text('ascii')
    assert int(info['par'][7],16)==CR+8
    assert re.search(r'^#define DMA_SxNDT_Msk\s+\(0xFFFFUL << DMA_SxNDT_Pos\)',text,re.M)
    mask=0
    for field in 'CHSEL MBURST PBURST CT DBM PINCOS MSIZE PSIZE MINC PINC CIRC DIR PFCTRL EN'.split():
        key='DMA_SxCR_'+field
        pos=int(re.search(rf'^#define {key}_Pos\s+\((\d+)U\)',text,re.M)[1])
        size=int(re.search(rf'^#define {key}_Msk\s+\((0x[0-9A-F]+)UL << {key}_Pos\)',text,re.M)[1],16)
        mask |= size<<pos
    assert mask==0x0FECFFE1
    return dict(header=info['header'],mask=hex(mask),m0ar=hex(CR+12),ndtr=hex(CR+4))


def writes(address):
    return [('write',CR+8,4,0x40005410),('write',CR+12,4,address),('write',CR+4,4,7)]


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
    address,=[s['address'] for s in report['symbols'] if s['name'].lower()=='_block']
    assert observed==writes(address) and values==[37],observed
    return dict(bin=report['sha256'],compiler=report['inputHashes']['mPARM.exe'],observed=observed)


def image(target,source,profile):
    out=WORK/'matrix'/target.name/profile
    meta=apc.build(source,[],out,profile,target=target.name,libraries=LIBS)
    assert meta['sha256']==bits.digest(out/(NAME+'.bin'))
    path=out/(NAME+'.disasm.txt')
    code=path.read_text('ascii')
    for operation,opcode in [('STORE',r'str\s+r1, \[r0, #0\]'),('LOAD',r'ldr\s+r0, \[r0, #0\]')]:
        symbol=r'<MIKROCOMPAT_\$\$___APCVOLATILE'+operation+r'32[^>]+>'
        assert len(re.findall(r'\bbl\s+\w+\s+'+symbol,code))==3
        assert re.search(symbol+r':\n[^\n]*\b'+opcode,code)
    symbols={s[2]:int(s[0],16) for line in (out/(NAME+'.symbols.txt')).read_text().splitlines()
             if len(s:=line.split())==3}
    address=symbols['U_$P$BYTEPROBE_$$_BLOCK']
    entry=symbols['P$BYTEPROBE_$$_BIND$WORD$PBYTE$BYTE']
    assert target.ram_base<=address<=target.stack_top-12
    trace=[]
    for op in writes(address):
        trace.extend([('read',CR,4,TX),op])
    for extra in (0,0x3001E):
        ok=[(op,a,w,v|extra if op=='read' else v) for op,a,w,v in trace]
        result,_=config.observe(out,target,ok,image_name=NAME)
        assert result==[37]
    cases=0
    for bit in range(28):
        if not (1<<bit)&0x0FECFFE1:
            continue
        for offset in (0,2,4):
            bad=trace[:offset]+[('read',CR,4,TX^(1<<bit))]
            assert config.observe(out,target,bad,image_name=NAME,halt=True) is None
            cases+=1

    # Perturb one input after the caller sets it. No peripheral access is allowed.
    original=config.layout.Uc
    altered=[]
    def factory(*args):
        cpu=original(*args)
        start=cpu.emu_start
        def at_entry(uc,pc,width,user):
            assert (uc.reg_read(UC_ARM_REG_R1),uc.reg_read(UC_ARM_REG_R2))==(address,7)
            uc.reg_write(reg,value)
            altered.append(value)
        def run(*pos,**kw):
            cpu.hook_add(UC_HOOK_CODE,at_entry,begin=entry,end=entry)
            return start(*pos,**kw)
        cpu.emu_start=run
        return cpu
    for reg,values in ((UC_ARM_REG_R1,(address-1,address+1,0,target.stack_top)),(UC_ARM_REG_R2,(0,6,8,255))):
        for value in values:
            with patch.object(config.layout,'Uc',factory):
                assert config.observe(out,target,[],image_name=NAME,halt=True) is None
    assert len(altered)==8
    return dict(bin=meta['sha256'],compiler=meta['compilerSha256'],disassembly=bits.digest(path),
                flash=meta['flashBytes'],ram=meta['staticRamBytes'],trace=trace,
                accepted=2,rejectedCR=cases,rejectedArgs=len(altered))


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    source=config.write(WORK/'inputs2'/(NAME+'.mpas'),SRC)
    result=dict(hardwareTested=False,source=bits.digest(source),targets={},headers={s:audit(s) for s in ('c','e')})
    for cpu in ('STM32F401CC','STM32F401RC','STM32F401RE'):
        target=get_target(cpu)
        result['targets'][cpu]=dict(debug=image(target,source,'debug'),release=image(target,source,'release'),
                                    native=vendor(target,source))
    if '--project' in sys.argv[1:]:
        with patch.object(bits,'WORK',WORK):
            result['projectDiagnostics']=bits.project()
    (WORK/'verified.json').write_bytes((json.dumps(result,indent=2)+'\n').encode())
    print('Verified',WORK/'verified.json')


if __name__=='__main__':
    main()

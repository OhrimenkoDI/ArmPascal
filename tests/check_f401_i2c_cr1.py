"""F401 I2C1_CR1. Compare neutral ARM images and exercise rejected writes."""
from pathlib import Path
import sys, json, re, struct
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests'),str(ROOT/'tmp/testdeps')]
import apc
import check_f401_i2c_bits as bits
import compare_targets as native
import run_record_strings as records
import run_dma_config as config
from compat.targets import get_target
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_R0

WORK=ROOT/'build/rc-1421'
LIBS=['i2c1-f401']
NAME='ControlProbe'
SRC="""program ControlProbe;
var Results: array[0..3] of DWord;
    Raw: DWord;
procedure Configure(DataWord:DWord);
begin
  I2C1_CR1:=DataWord;
end;
begin
  Configure($401);
  Raw:=I2C1_CR1;
  Results[0]:=Raw;
  Raw:=I2C1_CR1;
  Results[1]:=Raw;
  i2c1_CR1:=0x01;
  Raw:=I2C1_CR1;
  Results[2]:=Raw;
  Results[3]:=$600D0099;
  while true do;
end.
"""
CR1=0x40005400
RAW=[0x401,0xBFFB,0x41]


def audit(suffix):
    info=bits.header_audit(suffix)
    text=(ROOT/'build/f401-irq-audit'/('stm32f401x'+suffix+'.h')).read_text('ascii')
    assert int(info['fields']['PE']['address'],16)==CR1
    fields={name:1<<int(pos) for name,pos in re.findall(r'^#define I2C_CR1_(\w+)_Pos\s+\((\d+)U\)',text,re.M)}
    assert len(fields)==len(set(fields.values()))==14 and sum(fields.values())==0xBFFB
    assert sum(fields[k] for k in ('PE','ACK','ENGC','NOSTRETCH'))==0x4C1
    assert sum(fields[k] for k in ('START','STOP','PEC'))==0x1300
    return dict(header=info['header'],fields=fields,register=hex(CR1))


def events(control=0x401):
    return [('read',CR1,4,0),('write',CR1,4,control),('read',CR1,4,RAW[0]),('read',CR1,4,RAW[1]),
            ('read',CR1,4,1),('write',CR1,4,1),('read',CR1,4,RAW[2])]


def vendor(target,source):
    with patch.object(native,'WORK',WORK/'mp'):
        compiler=native.prepare_native(target)
        out,report=native.build_native(compiler,target,source,[])
    observed=[]
    original=records.Uc
    def factory(*args):
        cpu=original(*args)
        reads=iter(RAW)
        def observe(uc,access,address,width,value,user):
            if access==UC_MEM_READ:
                value=next(reads)
                uc.mem_write(address,struct.pack('<I',value))
            observed.append(('read' if access==UC_MEM_READ else 'write',address,width,value))
        start=cpu.emu_start
        def run(*pos,**kw):
            cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,observe,begin=0x40000000,end=0x5fffffff)
            return start(*pos,**kw)
        cpu.emu_start=run
        return cpu
    with patch.object(records,'Uc',factory):
        values=records.native_values(out,report,target,compiler,NAME,3,config.MARKER)
    assert observed==[e for i,e in enumerate(events()) if i not in (0,4)] and values==RAW,(observed,values)
    return dict(bin=report['sha256'],compiler=report['inputHashes']['mPARM.exe'],observed=observed)


def image(target,source,profile):
    out=WORK/'matrix'/target.name/profile
    meta=apc.build(source,[],out,profile,target=target.name,libraries=LIBS)
    assert meta['sha256']==bits.digest(out/(NAME+'.bin'))
    path=out/(NAME+'.disasm.txt')
    code=path.read_text('ascii')
    for operation,count,opcode in [('STORE',1,r'str\s+r1, \[r0, #0\]'),('LOAD',4,r'ldr\s+r0, \[r0, #0\]')]:
        symbol=r'<MIKROCOMPAT_\$\$___APCVOLATILE'+operation+r'32[^>]+>'
        assert len(re.findall(r'\bbl\s+\w+\s+'+symbol,code))==count
        assert re.search(symbol+r':\n[^\n]*\b'+opcode,code)
    symbols={s[2]:int(s[0],16) for line in (out/(NAME+'.symbols.txt')).read_text().splitlines()
             if len(s:=line.split())==3}
    entry=symbols['P$CONTROLPROBE_$$_CONFIGURE$LONGWORD']
    original=config.layout.Uc
    altered=[]
    def factory(*args):
        cpu=original(*args)
        start=cpu.emu_start
        def at_entry(uc,pc,width,user):
            assert uc.reg_read(UC_ARM_REG_R0)==0x401
            uc.reg_write(UC_ARM_REG_R0,value)
            altered.append(value)
        def run(*pos,**kw):
            cpu.hook_add(UC_HOOK_CODE,at_entry,begin=entry,end=entry)
            return start(*pos,**kw)
        cpu.emu_start=run
        return cpu
    good=[(hi<<6)|lo for hi in range(4) for lo in (0,1,0x401)]
    bad=[1<<bit for bit in range(32) if bit not in (0,6,7)]+[0x720A6,0xFFFFFFFF,0x4C0]
    for value in good+bad:
        with patch.object(config.layout,'Uc',factory):
            if value in good:
                assert config.observe(out,target,events(value),image_name=NAME,result_count=3)[0]==RAW
            else:
                assert config.observe(out,target,[],image_name=NAME,result_count=3,halt=True) is None
    assert altered==good+bad
    for bit in (8,9,12):
        for index in (0,4):
            pending=events()[:index]+[('read',CR1,4,1<<bit)]
            assert config.observe(out,target,pending,image_name=NAME,result_count=3,halt=True) is None
    return dict(bin=meta['sha256'],compiler=meta['compilerSha256'],disassembly=bits.digest(path),
                flash=meta['flashBytes'],ram=meta['staticRamBytes'],accepted=len(good),
                rejected=len(bad),pendingStops=6)


def unit_probe():
    import subprocess
    target=get_target('STM32F401RC')
    unit=config.write(WORK/'units'/'PortAccess.mpas',"""unit PortAccess;
procedure Configure(DataWord:DWord);
implementation
procedure Configure(DataWord:DWord);
var CopyWord:DWord;
begin
  CopyWord:=DataWord;
  I2C1_CR1:=CopyWord;
end;
end.
""")
    text=SRC[:SRC.index('procedure Configure')]+SRC[SRC.index('begin\n  Configure'):]
    text=text.replace('program ControlProbe;', 'program ControlProbe;\nuses PortAccess;')
    source=config.write(WORK/'units'/(NAME+'.mpas'),text)
    project=config.write(WORK/'units'/(NAME+'.mppar'),
                         '[DEVICE]\nName=STM32F401RC\nClock=84000000\n[FILES]\n'
                         'File0=ControlProbe.mpas\nFile1=PortAccess.mpas\nCount=2\n')
    rows=dict(source=bits.digest(source),unit=bits.digest(unit))
    for profile in ('debug','release'):
        api=WORK/'unit-api'/profile
        cli=WORK/'unit-cli'/profile
        meta=apc.build(project,[],api,profile,libraries=LIBS)
        flag=['-DBG'] if profile=='debug' else []
        args=[sys.executable,'-B',str(ROOT/'apc.py'),'mparm','--output',str(cli),'--library',LIBS[0],
              '--','-MSF',*flag,'-pSTM32F401RC','-fo84','-N'+str(project),'-SP'+str(project.parent),source.name,unit.name]
        proc=subprocess.run(args,cwd=ROOT,capture_output=True,timeout=60)
        assert not proc.returncode,(proc.stdout,proc.stderr)
        driver=json.loads((cli/'build-result.json').read_bytes())
        assert driver['target']==target.name and driver['profile']==profile and driver['mparmInvocation']
        assert bits.digest(api/(NAME+'.disasm.txt'))==bits.digest(cli/(NAME+'.disasm.txt'))
        for out in (api,cli):
            assert bits.digest(out/(NAME+'.bin'))==meta['sha256']==driver['sha256']
            assert config.observe(out,target,events(),image_name=NAME,result_count=3)[0]==RAW
        rows[profile]=dict(bin=meta['sha256'],disassembly=bits.digest(api/(NAME+'.disasm.txt')),
                           flash=meta['flashBytes'],ram=meta['staticRamBytes'])
    return rows


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    source=config.write(WORK/'inputs'/(NAME+'.mpas'),SRC)
    result=dict(hardwareTested=False,source=bits.digest(source),targets={},
                headers={s:audit(s) for s in ('c','e')},trace=events(),expected=RAW)
    for cpu in ('STM32F401CC','STM32F401RC','STM32F401RE'):
        target=get_target(cpu)
        result['targets'][cpu]=dict(native=vendor(target,source),debug=image(target,source,'debug'),
                                    release=image(target,source,'release'))
    result['unitProbe']=unit_probe()
    import check_f401_dma1_ownership as binding
    with patch.object(binding,'WORK',WORK/'independent'):
        result['independent']=binding.independent()
    if '--project' in sys.argv[1:]:
        with patch.object(bits,'WORK',WORK):
            result['projectDiagnostics']=bits.project()
    (WORK/'verified.json').write_bytes((json.dumps(result,indent=2)+'\n').encode())
    print('Verified',WORK/'verified.json')


if __name__=='__main__':
    main()

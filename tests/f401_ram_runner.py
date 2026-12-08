"""Explicit F401 RAM-only build/run harness. Never programs Flash.

Software reset/halt, RAM load, debugger register setup and execution require
the user's authorization. The only persisted on-chip data remains original Flash.
"""
import hashlib,json,re,struct,subprocess
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
import apc
from compat import armbuild
from compat.targets import get_target

ROOT=apc.ROOT
SERIAL='37FF71064E573436A69C1B43'
def ram_target(name='STM32F401CC',code_bytes=0x8000):
    target=get_target(name)
    if name not in ('STM32F401CC','STM32F401RC') or not 0<code_bytes<target.ram_bytes:
        raise ValueError('RAM execution requires disjoint F401xC SRAM code and data regions')
    return replace(target,flash_base=target.ram_base,flash_bytes=code_bytes,
                   ram_base=target.ram_base+code_bytes,ram_bytes=target.ram_bytes-code_bytes,
                   ram_region='SRAM data, above SRAM code')


RAM_TARGET=ram_target()


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def ram_backend(backend, target=RAM_TARGET):
    original=backend.checked
    native=get_target(target.name)

    def relocate(text,region,old_base,old_size,base,size):
        pattern=rf'{region}\s*:\s*ORIGIN\s*=\s*0x0*{old_base:x},\s*LENGTH\s*=\s*0x0*{old_size:x}\b'
        text,count=re.subn(pattern,f'{region} : ORIGIN = {base:#010x}, LENGTH = {size:#010x}',text,flags=re.I)
        assert count==1,f'Unexpected {region} linker region'
        return text

    def checked(args,cwd,log=None):
        if '-Wp'+target.name not in args:return original(args,cwd,log)
        previous={p:p.stat().st_mtime_ns for p in Path(cwd).glob('link*.res')}
        result=original([*args,'-Cn'],cwd,log)
        links=[p for p in Path(cwd).glob('link*.res') if previous.get(p)!=p.stat().st_mtime_ns]
        assert len(links)==1,links
        link=links[0];text=link.read_text()
        text=relocate(text,'flash',native.flash_base,native.flash_bytes,target.flash_base,target.flash_bytes)
        text=relocate(text,'ram',native.ram_base,native.ram_bytes,target.ram_base,target.ram_bytes)
        link.write_text(text)
        name=next(str(a)[2:] for a in args if str(a).startswith('-o'))
        gnu=Path(backend.tools({'root':ROOT})['armGnuBin'])
        result+=original([gnu/'arm-none-eabi-ld.exe','--gc-sections','-T',link,'-o',Path(cwd)/(name+'.elf')],cwd,log)
        return result
    backend.checked=checked
    return backend


def build(main,units,out,profile,*,libraries=(),fixes=(),target_name='STM32F401CC',code_bytes=0x8000):
    target=ram_target(target_name,code_bytes)
    backend=ram_backend(apc.backend(),target)
    with patch.object(apc,'backend',lambda:backend),patch.object(armbuild,'get_target',lambda name:target if name==target_name else get_target(name)):
        result=apc.build(main,units,out,profile,target=target_name,libraries=libraries,fixes=fixes)
    image=Path(result['elf']).with_suffix('.bin')
    symbols={p[2]:int(p[0],16) for line in image.with_suffix('.symbols.txt').read_text().splitlines() if len(p:=line.split())==3}
    result['executionLocation']='SRAM only; linker region named flash is mapped to SRAM 0x20000000'
    result['loadAddress']=RAM_TARGET.flash_base
    return image,symbols,result


def tcl_path(path):
    value=str(Path(path).resolve()).replace('\\','/')
    assert not any(c in value for c in '{}\n\r')
    return '{'+value+'}'


def run(image,symbols,result_address,result_count,folder,*,flash_check=False,run_ms=100):
    image=Path(image).resolve();folder=Path(folder).resolve()
    assert image.is_relative_to(ROOT/'build') and folder.is_relative_to(ROOT/'build')
    data=image.read_bytes()
    assert 404<len(data)<0x8000
    sp,entry=struct.unpack_from('<II',data)
    assert sp==0x20010000 and entry&1 and 0x20000000<=entry-1<0x20000000+len(data)
    assert symbols['_bss_end']<=0x2000fc00
    assert 0x20008000<=result_address<result_address+result_count*4<=symbols['_bss_end']
    if not isinstance(run_ms,int) or not 1<=run_ms<=5000:raise ValueError('RAM run duration must be 1..5000 ms')
    folder.mkdir(parents=True,exist_ok=True)
    tools=apc.backend().tools({'root':ROOT},debug=True)
    result_file=folder/'results.bin';result_file.unlink(missing_ok=True)
    config=['gdb_port disabled','tcl_port disabled','telnet_port disabled',
        'set WORKAREASIZE 0','source [find interface/stlink-dap.cfg]',
        'transport select dapdirect_swd','adapter serial '+SERIAL,
        'source [find target/stm32f4x.cfg]','adapter speed 240',
        'reset_config none','cortex_m reset_config sysresetreq','init','halt',
        'set device_id [mrw 0xE0042000]',
        'if {($device_id & 0xFFF) != 0x423} {error "Wrong Device ID; RAM execution cancelled"}',
        'set flash_kb [mrh 0x1FFF7A22]',
        'if {$flash_kb != 256} {error "Wrong Flash size; RAM execution cancelled"}',
        'echo [format "APC_DEVICE_ID 0x%08x FLASH_KB %d" $device_id $flash_kb]',
        'mdw 0x1FFF7A10 3','reset halt']
    from f401_flash_runner import call
    def flash_snapshot(label):
        paths=[]
        for index in (1,2):
            path=folder/f'{label}-{index}.bin';path.unlink(missing_ok=True)
            call(folder,f'{label}-{index}','-halt','-u','0x08000000',0x40000,path)
            assert path.stat().st_size==0x40000
            paths.append(path)
        assert paths[0].read_bytes()==paths[1].read_bytes(),'Repeated Flash reads disagree'
        return sha(paths[0])
    before=flash_snapshot('cube-flash-before') if flash_check else None
    config += ['load_image '+tcl_path(image)+' 0x20000000 bin',
        'verify_image '+tcl_path(image)+' 0x20000000 bin',
        'reg msp 0x20010000','reg psp 0x2000f000','reg control 0',
        'reg xpsr 0x01000000','reg primask 1','reg basepri 0','reg faultmask 0',
        f'resume 0x{entry&~1:08x}',f'sleep {run_ms}','halt',
        'dump_image '+tcl_path(result_file)+f' 0x{result_address:08x} {result_count*4}',
        'reg pc','reg xpsr','mdw 0xE000ED28 6']

    config.append('shutdown')
    script=folder/'run-ram.cfg';script.write_text('\n'.join(config)+'\n')
    # No flash erase/write/program command exists in this runner.
    args=[tools['openocd'],'-s',tools['openocdScripts'],'-f',str(script)]
    proc=subprocess.run(args,cwd=folder,capture_output=True,timeout=45)
    text=(proc.stdout+proc.stderr).decode('utf-8',errors='replace')
    (folder/'openocd.log').write_text(text,encoding='utf-8')
    if proc.returncode or not result_file.exists():raise RuntimeError(text[-7000:])
    repeated=folder/'cube-results.bin';repeated.unlink(missing_ok=True)
    call(folder,'cube-results','-halt','-u',hex(result_address),result_count*4,repeated)
    assert repeated.read_bytes()==result_file.read_bytes(),'OpenOCD/CubeProgrammer result reads disagree'
    actual=list(struct.unpack('<'+str(result_count)+'I',result_file.read_bytes()))
    metadata={'probeSerial':SERIAL,'loadAddress':0x20000000,'entry':entry,
        'imageSha256':sha(image),'resultSha256':sha(result_file),'openocdSha256':sha(tools['openocd']),
        'logSha256':sha(folder/'openocd.log'),'scriptSha256':sha(script),
        'resultReadbackCrossToolMatched':True,
        'runMode':f'RAM-only load, software reset/halt, {run_ms} ms run, halted for readout',
        'flashWritten':False,'hardwareTested':True}
    if flash_check:
        after=flash_snapshot('cube-flash-after')
        assert before==after,'Flash readback changed unexpectedly'
        metadata['flashReadback']={'reader':'CubeProgrammer; two matching reads per snapshot','bytes':0x40000,'beforeSha256':before,'afterSha256':after,'unchanged':True}
    return actual,metadata

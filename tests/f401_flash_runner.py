"""Opt-in Flash runner for the explicitly authorized physical STM32F401 only."""
import re, struct, subprocess, time
from pathlib import Path
from f401_ram_runner import ROOT, SERIAL, sha

SWD_KHZ = 100
CUBE=Path(r'C:\Program Files\STMicroelectronics\STM32Cube\STM32CubeProgrammer\bin\STM32_Programmer_CLI.exe')


def identity(text):
    device=re.search(r'0xE0042000\s*:\s*([0-9A-Fa-f]{8})',text,re.I)
    size=re.search(r'0x1FFF7A22\s*:\s*([0-9A-Fa-f]{4})',text,re.I)
    if not device or not size:raise RuntimeError('Missing raw device identity; programming refused')
    device=int(device[1],16);size=int(size[1],16)
    if device&0xfff!=0x423 or size!=256:raise RuntimeError(f'Unexpected target {device:#x}, {size} KiB; programming refused')
    return {'deviceIdRegister':device,'flashKiB':size,'package':'not determined'}


def validate(image,symbols,address,count):
    image=Path(image).resolve()
    if not image.is_relative_to(ROOT/'build'):raise ValueError('Only local build images are allowed')
    data=image.read_bytes()
    if not 404<len(data)<=0x40000:raise ValueError('Image exceeds F401xC Flash or lacks vectors')
    sp,entry=struct.unpack_from('<II',data)
    if sp!=0x20010000 or not entry&1 or not 0x08000000<=entry-1<0x08000000+len(data):
        raise ValueError('Image must have the F401xC Flash vector table')
    if not 0<count or not 0x20000000<=address<address+count*4<=symbols['_bss_end']<=0x2000fc00:
        raise ValueError('Results or static data overlap the SRAM stack guard')
    return data


def call(folder,label,*args):
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    argv=[str(CUBE),'-c','port=SWD','sn='+SERIAL,'mode=HOTPLUG',f'freq={SWD_KHZ}',*map(str,args)]
    proc=subprocess.run(argv,capture_output=True,timeout=60)
    text=(proc.stdout+proc.stderr).decode('utf-8',errors='replace')
    (folder/(label+'.log')).write_text(text,encoding='utf-8')
    if proc.returncode or re.search(r'\bError\s*:',text,re.I):raise RuntimeError(text[-5000:])
    return text


def read_stable(folder,label,address,size,expected=None):
    """Require two consecutive matching reads; preserve all attempts, at most four."""
    previous=None;history=[]
    for index in range(1,5):
        dest=folder/f'{label}-{index}.bin';dest.unlink(missing_ok=True)
        call(folder,f'{label}-{index}','-halt','-u',hex(address),size,dest)
        data=dest.read_bytes()
        good=len(data)==size and (expected is None or data==expected)
        history.append({'file':dest.name,'sha256':__import__('hashlib').sha256(data).hexdigest(),
                        'bytes':len(data),'matchesExpected':data==expected if expected is not None else None})
        if good and data==previous:return data,history
        previous=data if good else None
    raise RuntimeError(f'{label}: no two consecutive consistent reads in four attempts; execution/result acceptance refused')


def run(image,symbols,address,count,folder):
    folder=Path(folder).resolve();image=Path(image).resolve()
    if not folder.is_relative_to(ROOT/'build'):raise ValueError('Logs must remain in build/')
    data=validate(image,symbols,address,count)
    ident=identity(call(folder,'identity','-r32','0xE0042000',4,'-r16','0x1FFF7A22',2))
    # Only the sectors occupied by this reviewed test image are programmed.
    programmed=call(folder,'program','-halt','-d',image,'0x08000000','-v')
    if not re.search(r'(verification.*success|verified successfully)',programmed,re.I):
        raise RuntimeError('No explicit successful verification in CubeProgrammer output')
    readback,program_reads=read_stable(folder,'program-readback',0x08000000,len(data),data)
    # Poison completion before reset so stale SRAM from an earlier run cannot pass.
    call(folder,'start','-w32',hex(address+(count-1)*4),'0','-rst','-run')
    time.sleep(0.1)
    readings,result_reads=read_stable(folder,'results',address,count*4)
    faults,fault_reads=read_stable(folder,'faults',0xE000ED28,24)
    call(folder,'core-registers','-coreReg','PC','MSP','XPSR')
    regs=struct.unpack('<6I',faults)
    if regs[0] or regs[1]:raise RuntimeError(f'CFSR/HFSR set: {regs[:2]}')
    actual=list(struct.unpack('<'+str(count)+'I',readings))
    metadata={'probeSerial':SERIAL,'identity':ident,'hardwareTested':True,'flashWritten':True,
        'imageSha256':sha(image),'imageBytes':len(data),'loadAddress':0x08000000,
        'programReadbackSha256':program_reads[-1]['sha256'],'resultSha256':result_reads[-1]['sha256'],
        'readbackAttempts':{'program':program_reads,'results':result_reads,'faults':fault_reads},
        'resultReadbackRepeated':True,'completionPoisonedBeforeReset':True,
        'cubeProgrammerSha256':sha(CUBE),'cfsr':regs[0],'hfsr':regs[1],
        'runMode':'Flash program/verify/readback; reset/run; halt and two matching result reads',
        'logs':{p.name:sha(p) for p in sorted(folder.glob('*.log'))}}
    return actual,metadata

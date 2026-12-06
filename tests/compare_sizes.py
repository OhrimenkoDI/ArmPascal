"""Rebuild identical probes and compare actual programmed images (not ELF/HEX).

No flashing; installed MikroE tools and legacy fixtures are copied to build/.
Run from the ArmPascal repository with the same dependencies as run_strings.py.
"""
from pathlib import Path
import hashlib
import json
import re
import shutil
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT/'tmp/testdeps'))
import apc
from run_strings import execute
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_ARM_REG_PC

IDE = Path(r'C:\Users\Public\Documents\Mikroelektronika\mikroPascal PRO for ARM')
WORK = ROOT/'build/size-comparison'
LIBRARIES = ['__Lib_Math.emcl', '__Lib_MathDouble.emcl', '__Lib_Delays.emcl',
             '__Lib_System_G0xx.emcl', '__Lib_GPIO_G0xx_Defs.emcl',
             '__Lib_GPIO_G0xx.emcl', '__Lib_Conversions.emcl']


def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare_native():
    local = WORK/'compiler'
    for subdir in ['Defs', 'Uses/ST M0']: (local/subdir).mkdir(parents=True, exist_ok=True)
    for item in [IDE/'mPARM.exe', *IDE.glob('*.dll')]: shutil.copy2(item, local/item.name)
    for item in (IDE/'Uses/ST M0').iterdir():
        if item.is_file(): shutil.copy2(item, local/'Uses/ST M0'/item.name)
    for suffix in ['.mlk', '.mpas']:
        name = 'STM32G030F6_Experimental'+suffix
        shutil.copy2(IDE/'Defs'/name, local/'Defs'/name)
    return local


def emulate_native(out, name, count, marker):
    listing = (out/(name+'.lst')).read_text(encoding='cp1251')
    image = (out/(name+'.bin')).read_bytes()
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    for base, size in [(0x08000000, 0x10000), (0x20000000, 0x2000),
                       (0x40000000, 0x30000), (0x50000000, 0x10000), (0xE000E000, 0x2000)]:
        cpu.mem_map(base, size)
    cpu.mem_write(0x08000000, image)
    sp, reset = struct.unpack('<II', image[:8])
    cpu.reg_write(UC_ARM_REG_SP, sp)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    done = []
    if count:
        address = int(re.search(r'^(0x[\dA-Fa-f]+)\s+\[\d+\]\s+_Results\b', listing, re.M)[1],16)
        def hook(uc, access, addr, size, value, user):
            if addr == address+count*4 and value == marker:
                done.append(True); uc.emu_stop()
        cpu.hook_add(UC_HOOK_MEM_WRITE, hook)
    cpu.emu_start(reset, 0, count=500000 if count else 10000)
    if count:
        assert done, name+' did not complete'
        return list(struct.unpack('<'+str(count)+'I', cpu.mem_read(address,count*4)))
    assert 0x08000000 <= cpu.reg_read(UC_ARM_REG_PC) < 0x08000000+len(image)
    return []


def build_native(compiler, source, units, count, marker):
    name = source.stem
    out = WORK/name/'mikroPascal'; out.mkdir(parents=True, exist_ok=True)
    for item in [source, *units]: shutil.copy2(item,out/item.name)
    project = out/(name+'.mppar')
    project.write_bytes(('[DEVICE]\r\nName=STM32G030F6_Experimental\r\nClock=16000000\r\n'
                        '[FILES]\r\nCount=1\r\nFile0='+source.name+'\r\n').encode())
    for suffix in ['bin','hex','lst']: (out/(name+'.'+suffix)).unlink(missing_ok=True)
    args = [str(compiler/'mPARM.exe'),'-RA','-MSF','-DBG','-LHF','-BIN',
            '-pSTM32G030F6_Experimental','-fo16','-N'+str(project)]
    args += ['-SP'+str(p)+'\\' for p in [compiler/'Defs',compiler/'Uses/ST M0',out]]
    args += LIBRARIES+[source.name]
    result = subprocess.run(args,cwd=out,capture_output=True,timeout=90)
    log = (result.stdout+result.stderr).decode('cp1251',errors='replace').replace('\x00','')
    (out/'compiler.log').write_text(log,encoding='utf-8')
    if result.returncode or 'Project Linked Successfully' not in log: raise RuntimeError(log[-8000:])
    ram = int(re.search(r'Static RAM \(bytes\):\s*(\d+)',log)[1])
    rom = int(re.search(r'Used ROM \(bytes\):\s*(\d+)',log)[1])
    listing = (out/(name+'.lst')).read_text(encoding='cp1251')
    symbols = [{'address':int(a,16),'bytes':int(size),'name':symbol}
               for a,size,symbol in re.findall(r'^(0x[\dA-Fa-f]+)\s+\[(\d+)\]\s+(\S+)',listing,re.M)]
    image = out/(name+'.bin')
    return {'flashBinBytes':image.stat().st_size, 'romReportedBytes':rom,
            'staticRamReportedBytes':ram,'sha256':sha(image),'symbols':symbols,
            'values':emulate_native(out,name,count,marker)}


def build_fpc(source,units,profile,count,marker):
    name=source.stem;out=WORK/name/profile
    built=apc.build(source,units,out,profile)
    gnu=Path(apc.backend().tools({'root':ROOT})['armGnuBin'])
    def run(tool,*args):
        return subprocess.run([str(gnu/(tool+'.exe')),*map(str,args)],capture_output=True,text=True,check=True).stdout
    elf=out/(name+'.elf')
    sections=run('arm-none-eabi-size','-A',elf)
    nm=run('arm-none-eabi-nm','-S','--size-sort',elf)
    (out/'section-sizes.txt').write_text(sections)
    (out/'symbol-sizes.txt').write_text(nm)
    symbols=[{'address':int(p[0],16),'bytes':int(p[1],16),'section':p[2],'name':p[3]}
             for line in nm.splitlines() if len(p:=line.split())==4 and p[2].lower() in ('t','r','d','b')]
    values=execute(out,name,count,marker)[0] if count else []
    return {'flashBinBytes':built['flashBytes'],'staticRamAllocatedBytes':built['staticRamBytes'],
            'rtlProfile':built.get('rtlProfile','full'), 'rtlFingerprint':built.get('rtlFingerprint'),
            'sha256':built['sha256'],'sections':sections,'symbols':symbols,'values':values}


def main():
    compiler=prepare_native()
    report={'status':'running','sourceCommit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
            'metric':'BIN bytes including vectors, code, constants, initial data and padding; excludes DWARF',
            'mikroPascalFlags':'-RA -MSF -DBG -LHF -BIN -pSTM32G030F6_Experimental -fo16',
            'fpcProfiles':{'debug':'-O- -CX -XX -g -gw2','release':'-O2 -CX -XX -g -gw2'},
            'compilerSha256':{'mikroPascal':sha(compiler/'mPARM.exe'),
                              'armPascal':sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe')},
            'hardwareTested':False,'programs':{}}
    cases=[('EmptyBaseline',[],0,0),('StringProbe',[],34,0x600D0003),
           ('LegacyCrcProbe',[ROOT/'tests/fixtures/legacy/uCRC32.mpas'],38,0x600D0004),
           ('TypeProbe',[],55,0x600D0002)]
    try:
        for name,units,count,marker in cases:
            source=ROOT/'tests/fixtures'/(name+'.mpas')
            row={'sourceSha256':sha(source),'unitSha256':{u.name:sha(u) for u in units}}
            row['mikroPascal']=build_native(compiler,source,units,count,marker)
            for profile in ['debug','release']:
                row[profile]=build_fpc(source,units,profile,count,marker)
                differences=[i for i,(a,b) in enumerate(zip(row['mikroPascal']['values'],row[profile]['values'])) if a!=b]
                assert differences==([41,54] if name=='TypeProbe' else []),(name,differences)
                assert len(row['mikroPascal']['values']) == len(row[profile]['values']) == count
                if name == 'TypeProbe':
                    assert row['mikroPascal']['values'][41] == 0xFFFFFFFD and row[profile]['values'][41] == 0
                    assert row['mikroPascal']['values'][54] == 0 and row[profile]['values'][54] == 0x12345678
                row[profile]['differenceIndices']=differences
                row[profile]['ratioToMikroPascal']=round(row[profile]['flashBinBytes']/row['mikroPascal']['flashBinBytes'],3)
            report['programs'][name]=row
            print(name,{key:row[key]['flashBinBytes'] for key in ['mikroPascal','debug','release']})
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:
        (ROOT/'reports/code-size-comparison.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())


if __name__=='__main__':main()

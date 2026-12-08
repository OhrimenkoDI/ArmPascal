"""Same integer kernels, native MikroE vs ARM Pascal, across actual CPU profiles."""
import hashlib
import json
from pathlib import Path
import random
import re
import shutil
import struct
import subprocess
import xml.etree.ElementTree as ET

import compare_sizes as sizes
import compare_speed as speed
from emulator_version import engine_info
import apc
from compat.targets import TARGETS
from unicorn.arm_const import UC_CPU_ARM_CORTEX_M0, UC_CPU_ARM_CORTEX_M3, UC_CPU_ARM_CORTEX_M4, UC_CPU_ARM_CORTEX_M7

ROOT=sizes.ROOT
WORK=ROOT/'build/target-comparison'
MARKER=speed.MARKER


def native_config(target):
    if target.cpu=='cortex-m0plus':
        return 'STM32G030F6_Experimental','ST M0',sizes.LIBRARIES
    if target.name == 'STM32F103RB':
        return 'STM32F103RB', 'ST M3', [
            '__Lib_Math.emcl', '__Lib_MathDouble.emcl', '__Lib_Delays.emcl',
            '__Lib_System_101_102_103.emcl', '__Lib_GPIO_32F10x_Defs.emcl',
            '__Lib_GPIO_32F10x.emcl', '__Lib_Conversions.emcl',
        ]
    if target.name in ('STM32F405RG', 'STM32F407VG'):
        return target.name, 'ST M4', [
            '__Lib_Math.emcl', '__Lib_MathDouble.emcl', '__Lib_Delays.emcl',
            '__Lib_System_4XX.emcl', '__Lib_GPIO_32F4xx_Defs.emcl',
            '__Lib_GPIO_32F4xx.emcl', '__Lib_Conversions.emcl',
        ]
    family='4XX' if target.cpu=='cortex-m4' else ('F7xx' if 'F767' in target.name else 'H7xx')
    gpio='32F401x' if target.cpu=='cortex-m4' else ('32F76x_77x' if 'F767' in target.name else '32H7xx')
    driver='32F4x1' if target.cpu=='cortex-m4' else ('32F7xx' if 'F767' in target.name else '32H7xx')
    return target.name,('ST M4' if target.cpu=='cortex-m4' else 'ST M7'),[
        '__Lib_Math.emcl','__Lib_MathDouble.emcl','__Lib_Delays.emcl',
        '__Lib_System_'+family+'.emcl','__Lib_GPIO_'+gpio+'_Defs.emcl',
        '__Lib_GPIO_'+driver+'.emcl','__Lib_Conversions.emcl']


def prepare_native(target):
    device,folder,libs=native_config(target)
    local=WORK/'compiler'
    for path in [local/'Defs',local/'Uses'/folder]:path.mkdir(parents=True,exist_ok=True)
    for item in [sizes.IDE/'mPARM.exe',*sizes.IDE.glob('*.dll')]:shutil.copy2(item,local/item.name)
    for item in (sizes.IDE/'Uses'/folder).iterdir():
        if item.is_file():shutil.copy2(item,local/'Uses'/folder/item.name)
    for ext in ['.mlk','.mpas']:
        shutil.copy2(sizes.IDE/'Defs'/(device+ext),local/'Defs'/(device+ext))
    return local


def machine(target, compiler=None):
    model={'cortex-m0plus':UC_CPU_ARM_CORTEX_M0,'cortex-m3':UC_CPU_ARM_CORTEX_M3,
           'cortex-m4':UC_CPU_ARM_CORTEX_M4,'cortex-m7':UC_CPU_ARM_CORTEX_M7}[target.cpu]
    flash_base=target.flash_base;flash_size=target.flash_bytes
    ram=[(target.ram_base,target.ram_bytes)]
    if compiler:
        device,_,_=native_config(target)
        tree=ET.parse(compiler/'Defs'/(device+'.mlk')).getroot()
        def region(node):
            low=int(node.findtext('MIN_ADDR'),0);high=int(node.findtext('MAX_ADDR'),0)
            return low,high-low+1
        flash_base,flash_size=region(tree.find('ROM'))
        ram=[region(tree.find('RAM'))]+[region(r) for r in tree.findall('REGIONS/RRAM')]
    return {'cpuModel':model,'flashBase':flash_base,'ramRegions':ram,
            'regions':[(flash_base,flash_size),*ram,(0x40000000,0x30000),
                       (0x50000000,0x10000),(0x58000000,0x30000),(0xE000E000,0x2000)]}


def build_native(compiler,target,source,units,*,options=(),libraries=()):
    name=source.stem
    device,folder,libs=native_config(target)
    libs = [*libs, *libraries]
    out=WORK/target.name/'mikroPascal';out.mkdir(parents=True,exist_ok=True)
    for p in [source,*units]:shutil.copy2(p,out/p.name)
    project=out/(name+'.mppar')
    project.write_bytes(('[DEVICE]\r\nName='+device+'\r\nClock=16000000\r\n'
                         '[FILES]\r\nCount=1\r\nFile0='+source.name+'\r\n').encode())
    for ext in ['bin','hex','lst']:(out/(name+'.'+ext)).unlink(missing_ok=True)
    args=[str(compiler/'mPARM.exe'),'-RA','-MSF','-DBG','-LHF','-BIN','-p'+device,'-fo16','-N'+str(project)]
    args+=list(options)
    args+=['-SP'+str(p)+'\\' for p in [compiler/'Defs',compiler/'Uses'/folder,out]]
    args+=libs+[p.name for p in units if p.suffix.lower()=='.pld']+[source.name]
    run=subprocess.run(args,cwd=out,capture_output=True,timeout=90)
    log=(run.stdout+run.stderr).decode('cp1251',errors='replace').replace('\x00','')
    (out/'compiler.log').write_text(log,encoding='utf-8')
    if run.returncode or 'Project Linked Successfully' not in log:raise RuntimeError(log[-8000:])
    listing=(out/(name+'.lst')).read_text(encoding='cp1251')
    symbols=[{'address':int(a,16),'bytes':int(n),'name':s}
             for a,n,s in re.findall(r'^(0x[\dA-Fa-f]+)\s+\[(\d+)\]\s+(\S+)',listing,re.M)]
    image=out/(name+'.bin')
    return out,{'flashBinBytes':image.stat().st_size,'sha256':sizes.sha(image),
                'staticRamBytes':int(re.search(r'Static RAM \(bytes\):\s*(\d+)',log)[1]),
                'romReportedBytes':int(re.search(r'Used ROM \(bytes\):\s*(\d+)',log)[1]),
                'symbols':symbols,'command':args,
                'inputHashes':{str(p.relative_to(compiler)):sizes.sha(p) for p in
                    [compiler/'mPARM.exe',compiler/'Defs'/(device+'.mlk'),compiler/'Defs'/(device+'.mpas'),
                     *[compiler/'Uses'/folder/lib for lib in libs]]}}


def main():
    source=ROOT/'tests/fixtures/SpeedProbe.mpas';units=[ROOT/'tests/fixtures/legacy/uCRC32.mpas']
    rng=random.Random(20261206)
    datasets=[('zero',bytes(256),[0]*256),('ones',bytes([255])*256,[0xffffffff]*256),
              ('mixed',bytes(range(256)),[rng.getrandbits(32) for _ in range(256)])]
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'metric':'executed instructions and data accesses, NOT cycles or time',
            'scope':'identical integer CRC and hex kernels; startup excluded from counters',
            'limitations':['Native and FPC use their own default RAM regions; no latency model',
                          'No floating point performance or ABI equivalence claim',
                          'Not a measurement of complete legacy applications'],
            'profiles':{'mikroPascal':'-RA -MSF -DBG -LHF -BIN -fo16; target-specific stock libraries',
                        'debug':'FPC -O- -CX -XX -CfSOFT','release':'FPC -O2 -CX -XX -CfSOFT'},
            'sourceCommit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
            'sourceSha256':sizes.sha(source),'unitSha256':sizes.sha(units[0]),
            'measurementScriptsSha256':{p.name:sizes.sha(p) for p in
                                       [Path(__file__),ROOT/'tests/compare_speed.py']},
            'fpcSha256':sizes.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
            'datasets':{label:{'bytesSha256':hashlib.sha256(data).hexdigest(),
                               'wordsSha256':hashlib.sha256(struct.pack('<256I',*words)).hexdigest()}
                        for label,data,words in datasets},'targets':{}}
    try:
        for target in TARGETS.values():
            compiler=prepare_native(target)
            out,built=build_native(compiler,target,source,units)
            native_machine=machine(target,compiler)
            row={'target':target.report(),'nativeMemory':native_machine,'builds':{}}
            report['targets'][target.name]=row
            builds={'mikroPascal':(out,built,native_machine)}
            for profile in ['debug','release']:
                out=WORK/target.name/profile
                b=apc.build(source,units,out,profile,target=target.name)
                builds[profile]=(out,{'flashBinBytes':b['flashBytes'],'staticRamBytes':b['staticRamBytes'],
                                      'sha256':b['sha256'],'symbols':[]},machine(target))
            for profile,(out,built,model) in builds.items():
                item={k:v for k,v in built.items() if k!='symbols'};item['datasets']={}
                row['builds'][profile]=item
                for label,data,words in datasets:
                    item['datasets'][label]=speed.measure(out,built,profile=='mikroPascal',data,words,machine=model)
                print(target.name,profile,built['flashBinBytes'],
                      {k:c['instructions'] for k,c in item['datasets']['mixed']['counters'].items()},flush=True)
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:
        (ROOT/'reports/target-comparison.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()

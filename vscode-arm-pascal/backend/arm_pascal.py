"""Local Windows STM32G030 build/debug backend. No shell command interpolation."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import re
import runpy
import struct
import subprocess
import sys
from contextlib import contextmanager

PLUGINS = Path(r'C:\ST\STM32CubeIDE_2.1.0\STM32CubeIDE\plugins')
RESOURCES = Path(__file__).resolve().parents[1]/'resources'

@contextmanager
def project_lock(output):
    import msvcrt
    output.mkdir(parents=True,exist_ok=True)
    with (output/'.build.lock').open('a+b') as handle:
        if handle.tell()==0: handle.write(b'0'); handle.flush()
        handle.seek(0)
        try: msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
        except OSError as e: raise RuntimeError('Another build or flash is active for this project.') from e
        try: yield
        finally:
            handle.seek(0); msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1)

def load_project(filename):
    file=Path(filename).resolve()
    cfg=json.loads(file.read_text(encoding='utf-8-sig'))
    if cfg.get('version') != 1 or cfg.get('target') != 'STM32G030F6':
        raise ValueError('This version supports project version 1 / STM32G030F6 only.')
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*',cfg.get('name','')):
        raise ValueError('Project name must be an ASCII Pascal identifier.')
    cfg['root']=file.parent
    for key in ('source','output','compiler','rtl','board'):
        cfg[key]=(file.parent/cfg[key]).resolve()
    cfg['unitPaths']=[(file.parent/p).resolve() for p in cfg.get('unitPaths',[])]
    # Build outputs may be removed/replaced; keep them inside the project.
    cfg['output'].relative_to(file.parent)
    if cfg['output']==file.parent or cfg['source'].is_relative_to(cfg['output']):
        raise ValueError('Output must be a separate subdirectory, not the source directory.')
    return cfg

def tools(cfg, debug=False):
    overrides=cfg.get('tools',{})
    def find(key,pattern):
        if overrides.get(key):
            return str((cfg['root']/overrides[key]).resolve())
        found=sorted(PLUGINS.glob(pattern))
        if not found: raise ValueError(f'Tool {key} not found; configure tools.{key} in arm-pascal.json')
        return str(found[-1])
    result={'armGnuBin':find('armGnuBin','*externaltools.gnu-tools-for-stm32.*/tools/bin')}
    if debug:
        result['openocd']=find('openocd','*externaltools.openocd.win32*/tools/bin/openocd.exe')
        result['openocdScripts']=find('openocdScripts','*mcu.debug.openocd_*/resources/openocd/st_scripts')
    return result

def checked(args,cwd,log=None):
    p=subprocess.run([str(x) for x in args],cwd=cwd,capture_output=True,text=True,
                     encoding='utf-8',errors='replace',timeout=120)
    output=p.stdout+p.stderr
    if log:
        with log.open('a',encoding='utf-8') as f: f.write(output)
    if p.returncode: raise RuntimeError(output or f'Command exited {p.returncode}')
    return output

def normalize_errors(output,cfg):
    paths=[cfg['source'].parent,cfg['board'],*cfg['unitPaths']]
    def replace(m):
        original=Path(m[1])
        if original.is_absolute(): return m[0]
        for directory in paths:
            path=directory/original
            if path.exists(): return str(path)+m[2]
        return m[0]
    return re.sub(r'^([^\r\n(]+)(\(\d+,\d+\))',replace,output,flags=re.M)


def clear_statistics(output):
    for suffix in ('json','md'):
        (output/f'build-statistics.{suffix}').unlink(missing_ok=True)


def publish_statistics(cfg, report, *, sfr=(), source_location=None):
    out = Path(cfg['output'])
    gnu = Path(tools(cfg)['armGnuBin'])
    metric = runpy.run_path(str(Path(__file__).with_name('build_statistics.py')))

    def run(name, *args):
        return checked([gnu/f'arm-none-eabi-{name}.exe',*args],out)

    try:
        result = metric['extract'](report,run,sfr=sfr,source_location=source_location)
        (out/'build-statistics.md').write_text(metric['markdown'](result),encoding='utf-8')
        (out/'build-statistics.json').write_text(json.dumps(result,ensure_ascii=False)+'\n',encoding='utf-8')
    except (OSError, RuntimeError, ValueError) as error:
        clear_statistics(out)
        print(f'STAT001: {error}',file=sys.stderr)
        return
    report['statistics'] = {'json':'build-statistics.json','markdown':'build-statistics.md'}
    print(f"Build statistics: {out/'build-statistics.md'}")

def build(cfg,profile):
    out=cfg['output']; out.mkdir(parents=True,exist_ok=True)
    marker=out/'build-result.json'
    marker.unlink(missing_ok=True)
    clear_statistics(out)
    log=out/'build.log'; log.write_text('',encoding='utf-8')
    name=cfg['name']; bin_dir=Path(tools(cfg)['armGnuBin'])
    # A unit or failed build must never reuse a previous executable image.
    for suffix in ('.elf','.hex','.bin'):
        (out/(name+suffix)).unlink(missing_ok=True)
    def run(args):
        try: result=checked(args,out,log)
        except RuntimeError as e: raise RuntimeError(normalize_errors(str(e),cfg)) from e
        print(normalize_errors(result,cfg),end='',flush=True)
    run([bin_dir/'arm-none-eabi-as.exe','-mcpu=cortex-m0plus','-mthumb','-o',out/'startup.o',cfg['board']/'startup.s'])
    flags=[cfg['compiler'],'-n','-Tembedded','-CpARMV6M','-O-' if profile=='debug' else '-O2',
           '-CX','-XX','-g','-gw2','-FD'+str(bin_dir),'-XParm-none-eabi-',
           '-Fu'+str(cfg['rtl']),'-Fu'+str(out),'-Fo'+str(out),'-FU'+str(out),'-FE'+str(out)]
    flags+=['-Fu'+str(p) for p in [cfg['source'].parent,*cfg['unitPaths']]]
    run(flags+['-B','-Ur',cfg['board']/'stm32g030.pp'])
    run(flags+['-B','-WpSTM32G030F6','-o'+name,cfg['source']])
    for fmt,ext in [('binary','bin'),('ihex','hex')]:
        run([bin_dir/'arm-none-eabi-objcopy.exe','-O',fmt,name+'.elf',name+'.'+ext])
    nm=checked([bin_dir/'arm-none-eabi-nm.exe','-n',name+'.elf'],out)
    symbols={p[2]:int(p[0],16) for line in nm.splitlines() if len(p:=line.split())==3}
    (out/(name+'.symbols.txt')).write_text(nm)
    (out/(name+'.disasm.txt')).write_text(checked([bin_dir/'arm-none-eabi-objdump.exe','-d',name+'.elf'],out))
    data=(out/(name+'.bin')).read_bytes()
    if not 192<len(data)<=32768: raise ValueError('Flash image exceeds 32 KB or is empty.')
    vectors=struct.unpack('<48I',data[:192])
    if vectors[0]!=0x20002000 or vectors[1]!=(symbols['_START']|1):
        raise ValueError('Invalid reset vector or stack.')
    if any(v and (not v&1 or not 0x08000000<=v-1<0x08000000+len(data)) for v in vectors[1:]):
        raise ValueError('Invalid exception vector.')
    if not 0x20000000<=symbols['_bss_end']<=0x20001C00:
        raise ValueError('Less than 1 KB RAM remains for stack.')
    report={'profile':profile,'elf':str(out/(name+'.elf')),'flashBytes':len(data),
            'staticRamBytes':symbols['_bss_end']-0x20000000,
            'sha256':hashlib.sha256(data).hexdigest(),'status':'passed'}
    if not cfg.get('deferStatistics'):
        publish_statistics(cfg,report)
    marker.write_text(json.dumps(report,indent=2)+'\n')
    print(f"BUILD OK: {name}; Flash {report['flashBytes']}/32768; RAM {report['staticRamBytes']}/8192; {profile}")
    return report

def debug_config(cfg):
    found=tools(cfg,True); opts=cfg.get('debug',{})
    serial=opts.get('serial','')
    if serial and not re.fullmatch(r'[A-Za-z0-9]+',serial):
        raise ValueError('Invalid ST-Link serial.')
    commands=['set CONNECT_UNDER_RESET '+('1' if opts.get('connectUnderReset',True) else '0')]
    if serial: commands+=['adapter serial '+serial]
    return {'type':'cortex-debug','request':'launch','name':'ARM Pascal: STM32G030',
            'cwd':str(cfg['root']),'executable':str(cfg['output']/(cfg['name']+'.elf')),
            'servertype':'openocd','serverpath':found['openocd'],
            'gdbPath':str(Path(found['armGnuBin'])/'arm-none-eabi-gdb.exe'),
            'armToolchainPath':found['armGnuBin'],
            'configFiles':[str(RESOURCES/'stm32g030.cfg')],
            'searchDir':[found['openocdScripts']], 'openOCDPreConfigLaunchCommands':commands,
            'runToEntryPoint':opts.get('entryPoint','PASCALMAIN'),
            'showDevDebugOutput':'none','preLaunchTask':'ARM Pascal: Build',
            'overrideLaunchCommands':['monitor reset halt','load','compare-sections','monitor reset halt']}

def flash(cfg,profile):
    build(cfg,profile) # Always rebuild, so failed/stale images cannot be flashed.
    conf=debug_config(cfg)
    elf=conf['executable'].replace('\\','/')
    if any(c in elf for c in '{}\n\r'): raise ValueError('Unsupported braces/newline in ELF path.')
    args=[conf['serverpath'],'-s',conf['searchDir'][0]]
    for command in conf['openOCDPreConfigLaunchCommands']: args+=['-c',command]
    args+=['-f',conf['configFiles'][0],'-c','init; reset halt; arm_pascal_check_target',
           '-c','program {'+elf+'} verify reset exit']
    print(checked(args,cfg['root'],cfg['output']/'flash.log'))

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['build','flash','debug-config','doctor'])
    parser.add_argument('--project',required=True)
    parser.add_argument('--profile',choices=['debug','release'],default='debug')
    args=parser.parse_args()
    try:
        cfg=load_project(args.project)
        if args.action in ('build','flash'):
            with project_lock(cfg['output']):
                if args.action=='build': build(cfg,args.profile)
                else: flash(cfg,args.profile)
        elif args.action=='debug-config': print(json.dumps(debug_config(cfg)))
        else:
            found=tools(cfg,True)
            for key in ('source','compiler','rtl','board'):
                if not cfg[key].exists(): raise ValueError(f'Missing {key}: {cfg[key]}')
            print(json.dumps(found,indent=2))
    except Exception as e:
        print(str(e),file=sys.stderr)
        return 1
    return 0

if __name__=='__main__': sys.exit(main())

"""Rebuild local FPC sources and embedded RTL, without changing installed IDEs."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
from build_demo import ROOT, PLUGINS, gnu_bin

def main():
    subprocess.run([sys.executable, str(ROOT/'patch_g030.py')], check=True)
    subprocess.run([sys.executable, str(ROOT/'patch_record_extract.py')], check=True)
    subprocess.run([sys.executable, str(ROOT/'patch_thumb_stack.py')], check=True)
    subprocess.run([sys.executable, str(ROOT/'patch_thumb_fpu.py')], check=True)
    subprocess.run([sys.executable, str(ROOT/'patch_thumb_mod.py')], check=True)
    subprocess.run([sys.executable, str(ROOT/'patch_embedded_eabi.py')], check=True)
    make_dir = Path(os.environ['FPC_MAKE_BIN']) if 'FPC_MAKE_BIN' in os.environ else sorted(
        PLUGINS.glob('*externaltools.make.win32*/tools/bin'))[-1]
    helpers = ROOT/'host-tools'
    helpers.mkdir(exist_ok=True)
    for app in ('pwd','cp','mv','rm','mkdir','echo','date','install','diff','cmp'):
        shutil.copy2(make_dir/'busybox.exe', helpers/(app+'.exe'))
    env = dict(os.environ, PATH=os.pathsep.join(map(str,[helpers,make_dir,gnu_bin()]))+
               os.pathsep+os.environ['PATH'])
    source = ROOT/'source'
    compiler = source/'compiler'
    make = make_dir/'make.exe'
    def run(args, cwd, log):
        with (ROOT/log).open('w',encoding='utf-8') as f:
            subprocess.run([str(x) for x in args],cwd=cwd,env=env,stdout=f,
                           stderr=subprocess.STDOUT,check=True)
    if not (compiler/'ppc.exe').exists():
        run([make,'compiler_cycle','FPC='+str(ROOT/'bootstrap/ppc386.exe').replace('\\','/'),
             'CPU_TARGET=arm','OS_TARGET=embedded','SUBARCH=armv6m','CROSSINSTALL=1'],
            source,'compiler-build.log')
    # Release PPUs may hide source edits even with -B: compile into an empty folder.
    with tempfile.TemporaryDirectory(prefix='host-build-',dir=ROOT) as fresh:
        run([compiler/'ppc.exe','-O2','-n','-Fuarm','-Fusystems',
             '-Fu'+str(source/'rtl/units/i386-win32'),'-Fiarm','-FE.',
             '-FU'+fresh,'-dRELEASE','-darm','-dGDB','-dBROWSERLOG',
             '-oppcrossarm.exe','pp.pas'],compiler,'compiler-patch-build.log')
    targets = subprocess.check_output([str(compiler/'ppcrossarm.exe'),'-iu'],text=True)
    assert all(name in targets for name in ['STM32G030F6','STM32F405RG','STM32F767ZI','STM32H743VI','STM32H723ZG'])
    opts=['FPC='+str(compiler/'ppcrossarm.exe').replace('\\','/'),
          'CPU_TARGET=arm','OS_TARGET=embedded','SUBARCH=armv6m',
          'BINUTILSPREFIX=arm-none-eabi-',
          'CROSSBINDIR='+str(gnu_bin()).replace('\\','/'),'OPT=-O2 -CX']
    # Upstream clean is confined to the selected ARM embedded RTL build outputs.
    run([make,'-C','rtl','clean',*opts],source,'rtl-clean.log')
    run([make,'-C','rtl','all',*opts],source,'rtl-build.log')
    patch=subprocess.check_output(['git','diff','--','compiler/arm/cpuinfo.pas',
        'compiler/systems/t_embed.pas','compiler/hlcgobj.pas','compiler/arm/aoptcpu.pas','compiler/arm/cpupi.pas',
        'compiler/arm/cgcpu.pas','compiler/arm/cpupara.pas','compiler/arm/narmcon.pas','compiler/arm/narmcnv.pas',
        'compiler/arm/narmmat.pas','compiler/options.pas'],cwd=source)
    (ROOT/'fpc-3.2.2-g030.patch').write_bytes(patch)
    print('FPC ARM compiler and ARMv6-M embedded RTL rebuilt successfully.')

if __name__ == '__main__':
    main()

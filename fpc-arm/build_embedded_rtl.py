"""Build or verify isolated compact ARM EABI units for build_embedded_eabi.py."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import zipfile


BUILDER = Path(__file__).resolve().with_name('build_embedded_eabi.py')
tools = runpy.run_path(str(BUILDER))
ROOT = tools['ROOT']
sha, require, export = tools['sha'], tools['require'], tools['export']
REVISION = '92ad43b13a7539197e21b4188e6ed1e721749ea8'
OUT = ROOT/'build/abi-stage-1132'
ARTIFACTS = tuple(unit+ext for unit in ('system','objpas','heapmgr') for ext in ('.o','.ppu'))


# Previously published D195 bundles predate the optional linker patch.
D195_COMPILER_BUILDER = 'caa2e0896776d544e33b873a4eb29a7278aee958d1b5c1605047b4b014c41f35'
D195_RTL_BUILDER = '41825d7e8026666bdd5cd6b34e19487635acc59cc20d9d42987aacd8168785c3'


LINK_COMPILER_BUILDER = 'f3aded1d6e43aaefcf1fa02342fc608b85236a95917f64dac753f40d6536ddf0'
LINK_RTL_BUILDER = 'fc507b5558d9b5cf3edfab295695b1a9097b6002ea36c1c1ee4612232c033662'
# Historical verifier revisions that actually supported each compiler builder.
PREVIOUS_RTL = {
    D195_COMPILER_BUILDER: (D195_RTL_BUILDER, LINK_RTL_BUILDER),
    LINK_COMPILER_BUILDER: (LINK_RTL_BUILDER,),
}


def compiler_info(exe):
    manifest = json.loads(exe.with_name('build.json').read_bytes())
    require(isinstance(manifest,dict) and manifest.get('projectCommit')==tools['REVISION'] and
            manifest.get('builderSha256') in (sha(BUILDER), *PREVIOUS_RTL),
            'Incompatible compiler build.json')
    require(manifest.get('compilerSha256')==sha(exe), 'Compiler SHA-256 mismatch')
    return manifest


def gnu_tools(folder):
    if folder:
        result = Path(folder).resolve()
    else:
        matches = sorted(tools['PLUGINS'].glob('*externaltools.gnu-tools-for-stm32.*/tools/bin'))
        require(matches, 'Use --gnu-bin to select GNU ARM binutils')
        result = matches[-1]
    require((result/'arm-none-eabi-as.exe').is_file(), 'Missing ARM assembler in '+str(result))
    return result


def metadata(args,work):
    info = compiler_info(args.compiler)
    export(ROOT,REVISION,['compat/targets.py','compat/rtl.py','upstream.lock.json',*tools['PATCHES']],work)
    pinned = json.loads((work/'upstream.lock.json').read_bytes())['fpc']['commit']
    expected = {name:sha(work/name) for name in tools['PATCHES']}
    expected[tools['FRAME_PATCH']] = tools['FRAME_SHA256']
    if 'objcopyPaths' in info:
        require(info['objcopyPaths'] is True and info['builderSha256']!=D195_COMPILER_BUILDER,
                'Incompatible objcopy paths selection')
        expected[tools['OBJCOPY_PATCH']] = tools['OBJCOPY_SHA256']
    if 'thumbBareArgs' in info:
        require(info['thumbBareArgs'] is True and info['builderSha256']==sha(BUILDER),
                'Incompatible Thumb frameless selection')
        for category in ('BARE', 'WIDTH'):
            expected[tools[category+'_PATCH']] = tools[category+'_SHA256']
    require(info.get('sourceCommit')==pinned and info.get('patchSha256')==expected,
            'Compiler source or patch mismatch')
    targets = runpy.run_path(str(work/'compat/targets.py'))
    target = targets['get_target'](args.target)
    fpu = targets['select_fpu'](target,args.fpu,[])
    gnu = gnu_tools(args.gnu_bin)
    inputs = dict(architecture=target.arch,fpu=fpu,abiFlag='-CaEABI',compilerSha256=sha(args.compiler),
                  assemblerSha256=sha(gnu/'arm-none-eabi-as.exe'),sourceCommit=pinned,
                  projectCommit=REVISION,builderSha256=sha(Path(__file__)))
    accepted = PREVIOUS_RTL.get(info['builderSha256'], ())
    if args.verify and accepted:
        # Only the historical pairs are interchangeable. Recompute the full
        # fingerprint and still verify the arguments and all six artifacts.
        previous = json.loads((args.verify/'rtl-result.json').read_bytes())
        if isinstance(previous,dict) and isinstance(previous.get('inputs'),dict) and (
                previous['inputs'].get('builderSha256') in accepted):
            inputs['builderSha256'] = previous['inputs']['builderSha256']
    fingerprint = hashlib.sha256(json.dumps(inputs,sort_keys=True).encode()).hexdigest()
    return inputs,fingerprint,gnu


def flags(inputs,gnu,out):
    return ['-Tembedded','-Cp'+inputs['architecture'],'-Cf'+inputs['fpu'],inputs['abiFlag'],
            '-FD'+str(gnu),'-XParm-none-eabi-','-Fu'+str(out)]


def config(inputs,gnu,out):
    # FPC needs the target before reading response files (notably for -Wp).
    return (json.dumps(['-n',*flags(inputs,gnu,out)],indent=2)+'\n').encode('ascii')


def verify(out,inputs,fingerprint,gnu):
    data = json.loads((out/'rtl-result.json').read_bytes())
    require(isinstance(data,dict) and data.get('status')=='passed' and data.get('inputs')==inputs
            and data.get('fingerprint')==fingerprint, 'RTL compiler, ABI, architecture or FPU mismatch')
    require((out/'compiler-args.json').read_bytes()==config(inputs,gnu,out), 'Modified or relocated compiler-args.json')
    require(data.get('artifacts')=={name:sha(out/name) for name in ARTIFACTS},'RTL artifact SHA-256 mismatch')
    # This directory is passed as -Fu. A leftover project unit can silently
    # satisfy a uses clause even when all six runtime files have valid hashes.
    extra = sorted(p.name for p in out.iterdir()
                   if p.suffix.lower() in {'.pp', '.pas', '.p', '.ppu', '.o', '.a'}
                   and p.name.lower() not in ARTIFACTS)
    require(not extra, 'Unexpected compiler input in RTL directory: '+', '.join(extra))
    return out


def build(args):
    OUT.mkdir(parents=True,exist_ok=True)
    if args.verify:
        with tempfile.TemporaryDirectory(dir=OUT) as scratch:
            return verify(args.verify.resolve(),*metadata(args,Path(scratch)))
    work = Path(tempfile.mkdtemp(prefix='runtime-',dir=OUT))
    inputs,fingerprint,gnu = metadata(args,work)
    export(args.source_repo.resolve(),inputs['sourceCommit'],
           ['rtl/inc','rtl/arm','rtl/embedded','rtl/objpas/objpas.pp'],work/'source')
    src = work/'source/rtl'
    includes = [src/name for name in ('inc','arm','embedded','objpas')]
    if inputs['fpu']=='FPV4_S16':
        overlay = work/'fpv4'
        overlay.mkdir()
        helpers = runpy.run_path(str(work/'compat/rtl.py'))
        startup = helpers['fpv4_thumb2']((src/'arm/thumb2.inc').read_bytes())
        (overlay/'thumb2.inc').write_bytes(helpers['fpv4_square'](startup))
        includes.insert(0,overlay)
    out = work/'units'
    out.mkdir()
    common = [str(args.compiler),'-n',*flags(inputs,gnu,out),'-O2','-CX','-Ur','-Xr','-darm',
              '-FU'+str(out),'-FE'+str(out),*['-Fi'+str(p) for p in includes]]
    commands = []
    units = [('embedded/system.pp',['-Us','-Sg','@'+str(src/'embedded/system.cfg'),'-SfNORESOURCES']),
             ('objpas/objpas.pp',[]),('embedded/heapmgr.pp',[])]
    for unit,options in units:
        command = [*common,*options,str(src/unit)]
        commands.append(command)
        log = work/(Path(unit).stem+'.log')
        with log.open('wb') as stream:
            result = subprocess.run(command,cwd=out,stdout=stream,stderr=subprocess.STDOUT,timeout=120)
        require(not result.returncode, f'Compilation failed, see {log}')
    require(sha(args.compiler)==inputs['compilerSha256'] and
            sha(gnu/'arm-none-eabi-as.exe')==inputs['assemblerSha256'],'Tool changed during RTL build')
    report = dict(status='passed',inputs=inputs,fingerprint=fingerprint,commands=commands,
                  disabledFeatures=['RESOURCES'],artifacts={name:sha(out/name) for name in ARTIFACTS})
    (out/'compiler-args.json').write_bytes(config(inputs,gnu,out))
    (out/'rtl-result.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())
    return verify(out,inputs,fingerprint,gnu)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler',required=True,type=Path,help='ppcrossarm.exe paired with build.json')
    parser.add_argument('--target',required=True,help='target name, e.g. STM32F401CC')
    parser.add_argument('--fpu',choices=['auto','hardware','soft'],default='auto')
    parser.add_argument('--source-repo',type=Path,default=ROOT/'fpc-arm/source')
    parser.add_argument('--gnu-bin',default=os.getenv('ARM_GNU_BIN'))
    parser.add_argument('--verify',type=Path,help='validate an existing units directory without rebuilding')
    args = parser.parse_args()
    args.compiler = args.compiler.resolve()
    try:
        out = build(args)
    except (OSError,ValueError,subprocess.SubprocessError,zipfile.BadZipFile) as exc:
        parser.exit(1,f'RTL failed: {exc}\n')
    print(out)


if __name__ == '__main__':
    main()

"""Build the pinned ARM cross compiler in a fresh directory, without installation."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT/'build/abi-stage-1122'
REVISION = '2b91202ed863bced5791aae4d53d1f4abfdace93'
BOOTSTRAP_SHA256 = '46dc7b82b7618272538501d4c9f78b481bf3aea51f650a3e07ff977d6f1d9090'
PLUGINS = Path(r'C:\ST\STM32CubeIDE_2.1.0\STM32CubeIDE\plugins')
PATCHES = ('fpc-arm/fpc-3.2.2-g030.patch','fpc-arm/embedded-abi-compat.patch')


FRAME_PATCH = 'fpc-arm/embedded-thumb-frame.patch'
FRAME_SHA256 = '545148c2526cefe72c00927449268de5c17cdb8d38d1f15c306d4cdfdc6a1a61'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def export(repo, revision, names, dest):
    """Read immutable Git objects only. Never copy the developer's source tree."""
    archive = subprocess.check_output(['git','--no-replace-objects','-C',repo,'archive',
                                       '--format=zip',revision,*names])
    with zipfile.ZipFile(io.BytesIO(archive)) as files:
        for name in files.namelist():
            require((dest/name).resolve().is_relative_to(dest), f'Invalid archive path: {name}')
        files.extractall(dest)


OBJCOPY_PATCH = 'fpc-arm/embedded-objcopy-paths.patch'
OBJCOPY_SHA256 = '22089483c52ce04469851de0722adec650ca0b6ca9bf2cb1a18bfbf85e34f8d1'


WIDTH_PATCH = 'fpc-arm/embedded-thumb-sp-width.patch'
WIDTH_SHA256 = '2ddeeae662b28b185c462c2f908bb44892127b26d4924ee066935cd8792dbc52'
BARE_PATCH = 'fpc-arm/embedded-thumb-bare-args.patch'
BARE_SHA256 = '6793be33a222a0864e80f66a67b58136a47a6a8ec9fd2ef0e513032f70d80528'


def prepare(work, repo, *, objcopy_paths=False, thumb_bare_args=False):
    export(ROOT, REVISION, ['upstream.lock.json',*PATCHES], work)
    lock = json.loads((work/'upstream.lock.json').read_bytes())['fpc']
    require(lock['version']=='3.2.2' and lock['patch']==PATCHES[0], 'Unexpected FPC lock')
    source = work/'source'
    export(repo,lock['commit'],['Makefile','Makefile.fpc','compiler','rtl','fpmake.pp',
                               'fpmake_add1.inc','fpmake_proc1.inc'],source)
    inputs = {}
    env = dict(os.environ,GIT_CEILING_DIRECTORIES=str(work))
    # Pin this additional delta separately from the original base revision.
    frame = (ROOT/FRAME_PATCH).read_bytes().replace(b'\r\n',b'\n')
    require(hashlib.sha256(frame).hexdigest()==FRAME_SHA256, 'Unexpected Thumb frame patch')
    (work/FRAME_PATCH).write_bytes(frame)
    patches = (*PATCHES, FRAME_PATCH)
    for enabled,path,digest,label in (
            (objcopy_paths, OBJCOPY_PATCH, OBJCOPY_SHA256, 'objcopy paths'),
            (thumb_bare_args, BARE_PATCH, BARE_SHA256, 'Thumb frameless arguments'),
            (thumb_bare_args, WIDTH_PATCH, WIDTH_SHA256, 'Thumb stack transfer width')):
        if enabled:
            delta = (ROOT/path).read_bytes().replace(b'\r\n',b'\n')
            require(hashlib.sha256(delta).hexdigest()==digest, f'Unexpected {label} patch')
            (work/path).write_bytes(delta)
            patches += (path,)
    for name in patches:
        path = work/name
        raw = path.read_bytes().replace(b'\r\n',b'\n')
        inputs[name] = hashlib.sha256(raw).hexdigest()
        paths = re.findall(rb'(?m)^\+\+\+ b/(compiler/[^\n]+)$',raw)
        require(paths, f'No compiler paths in {name}')
        before = {}
        for rel in paths:
            unit = source/rel.decode('ascii')
            require(unit.resolve().is_relative_to(source/'compiler'), f'Invalid path: {unit}')
            unit.write_bytes(unit.read_bytes().replace(b'\r\n',b'\n'))
            before[unit] = sha(unit)
        for args in (['--check'],[]):
            subprocess.run(['git','apply','--no-index',*args,'-'],input=raw,check=True,cwd=source,env=env)
        require(all(sha(unit)!=old for unit,old in before.items()), f'Incomplete patch: {name}')
    return dict(projectCommit=REVISION,sourceCommit=lock['commit'],patchSha256=inputs)


def tools(explicit):
    if explicit:
        folder = Path(explicit).resolve()
    else:
        matches = sorted(PLUGINS.glob('*externaltools.make.win32*/tools/bin'))
        require(matches, 'Specify --make-bin with make.exe and busybox.exe')
        folder = matches[-1]
    for name in ('make.exe','busybox.exe'):
        require((folder/name).is_file(), f'Missing {folder/name}')
    return folder


def build(repo, bootstrap, make_bin, *, objcopy_paths=False, thumb_bare_args=False):
    require(sha(bootstrap)==BOOTSTRAP_SHA256, 'Unexpected bootstrap SHA-256 (need i386 Win32 FPC 3.2.2)')
    folder = tools(make_bin)
    require(not any(c.isspace() for c in str(OUT)+str(folder)), 'FPC Make requires paths without spaces')
    OUT.mkdir(parents=True,exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix='compiler-',dir=OUT))
    print(f'Build directory: {work}',file=sys.stderr,flush=True)
    boot = work/'ppc386.exe'
    shutil.copyfile(bootstrap,boot)
    require(sha(boot)==BOOTSTRAP_SHA256, 'Copied bootstrap SHA-256 mismatch')
    info = prepare(work,repo,objcopy_paths=objcopy_paths,thumb_bare_args=thumb_bare_args)
    if thumb_bare_args:
        info['thumbBareArgs'] = True
    if objcopy_paths:
        info['objcopyPaths'] = True
    source = work/'source'
    helpers = work/'host-tools'
    helpers.mkdir()
    for name in ('pwd','cp','mv','rm','mkdir','echo','date','install','diff','cmp'):
        shutil.copyfile(folder/'busybox.exe', helpers/(name+'.exe'))
    env = dict(os.environ,PATH=os.pathsep.join((str(helpers),str(folder),os.environ['PATH'])))
    for key in ('MAKEFLAGS','MFLAGS','MAKEFILES','FPC','PP','FPCDIR','FPCOPT','OPT'):
        env.pop(key,None)

    def run(command, cwd, name):
        log = work/(name+'.log')
        with log.open('wb') as stream:
            result = subprocess.run(command,cwd=cwd,env=env,stdout=stream,stderr=subprocess.STDOUT)
        require(result.returncode==0, f'{name} failed ({result.returncode}), see {log}')

    run([folder/'make.exe','compiler_cycle','FPC='+boot.as_posix(),'CPU_TARGET=arm',
         'OS_TARGET=embedded','SUBARCH=armv6m','CROSSINSTALL=1'],source,'bootstrap')
    compiler = source/'compiler'
    units = work/'units'
    units.mkdir()
    run([compiler/'ppc.exe','-O2','-n','-Fuarm','-Fusystems','-Fu'+str(source/'rtl/units/i386-win32'),
         '-Fiarm','-FE.','-FU'+str(units),'-dRELEASE','-darm','-dGDB','-dBROWSERLOG',
         '-oppcrossarm.exe','pp.pas'],compiler,'cross')
    exe = compiler/'ppcrossarm.exe'

    def query(flag):
        return subprocess.check_output([exe,'-n','-Tembedded','-CaEABI',flag],cwd=compiler,text=True).strip()

    require([query(flag) for flag in ('-iV','-iTP','-iTO')]==['3.2.2','arm','embedded'],
            'Unexpected compiler target or version')
    require({'STM32G030F6','STM32F405RG','STM32F767ZI','STM32H743VI','STM32H723ZG'} <= set(query('-iu').split()),
            'Missing embedded CPU targets')
    info.update(bootstrapSha256=sha(boot),makeSha256=sha(folder/'make.exe'),
                busyboxSha256=sha(folder/'busybox.exe'),hostSha256=sha(compiler/'ppc.exe'),
                builderSha256=sha(Path(__file__)),compilerSha256=sha(exe))
    output = work/'bin'
    output.mkdir()
    artifact = output/exe.name
    shutil.copyfile(exe,artifact)
    require(sha(artifact)==info['compilerSha256'], 'Output SHA-256 mismatch')
    (output/'build.json').write_bytes((json.dumps(info,indent=2)+'\n').encode())
    print('SHA-256: '+info['compilerSha256'],file=sys.stderr)
    return artifact


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-repo',type=Path,default=ROOT/'fpc-arm/source',help='local FPC Git repository')
    parser.add_argument('--bootstrap',type=Path,default=ROOT/'fpc-arm/bootstrap/ppc386.exe',
                        help='unpacked Win32 ppc386.exe 3.2.2')
    parser.add_argument('--make-bin',default=os.getenv('FPC_MAKE_BIN'),help='directory with make.exe and busybox.exe')
    parser.add_argument('--objcopy-paths', action='store_true',
                        help='Quote absolute image paths for embedded objcopy (experimental)')
    parser.add_argument('--thumb-bare-args', action='store_true',
                        help='Address Thumb nostackframe parameters through entry SP (experimental)')
    args = parser.parse_args()
    try:
        artifact = build(args.source_repo.resolve(),args.bootstrap.resolve(),args.make_bin,
                         objcopy_paths=args.objcopy_paths,thumb_bare_args=args.thumb_bare_args)
    except (OSError,ValueError,subprocess.CalledProcessError,zipfile.BadZipFile) as exc:
        parser.exit(1,f'Build failed: {exc}\n')
    print(artifact)


if __name__ == '__main__':
    main()

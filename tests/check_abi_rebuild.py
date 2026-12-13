"""Reproduce the ARM FPC build from Git objects, without installing any binaries."""
from pathlib import Path
import subprocess, io, zipfile, shutil, hashlib, json
import runpy, os, sys

root = Path(__file__).resolve().parents[1]
work = root/'build/abi-stage-1102'
if __name__ == '__main__':
    import tempfile
    if not __debug__ or sys.argv[1:] not in ([],['--overlay']):
        raise SystemExit('python -B tests/check_abi_rebuild.py [--overlay]')
    work.mkdir(parents=True,exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix='repeat-',dir=work))
    print(work,flush=True)
dest = work/'head'
head = 'e962ba4db8a2b0a1c0fe5d3d2d7ed0096584a621'
vendor = 'fpc-arm/source'
arm = dest/'fpc-arm'
source = dest/vendor
compiler = source/'compiler'
scripts = ('patch_g030.py','patch_record_extract.py','patch_thumb_stack.py','patch_thumb_fpu.py','patch_thumb_mod.py')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def export(repo, target, commit, names):
    cmd=['git','-c','safe.directory='+repo.as_posix(),'-C',str(repo),'archive','--format=zip',commit,*names]
    data=subprocess.check_output(cmd)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for member in archive.namelist():
            assert (target/member).resolve().is_relative_to(target)
        archive.extractall(target)
        print(commit,len(archive.namelist()))

def prepare():
    dest.mkdir(parents=True,exist_ok=False)
    export(root,dest,head,['apc.py','compat','upstream.lock.json','vscode-arm-pascal/backend',
        'tests/compare_targets.py','tests/compare_speed.py','tests/compare_sizes.py','tests/run_strings.py',
        'tests/emulator_version.py','tests/check_abi_record_spill.py','tests/check_abi_gcc_calls.py',
        *['fpc-arm/'+n for n in (*scripts,'build_demo.py','rebuild_toolchain.py','fpc-3.2.2-g030.patch')]])
    pinned=json.loads((dest/'upstream.lock.json').read_bytes())['fpc']['commit']
    export(root/vendor,source,pinned,['Makefile','Makefile.fpc','compiler','rtl','fpmake.pp','fpmake_add1.inc','fpmake_proc1.inc'])
    shutil.copytree(root/'tmp/testdeps/unicorn',dest/'tmp/testdeps/unicorn',ignore=shutil.ignore_patterns('__pycache__'))
    (arm/'bootstrap').mkdir()
    shutil.copyfile(root/'fpc-arm/bootstrap/ppc386.exe',arm/'bootstrap/ppc386.exe')
    assert sha(arm/'bootstrap/ppc386.exe')=='46dc7b82b7618272538501d4c9f78b481bf3aea51f650a3e07ff977d6f1d9090'
    for name in scripts:
        subprocess.run([sys.executable,'-B',arm/name],cwd=arm,check=True)


def rebuild(bootstrap,stage):
    tools = runpy.run_path(str(arm/'build_demo.py'))
    gnu = tools['gnu_bin']()
    make_dir = Path(os.environ['FPC_MAKE_BIN']) if 'FPC_MAKE_BIN' in os.environ else sorted(
        tools['PLUGINS'].glob('*externaltools.make.win32*/tools/bin'))[-1]
    helpers = arm/'host-tools'
    helpers.mkdir(exist_ok=True)
    for app in ('pwd','cp','mv','rm','mkdir','echo','date','install','diff','cmp'):
        shutil.copy2(make_dir/'busybox.exe', helpers/(app+'.exe'))
    env = dict(os.environ, PATH=os.pathsep.join(map(str,[helpers,make_dir,gnu]))+os.pathsep+os.environ['PATH'])
    def run(args,cwd,log):
        with (work/log).open('w',encoding='utf-8') as f:
            subprocess.run([str(x) for x in args],cwd=cwd,env=env,stdout=f,
                           stderr=subprocess.STDOUT,check=True)
    if bootstrap:
        run([make_dir/'make.exe','compiler_cycle','FPC='+(arm/'bootstrap/ppc386.exe').as_posix(),
             'CPU_TARGET=arm','OS_TARGET=embedded','SUBARCH=armv6m','CROSSINSTALL=1'],
            source,'compiler-build.log')
    fresh=work/('units-'+stage)
    fresh.mkdir()
    run([compiler/'ppc.exe','-O2','-n','-Fuarm','-Fusystems',
         '-Fu'+str(source/'rtl/units/i386-win32'),'-Fiarm','-FE.',
         '-FU'+str(fresh),'-dRELEASE','-darm','-dGDB','-dBROWSERLOG',
         '-oppcrossarm.exe','pp.pas'],compiler,'compiler-'+stage+'.log')
    shutil.copyfile(compiler/'ppcrossarm.exe',work/(stage+'.exe'))
    print(stage,sha(compiler/'ppcrossarm.exe'),flush=True)



def validate():
    import re
    patch = (arm/'fpc-3.2.2-g030.patch').read_bytes().replace(b'\r\n',b'\n')
    puts = {}
    for name,want in re.findall(rb'diff --git a/(.+?) b/.*?\nindex [0-9a-f]+\.\.([0-9a-f]+)',patch):
        path = source/name.decode()
        raw = path.read_bytes().replace(b'\r\n',b'\n')
        blob = hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()
        assert blob.startswith(want.decode()),(name,blob,want)
        puts[name.decode()]=sha(path)
    assert len(puts)==10
    return puts


def probe(stage):
    # Load all build tools and the linked neutral GCC test from the Git export.
    sys.path[:0] = [str(dest/'tests')]
    import check_abi_gcc_calls as calls
    assert calls.ROOT == dest and calls.spill.COMPILER == compiler/'ppcrossarm.exe'
    output = dest/'build'/('calls-'+stage)
    observed = calls.observe

    def audit(out,target,mode,caller,callee):
        try:
            return dict(observed(out,target,mode,caller,callee),strictFailure=False)
        except AssertionError:
            if stage!='base' or mode!='eabi' or caller!='PascalCaller':
                raise
            # Re-observe the same linked EABI image and count any ABI violations.
            # The diagnostic mode omits only the last SP/store width assertions.
            row = observed(out,target,'diagnostic',caller,callee)
            assert any(row['unextended']) or row['spMod8']!=[0]
            return dict(row,strictFailure=True)

    from unittest.mock import patch
    with patch.object(calls,'WORK',output), patch.object(calls,'observe',audit):
        calls.build()


def overlay():
    script = arm/'patch_embedded_eabi.py'
    shutil.copyfile(root/'fpc-arm'/script.name,script)
    assert sha(script)=='bf38cf86f20ae4194441fc498a670f66f4e8a0f4774699140e4d14d38f993ef9'
    subprocess.run([sys.executable,'-B',script],cwd=arm,check=True)
    rebuild(False,'eabi')
    probe('eabi')



def results(stage):
    raw = subprocess.check_output(['git','-c','safe.directory='+root.as_posix(),'-C',root,
                                   'show',head+':reports/abi-gcc-calls-20261213.json'])
    reference = json.loads(raw)
    actual = json.loads((dest/'build'/('calls-'+stage)/'verified.json').read_bytes())
    for key in ('gccSha256','engineSha256','samples'):
        assert actual[key]==reference[key]
    assert len(actual['rows'])==16
    tests = []
    for row,ref in zip(actual['rows'],reference['rows'],strict=True):
        assert all(row[k]==ref[k] for k in ('target','profile','abi'))
        pas,c = row['directions']
        mismatch = stage=='base' and row['abi']=='eabi'
        assert pas['strictFailure']==mismatch and not c['strictFailure']
        assert pas['calls']==c['calls']==64
        differences = sorted(k for k in ref['hashes'] if row['hashes'][k]!=ref['hashes'][k])
        equal = [a['trace']==b['trace'] for a,b in zip(row['directions'],ref['directions'],strict=True)]
        if mismatch:
            assert differences==['PascalPair.o','pair.bin','pair.disasm.txt']
            assert pas['unextended']==[64]*4 and not equal[0]
            assert pas['spMod8']==[4 if row['profile']=='release' else 0]
        else:
            assert not differences and all(equal)
        tests.append(dict(target=row['target'],profile=row['profile'],abi=row['abi'],
                          failedExplicitEabi=mismatch,hashes=row['hashes'],changed=differences,
                          tracesEqual=equal,spMod8=[pas['spMod8'],c['spMod8']],
                          pascalUnextended=pas['unextended'],pascalStackStores=pas['stackStores'],
                          calls=pas['calls']+c['calls']))
    exe = sha(work/(stage+'.exe'))
    key = 'fpc-arm/source/compiler/ppcrossarm.exe'
    assert actual['inputs'][key]==exe
    return dict(compilerSha256=exe,referenceCompiler=reference['inputs'][key],
                referenceSha256=hashlib.sha256(raw).hexdigest(),
                gccSha256=actual['gccSha256'],engineSha256=actual['engineSha256'],
                inputs=actual['inputs'],tests=tests)


def main():
    prepare()
    files = validate()
    files['compiler/options.pas']=sha(compiler/'options.pas')
    paths = [dest/'upstream.lock.json',dest/'compat/rtl.py',arm/'bootstrap/ppc386.exe',
             arm/'rebuild_toolchain.py',arm/'fpc-3.2.2-g030.patch',*[arm/n for n in scripts]]
    info = dict(commit=head,upstream=json.loads(paths[0].read_bytes())['fpc']['commit'],
                testSha256=sha(Path(__file__)),hardwareTested=False,
                sources=files,inputs={p.relative_to(dest).as_posix():sha(p) for p in paths})
    rebuild(True,'base')
    info['hostSha256']=sha(compiler/'ppc.exe')
    probe('base')
    info['base']=results('base')
    if '--overlay' in sys.argv:
        overlay()
        info['overlaySha256']=sha(arm/'patch_embedded_eabi.py')
        info['overlaySources']={n:sha(source/n) for n,v in files.items() if sha(source/n)!=v}
        assert set(info['overlaySources'])=={'compiler/options.pas','compiler/arm/cpupara.pas','compiler/arm/cgcpu.pas'}
        info['overlay']=results('eabi')
    else:
        print('Overlay skipped. Baseline reproduced all eight expected explicit EABI failures.')
    (work/'comparison.json').write_bytes((json.dumps(info,indent=2)+'\n').encode())
    print(work/'comparison.json')


if __name__ == '__main__':
    main()

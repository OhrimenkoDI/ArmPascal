"""Build/cache an isolated embedded RTL for the bounded compatibility dialect.

Use upstream system.cfg unchanged, then disable only RESOURCES. Classes, heap,
exceptions, strings and floating point remain enabled. The full RTL is untouched.
"""
from contextlib import ExitStack, contextmanager
import errno
from pathlib import Path
import hashlib
import json
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fpv4_thumb2(source):
    """Apply the embedded FPv4-SP startup fix to a private FPC 3.2.2 include."""
    # The Thumb-2 SysInitFPU enables single-precision hardware but overrides
    # generic.inc's SysInitFPU, leaving the binary64 helper mask empty.
    newline = b'\r\n' if b'\r\n' in source else b'\n'
    anchor = newline.join((b'Procedure SysInitFPU;{$ifdef SYSTEMINLINE}inline;{$endif}',
                           b'begin', b'  { Enable FPU exceptions, but disable INEXACT, UNDERFLOW, DENORMAL }',
                           b'  asm'))
    if source.count(anchor) != 1:
        raise ValueError('RTL001: Unexpected Thumb-2 SysInitFPU in FPC sources')
    mask = b'  softfloat_exception_mask:=[float_flag_underflow,float_flag_inexact,float_flag_denormal];'
    return source.replace(anchor, anchor.replace(b'begin'+newline, b'begin'+newline+mask+newline))


def fpv4_square(source):
    """Provide the binary64 helper before genmath.inc selects its fallback."""
    # FPC 3.2.2 nadd.pas rewrites d*d into Sqr(d) at O2. On FPv4-SP
    # narminl.pas lowers Sqr(Double) to this same helper, causing a loop.
    # A distinct local prevents that rewrite without changing other code.
    anchor = b'procedure fpc_cpuinit;'
    if source.count(anchor) != 1 or b'FPC_SYSTEM_HAS_SQR' in source:
        raise ValueError('RTL001: Unexpected FPv4 square helper layout in FPC sources')
    newline = b'\r\n' if b'\r\n' in source else b'\n'
    helper = newline.join((b'{$ifndef FPC_SYSTEM_HAS_SQR}',
                           b'{$define FPC_SYSTEM_HAS_SQR}',
                           b'function fpc_sqr_real(d: ValReal): ValReal; compilerproc;',
                           b'var factor: ValReal;',
                           b'begin',
                           b'  factor := d;',
                           b'  result := d*factor;',
                           b'end;',
                           b'{$endif}', b'', anchor))
    return source.replace(anchor, helper)


@contextmanager
def _cache_lock(backend, folder, timeout=5.0):
    """Wait for a competing RTL builder, never retry a build or a project lock."""
    deadline = time.monotonic() + timeout
    with ExitStack() as stack:
        while True:
            try:
                stack.enter_context(backend.project_lock(folder))
                break
            except RuntimeError as error:
                cause = error.__cause__
                if not isinstance(cause, OSError) or cause.errno not in (errno.EACCES, errno.EAGAIN):
                    raise
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise RuntimeError(f'RTL002: Timed out waiting for shared RTL cache {folder}') from error
                time.sleep(min(0.05, remaining))
        yield


def ensure_compact_rtl(backend, arch='ARMV6M', fpu='SOFT', *, eabi=False):
    if arch not in ('ARMV6M','ARMV7M','ARMV7EM'):
        raise ValueError('Unsupported compact RTL architecture')
    compiler = ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'
    rtl = ROOT/'fpc-arm/source/rtl'
    gnu = Path(backend.tools({'root':ROOT})['armGnuBin'])
    sources = {Path(__file__).resolve(), ROOT/'upstream.lock.json', rtl/'objpas/objpas.pp'}
    for folder in ['inc', 'arm', 'embedded']:
        sources.update(p for p in (rtl/folder).rglob('*')
                       if p.is_file() and p.suffix.lower() in ('.inc','.pp','.pas','.cfg','.s'))
    identity = {'architecture':arch, 'fpu':fpu, 'compilerSha256':sha(compiler), 'assemblerSha256':sha(gnu/'arm-none-eabi-as.exe'),
                'sourceHashes':{p.relative_to(ROOT).as_posix():sha(p) for p in sorted(sources)}}
    if eabi:
        identity['abi'] = 'EABI'
    fingerprint = hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()
    out = ROOT/'build/compat-rtl'/fingerprint[:16]
    marker = out/'rtl-result.json'
    artifacts = [name+suffix for name in ['system','objpas','heapmgr'] for suffix in ['.ppu','.o']]
    with _cache_lock(backend, out):
        if marker.exists():
            previous = json.loads(marker.read_text())
            if (previous.get('fingerprint') == fingerprint and previous.get('status') == 'passed'
                    and all((out/name).is_file() and sha(out/name) == previous.get('artifacts',{}).get(name)
                            for name in artifacts)):
                return out
        marker.unlink(missing_ok=True)
        # Delete only this builder's artifacts in this fingerprint's private cache.
        assert out.resolve().is_relative_to((ROOT/'build/compat-rtl').resolve())
        for name in artifacts: (out/name).unlink(missing_ok=True)
        common = [str(compiler),'-n','-Tembedded','-Cp'+arch,'-Cf'+fpu,'-O2','-CX','-Ur','-Xr','-darm',
                  '-FD'+str(gnu),'-XParm-none-eabi-','-Fu'+str(out),'-FU'+str(out),'-FE'+str(out)]
        if eabi:
            common.append('-CaEABI')
        if arch == 'ARMV7EM' and fpu == 'FPV4_S16':
            # Apply only in this fingerprint's private RTL build. Both the
            # original include and this patch generator are fingerprinted.
            overlay = out/'fpv4'
            overlay.mkdir(exist_ok=True)
            startup = fpv4_thumb2((rtl/'arm/thumb2.inc').read_bytes())
            (overlay/'thumb2.inc').write_bytes(fpv4_square(startup))
            common.append('-Fi'+str(overlay))
        common += ['-Fi'+str(rtl/p) for p in ['inc','arm','embedded','objpas']]
        commands = []
        for source, flags in [(rtl/'embedded/system.pp', ['-Us','-Sg','@'+str(rtl/'embedded/system.cfg'),'-SfNORESOURCES']),
                              (rtl/'objpas/objpas.pp', []), (rtl/'embedded/heapmgr.pp', [])]:
            command = common+flags+[str(source)]
            commands.append(command)
            result = subprocess.run(command,cwd=out,capture_output=True,text=True,errors='replace',timeout=120)
            log = result.stdout+result.stderr
            (out/(source.stem+'.log')).write_text(log,encoding='utf-8')
            if result.returncode: raise RuntimeError('Compact RTL build failed:\n'+log)
        assert all((out/name).is_file() for name in artifacts), 'RTL artifacts missing'
        report = {'status':'passed','fingerprint':fingerprint,'inputs':identity,'commands':commands,
                  'disabledFeatures':['RESOURCES'],'artifacts':{name:sha(out/name) for name in artifacts}}
        marker.write_bytes((json.dumps(report,indent=2)+'\n').encode())
    print('Compact compatibility RTL built (resources disabled; OOP retained).')
    return out

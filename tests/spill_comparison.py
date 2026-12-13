"""Run a generated integer-pressure case on two pinned compilers in isolated trees."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TARGETS = ('STM32F401CC', 'STM32F401RC', 'STM32G030F6', 'STM32F103RB', 'STM32F401RE',
           'STM32F405RG', 'STM32F407VG', 'STM32F767ZI', 'STM32H743VI', 'STM32H723ZG')


def probe(source, oracle, name, sites, expected_hits):
    sys.path[:0] = [str(Path.cwd()), 'tests', 'tmp/testdeps']
    import apc
    from compat.targets import get_target
    from arm_emulator import execute_target
    from run_shadowed_callbacks import digest
    from unicorn import Uc, UC_HOOK_CODE
    from unittest.mock import patch
    work = Path.cwd()/'build/check'
    work.mkdir(parents=True)
    pas = work/(name+'.mpas')
    pas.write_bytes(source())
    rows = {}
    for cpu in TARGETS:
        target = get_target(cpu)
        rows[cpu] = {}
        for profile in ('debug','release'):
            out = work/cpu/profile
            info = apc.build(pas,[],out,profile,target=cpu)
            asm = (out/(name+'.disasm.txt')).read_text('ascii')
            address, = re.findall(r'(?m)^(\w+) <P\$'+name.upper()+r'_\$\$_MIX\$[^>]+>:',asm)
            calls = len(re.findall(r'\bbl(?:\.w)?\s+\w+ <P\$'+name.upper()+r'_\$\$_MIX\$',asm))
            assert calls==sites, calls
            hits = 0
            start = Uc.emu_start
            def record(*args):
                nonlocal hits
                hits += 1
            def run(obj,*args,**kwargs):
                obj.hook_add(UC_HOOK_CODE,record,begin=int(address,16),end=int(address,16))
                return start(obj,*args,**kwargs)
            with patch.object(Uc,'emu_start',run):
                values,stats = execute_target(out,name,54,0x600D1340,target)
            assert values==oracle() and hits==expected_hits,(values,hits)
            assert digest(out/(name+'.bin'))==info['sha256']
            rows[cpu][profile] = dict(compiler=info['compilerSha256'],sha256=info['sha256'],source=digest(pas),
                stack=stats['observedStackBytes'],flash=info['flashBytes'],calls=hits,checks=len(values))
            (work/'rows.json').write_text(json.dumps(rows,indent=2))


def verify_pair(fingerprints, revision, patch):
    """Match both binaries to one recorded build before running either one."""
    prior = json.loads((ROOT/'reports/spill-slots-20261213.json').read_bytes())
    current = json.loads((ROOT/'reports/spill-pair-d195-20261213.json').read_bytes())
    if not (prior['patch']==current['spillPatch']==patch and
            prior['exportRevision']==current['export']==revision):
        raise ValueError('Spill patch or export revision does not match the recorded pairs')
    stages = ('control','trial')
    old = {k:prior[k]['STM32F401CC']['release']['compiler'] for k in stages}
    new = {k:current[k]['compiler'] for k in stages}
    if fingerprints not in (old,new):
        raise ValueError('Expected control and trial from the same recorded spill pair')


def compare(script, description, prefix, source, oracle, name, sites, expected_hits, *, require_gain=False):
    if not __debug__:
        raise RuntimeError('Assertions required')
    if sys.argv[1:]==['--worker']:
        return probe(source,oracle,name,sites,expected_hits)
    import check_spill_slots as slots
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument('pair',type=Path,help='directory from tests/check_spill_slots.py')
    pair = parser.parse_args().pair.resolve()
    compilers = {k:pair/k/'fpc-arm/source/compiler/ppcrossarm.exe' for k in ('control','trial')}
    digests = {k:slots.builder.sha(exe) for k,exe in compilers.items()}
    patch = slots.builder.sha(ROOT/'fpc-arm/embedded-spill-slots.patch')
    verify_pair(digests,slots.REV,patch)
    work = Path(tempfile.mkdtemp(prefix=prefix+'-',dir=ROOT/'build'))
    print(work,flush=True)
    result = dict(hardwareTested=False,expected=oracle(),patch=patch,export=slots.REV)
    for stage,exe in compilers.items():
        fingerprint = digests[stage]
        dest = work/stage
        slots.export(dest,exe)
        assert slots.builder.sha(dest/exe.relative_to(pair/stage))==fingerprint
        with (work/(stage+'.log')).open('wb') as log:
            subprocess.run([sys.executable,'-u','-B',Path(script).resolve(),'--worker'],cwd=dest,
                           check=True,stdout=log,stderr=subprocess.STDOUT)
        rows = json.loads((dest/'build/check/rows.json').read_bytes())
        assert all(row['compiler']==fingerprint for modes in rows.values() for row in modes.values())
        result[stage]=rows
    for cpu in TARGETS:
        a,b = (result[k][cpu] for k in ('control','trial'))
        assert a['debug']['sha256']==b['debug']['sha256']
        assert a['release']['source']==b['release']['source']
        if require_gain:
            assert a['release']['sha256']!=b['release']['sha256']
            assert a['release']['stack']>b['release']['stack']
        print(cpu,a['release']['stack'],b['release']['stack'])
    (work/'verified.json').write_bytes((json.dumps(result,indent=2)+'\n').encode())

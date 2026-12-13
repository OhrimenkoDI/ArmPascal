"""Switch G030 ABI in the same directory using a pinned Git export with the current publication adapter."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

import check_abi_rtl as bench
import check_g030_cli as probe

ROOT = bench.ROOT
REV = 'd9f5b19bcb86da2d6db0780ccfb80005e40ea4be'


def build(dest,work,project,exe,rtl,out,mode,eabi,tag):
    trace = work/(tag+'.jsonl')
    args = [sys.executable,'-B','-c',probe.AUDIT,trace,'apc.py','build',project,'--profile',mode,'--output',out]
    if eabi:
        args += ['--g030-eabi',exe,rtl]
    # The exported sources have no nested checkout. Only git archive for the
    # pinned runtime metadata needs the parent repository's object database.
    git_dir = subprocess.check_output(['git','-C',ROOT,'rev-parse','--absolute-git-dir'],text=True).strip()
    env = dict(os.environ,GIT_DIR=git_dir,GIT_WORK_TREE=str(dest))
    p = subprocess.run(args,cwd=dest,env=env,capture_output=True,timeout=120)
    (work/(tag+'.log')).write_bytes(p.stdout+p.stderr)
    assert p.returncode==0,(tag,p.stderr[-800:])
    meta = json.loads((out/'build-result.json').read_bytes())
    calls = [json.loads(line) for line in trace.read_text().splitlines()]
    compiles = [c for c in calls if '-B' in c]
    assert len(compiles)==2 and all('-FE.' in c for c in compiles)
    assert meta['status']=='passed' and meta['profile']==mode
    assert meta['compilerSha256']==meta['rtlCompilerSha256']==probe.COMPILER
    assert meta['sha256']==bench.sha(out/(probe.NAME+'.bin'))
    if eabi:
        assert meta['abi']=='EABI' and meta['rtlDirectory']==str(rtl)
        assert meta['rtlFingerprint']==json.loads((rtl/'rtl-result.json').read_bytes())['fingerprint']
        for c in compiles:
            assert Path(c[0])==exe and c.count('-CaEABI')==1 and '-Fu'+str(rtl) in c
        assert meta['sha256']==json.loads((ROOT/'reports/g030-eabi-cli-20261213.json').read_bytes())['cases'][mode]['sha256']
        execution = probe.execute(out,mode,eabi=True)
    else:
        assert not {'abi','rtlDirectory','abiFlags'}.intersection(meta)
        assert all('-Fu'+str(rtl) not in c for c in compiles)
        normal = probe.inspect(out,calls,mode,None)
        execution = {k:normal[k] for k in ('results','observedStackBytes','returns')}
    row = {k:meta[k] for k in ('sha256','profile','flashBytes','staticRamBytes','rtlFingerprint')}
    row.update(execution)
    row['explicitEabi'] = eabi
    print(tag,row['flashBytes'],row['observedStackBytes'],flush=True)
    return row


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler',required=True,type=Path)
    exe = parser.parse_args().compiler.resolve()
    work = Path(tempfile.mkdtemp(prefix='switch-',dir=ROOT/'build'))
    print(work,flush=True)
    dest = work/'src'
    with patch.object(probe,'REV',REV):
        project = probe.prepare(dest,exe)
    # The current builder writes the RTL fingerprint, so the exported
    # adapter must use its matching verifier even with the pinned D195 EXE.
    adapter = Path('compat/g030_publication.py')
    for rel in ('fpc-arm/build_embedded_eabi.py','fpc-arm/build_embedded_rtl.py',adapter):
        (dest/rel).write_bytes((ROOT/rel).read_bytes())
    rtl = bench.cli(exe,probe.CPU)
    cases = {}
    out = dest/'build/one output'
    for mode in ('debug','release'):
        for index,eabi in enumerate((False,True,False,True)):
            tag = mode+'-'+str(index)
            row = build(dest,work,project,exe,rtl,out,mode,eabi,tag)
            if index>1:
                assert row==cases[mode+'-'+str(index-2)]
            if index==1:
                assert row['rtlFingerprint']!=cases[mode+'-0']['rtlFingerprint']
                assert row['sha256']!=cases[mode+'-0']['sha256']
            cases[tag] = row
    report = dict(revision=REV,adapter=bench.sha(dest/adapter),hardwareTested=False,compiler=probe.COMPILER,cases=cases)
    (work/'verified.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())


if __name__ == '__main__':
    main()

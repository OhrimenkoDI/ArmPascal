"""Verify the explicit G030 EABI path in the current APC checkout."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import check_abi_rtl as bench
import check_g030_cli as probe

ROOT = bench.ROOT
sys.path.insert(0,str(ROOT))


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler',required=True,type=Path)
    exe = parser.parse_args().compiler.resolve()
    work = Path(tempfile.mkdtemp(prefix='eabi-cli-',dir=ROOT/'build'))
    print(work,flush=True)
    project = probe.fixture(work)
    units = bench.cli(exe,probe.CPU)
    other = bench.cli(exe,'STM32F401CC')
    out = work/'output'
    marker = out/'build-result.json'
    data = dict(hardwareTested=False,compiler=bench.sha(exe),cases={},errors={})

    def run(tag,mode,rtl,*extra,error=None,late=False):
        trace = work/(tag+'.jsonl')
        script = probe.AUDIT
        if late:
            # Add an unexpected unit only after the actual ELF has been linked.
            extra_hook = """    if Path(str(argv[0]).strip('"')).name.lower() == 'arm-none-eabi-objdump.exe':
        (Path(sys.argv[-1])/'prior.pp').write_bytes(b'unit Prior; interface implementation end.')
"""
            script = script.replace('sys.addaudithook(record)',extra_hook+'sys.addaudithook(record)')
        cmd = [sys.executable,'-B','-c',script,trace,'apc.py','build',project,'--output',out,
               '--profile',mode,'--g030-eabi',exe,rtl,*extra]
        p = subprocess.run(cmd,cwd=ROOT,capture_output=True,timeout=120)
        (work/(tag+'.log')).write_bytes(p.stdout+p.stderr)
        if error:
            assert p.returncode==1 and error.encode() in p.stderr and b'Traceback' not in p.stderr,p.stderr
            assert trace.exists()==late and not marker.exists()
            if late:
                assert b'BUILD OK' not in p.stdout
                for ext in ('.elf','.bin','.hex'):
                    assert not (out/(probe.NAME+ext)).exists()
                    assert len(list(out.glob(probe.NAME+ext+'.*.invalid')))==1
            data['errors'][tag] = error
            return
        assert p.returncode==0,(p.stdout+p.stderr)[-900:]
        meta = json.loads(marker.read_bytes())
        assert meta['status']=='passed' and meta['profile']==mode
        assert meta['abi']=='EABI' and meta['abiFlags']==['-CaEABI','-CfSOFT']
        assert meta['compilerSha256']==meta['rtlCompilerSha256']==bench.sha(exe)
        assert meta['rtlFingerprint']==json.loads((units/'rtl-result.json').read_bytes())['fingerprint']
        assert meta['sha256']==bench.sha(out/(probe.NAME+'.bin'))
        calls = [json.loads(line) for line in trace.read_text().splitlines()]
        commands = [args for args in calls if '-B' in args]
        assert [Path(c[-1]).name.lower() for c in commands]==['stm32g030.pp','profileprobe.pas']
        for c in commands:
            assert Path(c[0])==exe and '-Fu'+str(units) in c
            assert [v for v in c if v.startswith(('-Cf','-Ca','-Cp','-O'))]==[
                '-CpARMV6M','-CaEABI','-CfSOFT','-O-' if mode=='debug' else '-O2']
        row = {k:meta[k] for k in ('profile','flashBytes','staticRamBytes','sha256','rtlFingerprint')}
        row.update(probe.execute(out,mode,eabi=True))
        data['cases'][tag]=row
        print(tag,row['flashBytes'],row['returns'],flush=True)

    run('debug','debug',units)
    run('other-arch','debug',other,error='ABI002')
    run('release','release',units)
    run('wrong-chip','release',units,'--target','STM32F401CC',error='ABI001')
    run('full','debug',units,'--rtl-profile','full',error='ABI001')
    run('overlap','debug',out,error='ABI001')
    run('repeat','debug',units)
    assert data['cases']['debug']==data['cases']['repeat']
    run('changed-after-link','release',units,error='ABI002',late=True)
    run('unexpected-unit','debug',units,error='ABI002')
    (work/'verified.json').write_bytes((json.dumps(data,indent=2)+'\n').encode())


if __name__ == '__main__':
    main()

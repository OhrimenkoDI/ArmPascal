"""Link and execute both syntactic routes to the embedded binary64 square."""
import json
import re
import struct
from unittest.mock import patch

import run_fpv4_mask as mask
from arm_emulator import execute_target
from run_extended_longint import run_vfp

WORK = mask.ROOT/'build/square-fpv4'
NAME = mask.FIXTURE.stem
CASES = {
    'square': (-3.25, 'X * X', 0),
    'explicit': (-3.25, 'Sqr(X)', 0),
    'overflow': (1e300, 'X * X', 205),
    'tiny': (-1e-160, 'Sqr(X)', 0),
}


def run(cpu, profile, fpu, case):
    out = WORK/'images'/cpu/fpu/profile/case
    with patch.object(mask, 'WORK', WORK), patch.dict(mask.CASES, CASES):
        source = mask.source(case)
    built = mask.apc.build(source, [], out, profile, target=cpu, fpu=fpu)
    assert built['sha256'] == mask.sha(out/(NAME+'.bin'))
    code = (out/(NAME+'.disasm.txt')).read_text('ascii')
    helper = code.partition('<fpc_sqr_real>:')[2].split('\n\n')[0]
    if helper:
        assert len(re.findall(r'\bbl\s+\w+ <float64_mul>', helper)) == 1, helper
        assert '<fpc_sqr_real' not in helper
    target = mask.get_target(cpu)
    vfp = built['fpu'] == 'VFPV3_D16'
    if vfp:
        assert not helper and 'vmul.f64' in code
    else:
        assert 'vmul.f64' not in code and '<float64_mul>' in code
        if case in ('explicit', 'tiny') or (built['fpu'] == 'FPV4_S16' and profile == 'release'):
            assert helper and re.search(r'\bbl\s+\w+ <fpc_sqr_real>', code)
    model = target.cpu
    x, _, error = CASES[case]
    if case in ('tiny', 'overflow'):
        assert cpu == 'STM32F401CC'
        result = mask.observe(out, target)
        assert result['error'] == error and result['halted'] == bool(error), result
        assert result['mask'] == 0x32 and result['raised'] == ([40] if error else [16]), result
    else:
        if vfp:
            # Unicorn's M7 model rejects vmul.f64. Use the existing Thumb
            # double-precision instruction control, not an M7 execution claim.
            model = 'Cortex-A15 Thumb VFP control'
            values = run_vfp(out, NAME, 2)
        else:
            values, stats = execute_target(out, NAME, 2, 0x600D5132, target, instruction_limit=100000)
            model = stats['cpuModel']
        result = dict(binary64=f'{values[1]:08x}{values[0]:08x}')
    if not error:
        expected = struct.pack('>d', x*x).hex()
        assert result['binary64'] == expected, (case, expected, result)
    return dict(cpu=cpu, profile=profile, fpu=fpu, case=case, model=model,
                source=mask.sha(source), sha256=built['sha256'], flash=built['flashBytes'],
                ram=built['staticRamBytes'], compiler=built['compilerSha256'],
                rtl=built['rtlFingerprint'], helper=bool(helper), **result)


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    rows = []
    for cpu in (*mask.TARGETS, 'STM32G030F6', 'STM32F103RB', 'STM32H743VI'):
        for profile in ('debug', 'release'):
            for fpu in (('auto', 'soft') if cpu == 'STM32F401CC' else ('auto',)):
                for case in (CASES if cpu == 'STM32F401CC' else ('square', 'explicit')):
                    print(cpu, profile, fpu, case, flush=True)
                    rows.append(run(cpu, profile, fpu, case))
    assert len(rows) == 44
    data = dict(hardwareTested=False, fixture=mask.sha(mask.FIXTURE), rows=rows)
    (WORK/'verified.json').write_bytes((json.dumps(data, indent=2)+'\n').encode('ascii'))


if __name__ == '__main__':
    main()

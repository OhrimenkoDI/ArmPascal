"""Verify SD34 and SD35 in F401CC mPARM binaries from run_f401_signed.py."""
import json
import re
import struct
from unittest.mock import patch

import run_f401_signed as run
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
from unicorn import arm_const as arm


def subtraction(out, compiler, ssa):
    config = run.legacy.machine(run.TARGET, compiler)
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(config['cpuModel'])
    for base, size in config['regions']:
        cpu.mem_map(base, size)
    binary = (out/(run.casts.NAME+'.bin')).read_bytes()
    cpu.mem_write(config['flashBase'], binary)
    sp, start = struct.unpack_from('<II', binary)
    cpu.reg_write(arm.UC_ARM_REG_SP, sp)
    cpu.reg_write(arm.UC_ARM_REG_XPSR, 1 << 24)
    text = (out/(run.casts.NAME+'.lst')).read_text('latin1')
    probe = text.split('_Probe3:', 1)[1].split('L_end_Probe3:', 1)[0]
    site, = re.findall(r'^(0x\w+)\s+0x\w+\s+BL\s+__Sub_DP\+0', probe, re.M)
    rows = []

    def args(uc, pc, size, user):
        words = [uc.reg_read(reg) for reg in (arm.UC_ARM_REG_R0, arm.UC_ARM_REG_R1,
                                              arm.UC_ARM_REG_R2, arm.UC_ARM_REG_R3)]
        rows.append(struct.unpack('<dd', struct.pack('<4I', *words)))
        if len(rows) == len(run.casts.CASES):
            uc.emu_stop()

    cpu.hook_add(UC_HOOK_CODE, args, begin=int(site, 16), end=int(site, 16))
    cpu.emu_start(start, 0, count=2000000)
    assert rows == [(k if ssa else x, k) for x, k in run.casts.CASES], rows
    return rows


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    source = json.loads((run.WORK/'verified.json').read_bytes())
    compiler = run.WORK/'native/compiler'
    result = {}
    for mode, flags in run.OPTIONS.items():
        row = {}
        for suite in (run.arithmetic, run.casts):
            out = run.WORK/'native'/suite.NAME/mode/run.TARGET.name/'mikroPascal'
            meta = source['native'][suite.NAME]['modes'][mode]
            assert run.sha(out/(suite.NAME+'.bin')) == meta['sha256']
            if suite is run.casts:
                row['subtractions'] = subtraction(out, compiler, '-SSA' in flags)
            else:
                values = run.expected(suite)
                for diff in meta['differences']:
                    values[diff['index']] = diff['actual']
                with patch.object(suite, 'TARGET', run.TARGET):
                    trace = suite.trace_native(out, compiler, values)
                row['nan'] = [trace[suite.INPUTS.index(bits)] for bits in (0x7ff8000000000042, 0xfff8000000000042)]
        result[mode] = row
        print(mode, row['nan'], row['subtractions'][12])
    (run.WORK/'observed.json').write_bytes((json.dumps(result, indent=2)+'\n').encode('ascii'))


if __name__ == '__main__':
    main()

"""Verify the SD profile on both linked Cortex-M7 targets without any MMIO."""
import json
from pathlib import Path
import re
import struct
import check_weact_msc_storage as arm

PROBE = arm.ROOT/'tests/fixtures/mini_h743_pascal/SDGeometry.pp'
WORK = arm.ROOT/'build/weact-sd-session/geometry'


def verify(out, flash_size):
    image = (out/'geometry.bin').read_bytes()
    listing = (out/'geometry.symbols.txt').read_text()
    assert 'W25Q' not in listing.upper()
    symbols = {k: int(v, 16) for v, k in re.findall(r'^([0-9a-f]{8}) [TtBbDd] (\S+)$', listing, re.M)}
    cpu = arm.Uc(arm.UC_ARCH_ARM, arm.UC_MODE_THUMB | arm.UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(arm.UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(arm.FLASH, flash_size)
    cpu.mem_map(arm.RAM, 0x80000)
    cpu.mem_write(arm.FLASH, image)
    start = symbols['_etext']-arm.FLASH
    cpu.mem_write(symbols['_data'], image[start:start+symbols['_edata']-symbols['_data']])
    cpu.reg_write(arm.UC_ARM_REG_XPSR, 1 << 24)
    calls = 0

    def call(op, sectors, blocks=0, size=512):
        nonlocal calls
        calls += 1
        for reg, value in zip(arm.REGS, (op, sectors, blocks, size)):
            cpu.reg_write(reg, value)
        stop = arm.RAM+0x70000
        cpu.reg_write(arm.UC_ARM_REG_SP, arm.RAM+0x80000)
        cpu.reg_write(arm.UC_ARM_REG_LR, stop | 1)
        cpu.emu_start(symbols['Geometry'] | 1, stop, count=50000)
        assert cpu.reg_read(arm.UC_ARM_REG_PC) == stop
        assert cpu.reg_read(arm.UC_ARM_REG_SP) == arm.RAM+0x80000
        return cpu.reg_read(arm.REGS[0])

    data = symbols['GeometryData']
    assert call(2, 1024) == 36
    assert cpu.mem_read(data, 36) == bytes.fromhex('008002021f000000')+b'WeAct   SDHC MSC        0.01'
    assert call(0, 0) == 0xffffffff
    for sectors in (1024, 30535680, 0xfffffc00):
        assert call(0, sectors) == 8
        assert cpu.mem_read(data, 8) == struct.pack('>II', sectors-1, 512)
        for blocks in (0, 1, 2, 255, 256, 1024, 65535):
            for size in (0, 512, 1024, 4096, 0xffffffff):
                expected = blocks*size if size in (512,4096) and blocks <= sectors else 0xffffffff
                assert call(1, sectors, blocks, size) == expected
    return calls


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    module = arm.backend()
    rtl = arm.ensure_compact_rtl(module, 'ARMV7EM', 'VFPV3_D16')
    results = []
    for target, flash in [('STM32H743VI', 0x200000), ('STM32H750VB', 0x20000)]:
        for profile in ('debug', 'release'):
            out = WORK/target/profile
            cfg = dict(name='geometry', target=target, root=arm.ROOT, source=PROBE, output=out,
                       compiler=arm.COMPILER, rtl=rtl, fpu='VFPV3_D16', unitPaths=[arm.HAL])
            with module.project_lock(out):
                result = arm.build(cfg, profile, module)
                calls = verify(out, flash)
                results.append(dict(target=target, profile=profile, calls=calls,
                                    flashBytes=result['flashBytes'], staticRamBytes=result['staticRamBytes'],
                                    binSha256=arm.sha(out/'geometry.bin')))
            print(target, profile, calls)
    (WORK/'verified.json').write_bytes((json.dumps(results,indent=2)+'\n').encode())


if __name__ == '__main__':
    main()

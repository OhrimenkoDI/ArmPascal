"""Cortex-M7 storage test. Only W25Q driver entry points are modelled."""
import hashlib
import json
from pathlib import Path
import re
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tmp/testdeps')]
from apc import backend
from compat.armbuild import build
from compat.rtl import ensure_compact_rtl
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                               UC_ARM_REG_PC, UC_ARM_REG_LR, UC_ARM_REG_SP, UC_ARM_REG_XPSR,
                               UC_CPU_ARM_CORTEX_M7)

FLASH, RAM = 0x08000000, 0x24000000
REGS = UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3
HAL = ROOT/'libraries/stm32cube/h7'
QSPI = ROOT/'examples/MiniSTM32H743/02-ExtMem_Boot/arm-pascal'
PROBE = ROOT/'tests/fixtures/mini_h743_pascal/MSCStorageProbe.pp'
WORK = ROOT/'build/weact-msc-storage'
COMPILER = ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(out):
    binary = out/'msc_probe.bin'
    image = binary.read_bytes()
    symbols = {name: int(addr, 16) for addr, name in re.findall(
        r'^([0-9a-f]{8}) [TtBbDd] (\S+)$', (out/'msc_probe.symbols.txt').read_text(), re.M)}
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(FLASH, 0x200000)
    cpu.mem_map(RAM, 0x80000)
    cpu.mem_write(FLASH, image)
    start = symbols['_etext'] - FLASH
    cpu.mem_write(symbols['_data'], image[start:start+symbols['_edata']-symbols['_data']])
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    buffer = symbols['StorageBuffer']
    inquiry, capacity = symbols['InquiryBuffer'], symbols['CapacityBuffer']
    media = [{}, {}]
    sizes = [4 << 20, 16 << 20]
    events = []
    fault = None
    hooks = {}
    calls = 0
    for lun, prefix in enumerate(('W25Q_SPI_', 'W25QXX_')):
        for op in ('INIT', 'READ', 'ERASESECTOR', 'WRITENOCHECK', 'CAPACITY'):
            if op == 'CAPACITY' and lun:
                continue
            address, = [v for k, v in symbols.items() if '_$$_'+prefix+op+'$' in k]
            hooks[address] = lun, op

    def driver(machine, pc, width, _):
        lun, op = hooks[pc]
        ptr, addr, size = [cpu.reg_read(reg) for reg in REGS[:3]]
        result = 0
        if op == 'INIT':
            if lun:
                assert ptr == 1
                cpu.mem_write(symbols['TC_$W25QXX_QSPI_$$_W25QXX_CAPACITY'], struct.pack('<I', sizes[1]))
            result = 3 if fault == op else 0
        elif op == 'CAPACITY':
            result = sizes[0]
        else:
            if op == 'ERASESECTOR':
                addr, size = ptr, 4096
            assert 0 <= addr <= sizes[lun]-size and size in (256, 4096)
            events.append((lun, op, addr, size))
            if fault == op:
                result = 3
            elif op == 'ERASESECTOR':
                assert addr % 4096 == 0
                media[lun][addr] = b'\xff'*4096
            elif op == 'WRITENOCHECK':
                assert media[lun][addr] == b'\xff'*4096 and size == 4096
                media[lun][addr] = bytes(cpu.mem_read(ptr, size))
            elif op == 'READ':
                offset = addr % 4096
                data = media[lun][addr-offset][offset:offset+size]
                assert len(data) == size
                if fault == 'mismatch' and offset == 3840:
                    data = data[:-1] + bytes([data[-1] ^ 1])
                cpu.mem_write(ptr, data)
        cpu.reg_write(UC_ARM_REG_R0, result)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    for pc in hooks:
        cpu.hook_add(UC_HOOK_CODE, driver, begin=pc, end=pc)

    def call(op, lun, lba=0, count=0):
        nonlocal calls
        calls += 1
        events.clear()
        for reg, value in zip(REGS, (op, lun, lba, count)):
            cpu.reg_write(reg, value)
        stop = RAM+0x70000
        cpu.reg_write(UC_ARM_REG_SP, RAM+0x80000)
        cpu.reg_write(UC_ARM_REG_LR, stop | 1)
        cpu.emu_start(symbols['StorageDispatch'] | 1, stop, count=500000)
        assert cpu.reg_read(UC_ARM_REG_PC) == stop and cpu.reg_read(UC_ARM_REG_SP) == RAM+0x80000
        return cpu.reg_read(UC_ARM_REG_R0)

    for lun in (0, 1, 2, 255):
        assert call(2, lun) == 0 and call(3, lun) == 1
        assert call(7, lun) == 1 and not events
        assert call(8, lun) == 1 and not events
        cpu.mem_write(capacity, b'\xa5'*8)
        assert not call(5, lun) and cpu.mem_read(capacity, 8) == b'\xa5'*8
        if lun > 1:
            assert call(1, lun) == 1
            cpu.mem_write(inquiry, b'\xa5'*36)
            assert not call(4, lun) and cpu.mem_read(inquiry, 36) == b'\xa5'*36
    patterns = [bytes((i*37+lun+3) % 256 for i in range(4096)) for lun in range(2)]
    for lun, name in enumerate((b'SPI MSC', b'QSPI MSC')):
        assert call(0, lun) == 0 and call(3, lun) == 1
        assert call(8, lun) == 1 and not events
        assert call(4, lun) == 1
        expected = bytes.fromhex('008002021f000000') + b'WeAct   ' + name.ljust(16) + b'0.01'
        assert cpu.mem_read(inquiry, 36) == expected
        limit = sizes[lun] // 4096
        assert call(2, lun) == limit and call(5, lun) == 1
        assert cpu.mem_read(capacity, 8) == struct.pack('>II', limit-1, 4096)
        for lba in (0, 1, limit-1, limit, 0xffffffff):
            for count in (0, 1, 2, limit, 0xffffffff):
                assert call(6, lun, lba, count) == (count > 0 and lba+count <= limit)
        assert call(1, lun) == 0 and call(3, lun) == 0
        for bad in (limit, 0xffffffff):
            for request in (7, 8):
                assert call(request, lun, bad) == 1 and not events
        for lba in (0, limit-1):
            address = lba*4096
            cpu.mem_write(buffer, patterns[lun])
            assert call(8, lun, lba) == 0
            assert events == [(lun, 'ERASESECTOR', address, 4096), (lun, 'WRITENOCHECK', address, 4096)] + [
                (lun, 'READ', address+i, 256) for i in range(0, 4096, 256)]
            assert media[lun][address] == patterns[lun]
            assert cpu.mem_read(buffer, 4096) == patterns[lun]
            cpu.mem_write(buffer, b'\0'*4096)
            assert call(7, lun, lba) == 0 and events == [(lun, 'READ', address, 4096)]
            assert cpu.mem_read(buffer, 4096) == patterns[lun]
    for lun in (0, 1):
        assert call(7, lun) == 0 and cpu.mem_read(buffer, 4096) == patterns[lun]
        for fault, status, steps in [('ERASESECTOR', 3, 1), ('WRITENOCHECK', 3, 2),
                                     ('READ', 3, 3), ('mismatch', 1, 18)]:
            assert call(8, lun) == status and len(events) == steps
            assert all(e[0] == lun for e in events) and events[-1][1] == ('READ' if fault == 'mismatch' else fault)
            if fault == 'READ':
                assert call(7, lun) == 3
        fault = 'INIT'
        assert call(1, lun) == 3 and call(2, lun) == 0 and call(3, lun) == 1
        assert call(8, lun) == 1 and not events
        fault = None
        sizes[lun] = 0x801000
        assert call(1, lun) == 1 and call(2, lun) == 0
        sizes[lun] = 0x800000
        assert call(0, lun) == 0 and call(2, lun) == 2048
        assert call(3, lun) == 1
    disasm = out/'msc_probe.disasm.txt'
    return dict(calls=calls, binSha256=sha(binary), disassemblySha256=sha(disasm))


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    module = backend()
    rtl = ensure_compact_rtl(module, 'ARMV7EM', 'VFPV3_D16')
    files = [Path(__file__), PROBE, COMPILER, HAL/'weact_msc_storage.pas',
             HAL/'w25qxx_spi1.pas', QSPI/'w25qxx_qspi.pas', QSPI/'quadspi.pas']
    report = dict(hardwareTested=False, scope='Emulated Cortex-M7 block layer, W25Q entry points modelled. No USB transport.',
                  hashes={p.relative_to(ROOT).as_posix(): sha(p) for p in files}, builds=[])
    for target in ('STM32H743VI', 'STM32H750VB'):
        for profile in ('debug', 'release'):
            out = WORK/target/profile
            cfg = dict(name='msc_probe', target=target, root=ROOT, source=PROBE, output=out,
                       compiler=COMPILER, rtl=rtl, fpu='VFPV3_D16', unitPaths=[HAL, QSPI])
            with module.project_lock(out):
                result = build(cfg, profile, module)
                record = verify(out)
            record.update(target=target, profile=profile, flashBytes=result['flashBytes'],
                          staticRamBytes=result['staticRamBytes'])
            print(record, flush=True)
            report['builds'].append(record)
    report['status'] = 'passed'
    (WORK/'verified.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())


if __name__ == '__main__':
    main()

"""Trace both real Pascal flash drivers beneath the block layer. No physical I/O."""
import json
import re
import struct
from pathlib import Path
from check_weact_msc_storage import (
    FLASH, RAM, REGS, ROOT, WORK, Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS,
    UC_CPU_ARM_CORTEX_M7, UC_ARM_REG_XPSR, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, sha,
)
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ

SPI, QSPI, CS = 0x40013000, 0x52005000, 0x58020C18
SIZE = 4096


def verify(out, image_hash):
    binary = out/'msc_probe.bin'
    assert sha(binary) == image_hash
    symbols = {name: int(addr, 16) for addr, name in re.findall(
        r'^([0-9a-f]{8}) [TtBbDd] (\S+)$', (out/'msc_probe.symbols.txt').read_text(), re.M)}
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for start, length in [(FLASH, 0x200000), (RAM, 0x80000), (SPI, 4096), (QSPI, 4096),
                          (0x58020000, 0x6000), (0xE000E000, 0x2000)]:
        cpu.mem_map(start, length)
    image = binary.read_bytes()
    cpu.mem_write(FLASH, image)
    start = symbols['_etext']-FLASH
    cpu.mem_write(symbols['_data'], image[start:start+symbols['_edata']-symbols['_data']])
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    tick = symbols['U_$STM32H7XX_HAL_$$_UWTICK']
    buffer = symbols['StorageBuffer']
    # Model only the last sector of each chip. Any other sector access is an error.
    ends = [0x400000, 0x1000000]
    memory = [bytearray(SIZE), bytearray(SIZE)]
    latch = [False, False]
    trace = []
    selected, incoming, frames = False, None, 0
    tx = bytearray()
    opcode, mode, base, index, length = 0, 0, 0, 0, 0

    def nor(lun, op, address, count):
        assert ends[lun]-SIZE <= address <= ends[lun]-count
        trace.append((lun, op, address, count))
        if op != 'read':
            assert latch[lun]
            latch[lun] = False
        if op == 'erase':
            assert count == SIZE and address % SIZE == 0
            memory[lun][:] = b'\xff'*SIZE
        elif op == 'program':
            assert count == 256 and address % 256 == 0

    def put(addr, value):
        cpu.mem_write(addr, struct.pack('<I', value))

    def spi(machine, access, addr, width, value, _):
        nonlocal incoming, frames, selected
        if addr == CS:
            assert width == 4 and value in (64, 64 << 16)
            if value != 64:
                assert not selected
                selected = True
                tx.clear()
            elif selected:
                assert len(tx) == frames and incoming is None
                selected = False
                op = tx[0]
                address = int.from_bytes(tx[1:4], 'big')
                if op == 6:
                    latch[0] = True
                elif op == 0x20:
                    nor(0, 'erase', address, SIZE)
                elif op == 2:
                    nor(0, 'program', address, len(tx)-4)
                    for i, b in enumerate(tx[4:]):
                        memory[0][address % SIZE+i] &= b
                elif op == 3:
                    nor(0, 'read', address, len(tx)-4)
                else:
                    assert op in (0x66, 0x99, 0x9f, 5)
            return
        offset = addr-SPI
        assert width == (1 if offset in (0x20, 0x30) else 4)
        if access == UC_MEM_READ:
            if offset == 0x14:
                put(addr, (2 if len(tx) < frames else 8) | int(incoming is not None))
            elif offset == 0x30:
                assert incoming is not None
                cpu.mem_write(addr, bytes([incoming]))
                incoming = None
        elif offset == 4:
            frames = value
        elif offset == 0x20:
            assert selected and incoming is None and len(tx) < frames
            tx.append(value)
            incoming = 255
            if tx[0] == 0x9f and len(tx) >= 2:
                incoming = [0xef, 0x40, 0x16][len(tx)-2]
            elif tx[0] == 5:
                incoming = 2 if latch[0] else 0
            elif tx[0] == 3 and len(tx) > 4:
                incoming = memory[0][int.from_bytes(tx[1:4], 'big') % SIZE+len(tx)-5]

    def quad(machine, access, addr, width, value, _):
        nonlocal opcode, mode, base, index, length
        offset = addr-QSPI
        assert width == (1 if offset == 0x20 else 4)
        if access == UC_MEM_READ:
            if offset != 0x20:
                return
            assert mode == 1 and index < length
            if opcode == 0xeb:
                data = memory[1][base % SIZE+index]
            elif opcode == 0x90:
                data = [0xef, 0x17, 0, 0, 0, 0][index]
            else:
                data = {5: 0, 0x35: 2, 0x15: 0}[opcode]
            cpu.mem_write(addr, bytes([data]))
            index += 1
        elif offset == 0x10:
            length = value+1
        elif offset == 0x14:
            opcode, mode = value & 255, (value >> 26) & 3
            if opcode == 6:
                latch[1] = True
            put(QSPI+8, [6, 6, 8, 32][mode])
        elif offset == 0x18:
            base, index = value, 0
            if opcode == 0x20:
                nor(1, 'erase', base, SIZE)
            elif opcode == 0x32:
                nor(1, 'program', base, length)
            elif opcode == 0xeb and mode == 1:
                nor(1, 'read', base, length)
        elif offset == 0x20:
            assert opcode == 0x32 and mode == 0 and index < length
            memory[1][base % SIZE+index] &= value
            index += 1

    def advance(machine, access, addr, size, value, _):
        put(tick, int.from_bytes(cpu.mem_read(tick, 4), 'little')+1)

    for address, callback in [(SPI, spi), (QSPI, quad)]:
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, callback, begin=address, end=address+0x34)
    cpu.hook_add(UC_HOOK_MEM_WRITE, spi, begin=CS, end=CS+3)
    cpu.hook_add(UC_HOOK_MEM_READ, advance, begin=tick, end=tick+3)

    def call(op, lun, lba=0):
        for reg, value in zip(REGS, (op, lun, lba, 0)):
            cpu.reg_write(reg, value)
        stop = RAM+0x70000
        cpu.reg_write(UC_ARM_REG_SP, RAM+0x80000)
        cpu.reg_write(UC_ARM_REG_LR, stop | 1)
        cpu.emu_start(symbols['StorageDispatch'] | 1, stop, count=12000000)
        assert cpu.reg_read(UC_ARM_REG_PC) == stop and cpu.reg_read(UC_ARM_REG_SP) == RAM+0x80000
        return cpu.reg_read(REGS[0])

    expected = []
    for lun, end in enumerate(ends):
        assert call(1, lun) == 0 and call(2, lun) == end//SIZE
        address = end-SIZE
        lba = address//SIZE
        payload = bytes((i*73+11*lun+(i >> 8)) % 256 for i in range(SIZE))
        cpu.mem_write(buffer, payload)
        assert call(8, lun, lba+1) == 1 and trace == expected
        assert call(8, lun, lba) == 0
        assert memory[lun] == payload and cpu.mem_read(buffer, SIZE) == payload
        cpu.mem_write(buffer, bytes(SIZE))
        assert call(7, lun, lba) == 0 and cpu.mem_read(buffer, SIZE) == payload
        expected.append((lun, 'erase', address, SIZE))
        for operation in ('program', 'read'):
            expected.extend((lun, operation, address+i, 256) for i in range(0, SIZE, 256))
        expected.append((lun, 'read', address, SIZE))
        assert trace == expected and not selected and not any(latch)
    return len(trace)


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    source = WORK/'verified.json'
    result = json.loads(source.read_bytes())
    assert result['status'] == 'passed' and len(result['builds']) == 4
    for p, h in result['hashes'].items():
        assert sha(ROOT/p) == h, p
    for item in result['builds']:
        out = WORK/item['target']/item['profile']
        item['mmioSectorAndPageOperations'] = verify(out, item['binSha256'])
        print(item['target'], item['profile'], item['mmioSectorAndPageOperations'], flush=True)
    result['scope'] = ('Block API with injected driver faults, then the same BIN with actual Pascal drivers '
                       'and SPI/QSPI MMIO models. No USB transport, hardware or timing validation.')
    result['hashes']['tests/check_weact_msc_mmio.py'] = sha(Path(__file__))
    (WORK/'mmio.json').write_bytes((json.dumps(result, indent=2)+'\n').encode())


if __name__ == '__main__':
    main()

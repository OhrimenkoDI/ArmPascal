"""Run the Pascal USB HID bootloader against an ARM MMIO/FIFO model."""
from collections import defaultdict, deque
from pathlib import Path
import re
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'tools'), str(ROOT/'tmp'/'testdeps')]
from build_mini_h743_pascal import build, H7_TARGETS, USB_BOOT_PROJECT
from unicorn import Uc, UcError, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn import UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1
from unicorn.arm_const import UC_ARM_REG_R2, UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7

FLASH, RAM, USB, RCC = 0x08000000, 0x24000000, 0x40080000, 0x58024400
CRS = 0x40008400
PWR, FLASH_ACR = 0x58024800, 0x52002000
IN_EP, OUT_EP, FIFO = USB+0x900, USB+0xB00, USB+0x1000
EPENA = 1 << 31


def verify(output):
    code = (output/'arm_pascal.bin').read_bytes()
    symbols = {name: int(addr, 16) for addr, name in re.findall(
        r'^([0-9a-f]{8}) [TtBbDd] (\S+)$', (output/'arm_pascal.symbols.txt').read_text(), re.M)}

    def routine(name):
        result, = [address for symbol, address in symbols.items() if f'_$$_{name}' in symbol]
        return result

    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for location, size in [(FLASH, 0x200000), (RAM, 0x80000), (USB, 0x3000),
                           (0x40008000, 0x1000), (0x58000000, 0x30000), (0x5C001000, 0x1000),
                           (FLASH_ACR, 0x1000), (0xE000E000, 0x2000)]:
        cpu.mem_map(location, size)
    cpu.mem_write(FLASH, code)
    cpu.mem_write(symbols['_data'], code[symbols['_etext']-FLASH:
                  symbols['_etext']-FLASH+symbols['_edata']-symbols['_data']])
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)

    def put(location, value, fmt='<I'):
        cpu.mem_write(location, struct.pack(fmt, value))

    registers = defaultdict(int, {0x5C001000: 0x20030450, PWR+4: 0x2000,
                                    PWR+0x0C: 6, PWR+0x18: 0x2000})
    events, pending_words = deque(), deque()
    input_packets, fifo_writes = defaultdict(bytearray), []
    flash_ops, erased_pages = [], set()
    flash_words = {0: 0x12345678, 4096: 0x11223344}
    w1c = {USB+0x14, IN_EP+8, OUT_EP+8, IN_EP+0x28, OUT_EP+0x28}
    tick = symbols['U_$STM32H7XX_HAL_$$_UWTICK']
    put(symbols['U_$W25QXX_QSPI_$$_W25QXX_ID'], 0xEF16, '<H')
    put(symbols['TC_$W25QXX_QSPI_$$_W25QXX_CAPACITY'], 0x800000)

    def mmio(machine, action, addr, size, value, _):
        assert size == 4, (hex(addr), size)
        if action == UC_MEM_READ:
            if addr == tick:
                value = struct.unpack('<I', cpu.mem_read(addr, 4))[0] + 1
            elif addr == USB+0x10:
                value = EPENA
            elif addr == USB+0x14:
                value = registers[addr] | (16 if events else 0)
            elif addr == USB+0x20:
                assert not pending_words
                value, words = events.popleft()
                pending_words.extend(words)
            elif addr == FIFO:
                value = pending_words.popleft()
            elif addr in (IN_EP+0x18, IN_EP+0x38):
                value = 64
            elif addr == RCC:
                control = registers[addr]
                value = control | ((control & 1) << 2) | ((control & 0x11000) << 1)
                value |= (control & (1 << 24)) << 1
            elif addr == RCC+0x10:
                value = registers[addr] | ((registers[addr] & 7) << 3)
            elif addr == RCC+0x70:
                value = registers[addr] | ((registers[addr] & 1) << 1)
            else:
                value = registers[addr]
            put(addr, value)
        elif addr in (FIFO, FIFO+0x1000):
            endpoint = (addr-FIFO)//0x1000
            input_packets[endpoint].extend(struct.pack('<I', value))
            fifo_writes.append((endpoint, size))
        elif addr in w1c:
            registers[addr] &= ~value
        else:
            registers[addr] = value

    for start, end in [(USB, USB+0x2FFF), (0x58020000, 0x58025FFF),
                       (CRS, CRS+0x0F), (FLASH_ACR, FLASH_ACR+3),
                       (0x5C001000, 0x5C001003), (tick, tick+3)]:
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, mmio, begin=start, end=end)

    erase, write, read = (routine(name) for name in ('W25QXX_ERASESECTOR', 'W25QXX_WRITENOCHECK', 'W25QXX_READ$'))

    def flash_hook(machine, pc, width, _):
        ptr = cpu.reg_read(UC_ARM_REG_R0)
        address = cpu.reg_read(UC_ARM_REG_R1)
        if pc == erase:
            assert 0 <= ptr < 0x800000 and ptr % 4096 == 0
            flash_ops.append(('erase', ptr))
            erased_pages.add(ptr)
            flash_words[ptr] = 0xFFFFFFFF
        elif pc == write:
            size = cpu.reg_read(UC_ARM_REG_R2)
            assert size == 1024 and (address & ~4095) in erased_pages
            flash_ops.append(('program', address, bytes(cpu.mem_read(ptr, size))))
            flash_words[address] = struct.unpack('<I', cpu.mem_read(ptr, 4))[0]
        else:
            assert pc == read and cpu.reg_read(UC_ARM_REG_R2) == 4
            flash_ops.append(('read', address))
            put(ptr, flash_words.get(address, 0xFFFFFFFF))
        cpu.reg_write(UC_ARM_REG_R0, 0)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    for address in (erase, write, read):
        cpu.hook_add(UC_HOOK_CODE, flash_hook, begin=address, end=address)

    def call(address):
        stop = RAM+0x70000
        cpu.reg_write(UC_ARM_REG_SP, RAM+0x80000)
        cpu.reg_write(UC_ARM_REG_LR, stop | 1)
        try:
            cpu.emu_start(address | 1, stop, count=200_000)
        except UcError as error:
            raise AssertionError(f'PC={cpu.reg_read(UC_ARM_REG_PC):#x}, LR={cpu.reg_read(UC_ARM_REG_LR):#x}') from error
        assert cpu.reg_read(UC_ARM_REG_PC) == stop
        return cpu.reg_read(UC_ARM_REG_R0)

    poll = routine('HID_BOOTLOADER_RUN')

    def packet(endpoint, kind, data):
        words = [int.from_bytes(data[i:i+4], 'little') for i in range(0, len(data), 4)]
        events.append(((kind << 17) | (len(data) << 4) | endpoint, words))
        registers[OUT_EP+endpoint*0x20+8] |= 8 if kind == 6 else 1
        registers[OUT_EP+endpoint*0x20] &= ~EPENA
        call(poll)

    def setup(req_type, req, value=0, index=0, size=0):
        packet(0, 6, struct.pack('<BBHHH', req_type, req, value, index, size))

    def in_complete(endpoint):
        control = IN_EP+endpoint*0x20
        size = registers[control+0x10] & 127
        data = bytes(input_packets[endpoint][:size])
        input_packets[endpoint].clear()
        registers[control] &= ~EPENA
        registers[control+8] |= 1
        call(poll)
        return data

    def config_one():
        setup(0, 9, 1)
        assert registers[OUT_EP+0x20] & EPENA
        assert in_complete(0) == b''

    def send_report(data):
        packet(1, 2, data.ljust(64, b'\x00'))
        call(poll)

    call(routine('SYSTEMCLOCK_CONFIG'))
    assert registers[RCC+0x18] & 0xF7F == 0x48
    assert registers[RCC+0x1C] & 0x770 == 0x440
    assert registers[RCC+0x20] & 0x70 == 0x40
    assert registers[RCC+0x28] & 0x3F3 == 0x52
    assert registers[RCC+0x30] == 0x0100025F
    assert registers[FLASH_ACR] & 0xF == 2
    assert call(routine('MX_USB_DEVICE_INIT')) == 0
    assert registers[RCC+0x54] & (3 << 20) == 3 << 20
    assert registers[RCC+0xEC] & 2 and registers[CRS+4] == 0x3022BB7F
    assert registers[CRS] == 0x2060
    assert registers[USB+0x24] == 128 and registers[USB+0x104] == 0x008000C0
    registers[USB+0x14] = (1 << 12) | (1 << 13)
    call(poll)
    assert registers[OUT_EP+0x10] == (3 << 29) | (1 << 19) | 24
    setup(0x80, 6, 0x100, size=64)
    descriptor = in_complete(0)
    assert len(descriptor) == 18 and descriptor[8:12] == bytes.fromhex('83042a57')
    assert registers[OUT_EP] & EPENA
    packet(0, 2, b'')
    assert registers[OUT_EP+0x10] == (3 << 29) | (1 << 19) | 24
    setup(0, 5, 23)
    assert registers[USB+0x800] & 0x7F0 == 0
    in_complete(0)
    assert registers[USB+0x800] & 0x7F0 == 23 << 4
    setup(0x80, 6, 0x200, size=255)
    descriptor = in_complete(0)
    assert len(descriptor) == 41 and descriptor[29:34] == bytes.fromhex('8103400001')
    setup(0x81, 6, 0x2200, size=64)
    assert in_complete(0) == bytes.fromhex('0600ff0900a101750895409103750895408103c0')
    config_one()
    setup(0x21, 9, 0x0200, size=64)
    packet(0, 2, b'WeAct:\x02'.ljust(64, b'\x00'))
    in_complete(0)
    assert in_complete(1).startswith(b'WeAct:V1.2 0x450 QSPIFlash: 0xEF16 APP Start: 0x90000000')
    send_report(b'WeAct:\x04')
    assert in_complete(1).startswith(b'WeAct:8KB\0')
    assert flash_ops == [('read', 0), ('erase', 0), ('read', 4096), ('erase', 4096), ('read', 8192)]
    flash_ops.clear()
    send_report(b'WeAct:\x00')
    for index in range(15):
        send_report(bytes([index])*64)
        assert not flash_ops
    send_report(bytes([15])*64)
    assert flash_ops == [('erase', 0), ('program', 0, b''.join(bytes([i])*64 for i in range(16)))]
    assert in_complete(1) == b'WeAct:\x03'.ljust(64, b'\0')
    assert all(size == 4 for _, size in fifo_writes)
    link_map = (output/'arm_pascal.map').read_text(encoding='ascii')
    assert all(mark in link_map for mark in ('stm32h7_usb_fs.o', 'usb_device.o', 'hid_bootloader.o', 'w25qxx_qspi.o'))
    assert not re.search(r'^LOAD .*\.(?:a|c\.o)$', link_map, re.M)


def main():
    for target in H7_TARGETS:
        for profile in ('debug', 'release'):
            output = ROOT/'build'/'mini-h7-usb-test'/target/profile
            build(USB_BOOT_PROJECT, USB_BOOT_PROJECT, profile, output, target=target)
            verify(output)
            print(f'{target}/{profile}: USB setup/FIFO, HID commands and staged QSPI writes passed')


if __name__ == '__main__':
    main()

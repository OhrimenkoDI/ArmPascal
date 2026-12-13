"""Exercise the mPARM image with a Cortex-M7 MMIO model (Unicorn 2.1.4)."""

from collections import deque
from pathlib import Path
import re
import struct
import sys

sys.path.append(str(Path(__file__).resolve().parents[2] / 'tmp' / 'testdeps'))
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn import UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import UC_CPU_ARM_CORTEX_M7, UC_ARM_REG_LR, UC_ARM_REG_PC
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP, UC_ARM_REG_XPSR


FLASH, RAM, RCC, PWR = 0x08000000, 0x20000000, 0x58024400, 0x58024800
GPIOA, GPIOB, UART, USB = 0x58020000, 0x58020400, 0x58000C00, 0x40080000
ENDPOINT0_IN, ENDPOINT0_SIZE, ENDPOINT0_FIFO = USB + 0x900, USB + 0x910, USB + 0x1000
ENDPOINT1_IN, ENDPOINT1_SIZE, ENDPOINT1_FIFO = USB + 0x920, USB + 0x930, USB + 0x2000
RETURN, UART_WORD = FLASH + 0x1F000, RAM + 0x1F000
LPUART1_IRQ = 142  # ST stm32h743xx.h, independent of the mikroPascal definition


class Bench:
    def __init__(self, binary, usb_power=True):
        self.image = binary.read_bytes()
        listing = binary.with_suffix('.lst').read_text(encoding='cp1251')
        self.symbols = {name: (int(addr, 16), int(size)) for addr, size, name in
                        re.findall(r'^(0x[\dA-Fa-f]+)\s+\[(\d+)\]\s+(\S+)', listing, re.M)}
        self.stack, self.reset = struct.unpack_from('<II', self.image)
        self.uart_fifo = deque()
        self.usb_status = deque()
        self.usb_fifo = deque()
        self.usb_interrupts = 0
        self.ep0_tx = bytearray()
        self.ep0_packets = []
        self.ep0_remaining = 0
        self.usb_tx = bytearray()
        self.tx_remaining = 0
        self.usb_power = usb_power
        self.uart_errors = 0
        self.uart_reads = 0
        self.cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        self.cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
        for base, size in [(FLASH, 0x20000), (RAM, 0x20000), (0x58000000, 0x30000),
                           (0x52002000, 0x1000), (0x5C001000, 0x1000),
                           (0xE000E000, 0x2000), (USB, 0x3000)]:
            self.cpu.mem_map(base, size)
        self.cpu.mem_write(FLASH, self.image)
        self.cpu.reg_write(UC_ARM_REG_SP, self.stack)
        self.cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
        self.put(RCC, 5)
        for start, end in [(RCC, RCC + 0xFF), (PWR, PWR + 0x1F), (UART, UART + 0xFF),
                           (USB, USB + 0x2FFF)]:
            self.cpu.hook_add(UC_HOOK_MEM_READ, self.on_read, begin=start, end=end)
        self.cpu.hook_add(UC_HOOK_MEM_WRITE, self.on_write, begin=UART, end=UART + 0xFF)
        self.cpu.hook_add(UC_HOOK_MEM_WRITE, self.on_write, begin=USB, end=USB + 0x2FFF)
        self.cpu.hook_add(UC_HOOK_CODE, self.tick_without_usb_power,
                          begin=self.addr('_TicksMs'), end=self.addr('_TicksMs'))

    def addr(self, name):
        return self.symbols[name][0]

    def get(self, address, size=4):
        return int.from_bytes(self.cpu.mem_read(address, size), 'little')

    def put(self, address, value, size=4):
        self.cpu.mem_write(address, value.to_bytes(size, 'little'))

    def var(self, name):
        address, size = self.symbols[name]
        return self.get(address, size)

    def on_read(self, cpu, access, address, size, value, _):
        if address == RCC:
            control = self.get(RCC) & ~0x2A022025
            ready = ((control & 0x15011000) << 1) | ((self.get(RCC) & 1) << 2) | (1 << 5)
            self.put(RCC, control | ready | (self.get(RCC) & 1))
        elif address == RCC + 0x10:
            config = self.get(address)
            self.put(address, (config & ~0x38) | (config & 7) << 3)
        elif address in (PWR + 4, PWR + 0x18):
            self.put(address, self.get(address) | 0x2000)
        elif address == PWR + 0x0C and self.usb_power:
            self.put(address, self.get(address) | (1 << 26))
        elif address == UART + 0x1C:
            assert size == 4
            self.put(address, self.uart_errors | (0x20 if self.uart_fifo else 0))
        elif address == UART + 0x24:
            assert size == 4
            self.uart_reads += 1
            self.put(address, self.uart_fifo.popleft())
        elif address == USB + 0x10:
            self.put(address, 0x80000000)  # AHB idle, resets/flushes completed
        elif address == USB + 0x14:
            self.put(address, self.usb_interrupts | (0x10 if self.usb_status else 0))
        elif address == USB + 0x20:
            assert size == 4
            self.put(address, self.usb_status.popleft())
        elif address == USB + 0x1000:
            assert size == 4
            self.put(address, self.usb_fifo.popleft())
        elif address == USB + 0x938:
            self.put(address, 64)

    def on_write(self, cpu, access, address, size, value, _):
        assert size == 4, (hex(address), size)
        assert address != UART + 0x28, 'Receiver test must not send UART data'
        if address == UART + 0x20:
            self.uart_errors &= ~value
        elif address == ENDPOINT0_SIZE:
            assert self.ep0_remaining == 0
            assert value >> 19 == 1, hex(value)
            self.ep0_remaining = value & 0x7F
            assert self.ep0_remaining <= 64
            self.ep0_packets.append(self.ep0_remaining)
        elif address == ENDPOINT0_FIFO:
            assert self.ep0_remaining > 0
            count = min(self.ep0_remaining, 4)
            self.ep0_tx.extend(value.to_bytes(4, 'little')[:count])
            self.ep0_remaining -= count
        elif address == ENDPOINT1_SIZE:
            assert self.tx_remaining == 0
            self.tx_remaining = value & 0x7FFFF
            assert 0 < self.tx_remaining <= 63
        elif address == ENDPOINT1_FIFO:
            assert self.tx_remaining > 0
            count = min(self.tx_remaining, 4)
            self.usb_tx.extend(value.to_bytes(4, 'little')[:count])
            self.tx_remaining -= count

    def tick_without_usb_power(self, cpu, address, size, _):
        if not self.usb_power:
            tick = self.addr('uELRSClock_tickCounter')
            self.put(tick, self.get(tick) + 1)

    def boot(self):
        # Stop just before the first foreground read from the ring.
        first_read = self.addr('_LPUART1Read')
        self.cpu.emu_start(self.reset, first_read, count=50_000_000)
        assert self.cpu.reg_read(UC_ARM_REG_PC) == first_read, hex(self.cpu.reg_read(UC_ARM_REG_PC))
        assert self.get(RCC + 0x10) & 0x38 == 0x18
        assert [self.get(RCC + off) for off in (0x18, 0x1C, 0x20)] == [0x48, 0x440, 0x40]
        assert self.get(RCC + 0x30) == 0x0101004F
        assert self.get(GPIOB + 0x20) >> 24 == 0x88
        assert self.get(GPIOB) & 0xF000 == 0xA000
        assert self.get(RCC + 0x58) & 7 == 0
        assert self.get(UART + 0x0C) == 64000 and self.get(UART + 0x2C) == 0
        assert self.get(UART) == 0x2000002D and self.get(UART + 4) == 0
        assert self.get(0xE000E110) == 1 << (LPUART1_IRQ % 32)
        assert self.get(0xE000E014) == 399999
        assert self.uart_vector() == self.addr('uLPUART1RX_Int_LPUART') | 1
        assert struct.unpack_from('<I', self.image, 15 * 4)[0] == self.addr('uELRSClock_Int_SysTick') | 1
        if self.usb_power:
            assert self.var('_usbDbgInitStage') == 5
            assert self.get(RCC + 0x40) == 0x0109025F
            assert self.get(RCC + 0x54) >> 20 & 3 == 2
            assert self.get(GPIOA + 0x24) >> 12 & 0xFF == 0xAA
        else:
            assert self.var('_usbDbgInitStage') == 0x84

    def call(self, symbol, r0=0, r1=0):
        return self.call_address(self.addr(symbol) | 1, r0, r1)

    def call_address(self, address, r0=0, r1=0):
        self.cpu.reg_write(UC_ARM_REG_SP, self.stack)
        self.cpu.reg_write(UC_ARM_REG_LR, RETURN | 1)
        self.cpu.reg_write(UC_ARM_REG_R0, r0)
        self.cpu.reg_write(UC_ARM_REG_R1, r1)
        self.cpu.emu_start(address, RETURN, count=200_000)
        assert self.cpu.reg_read(UC_ARM_REG_PC) == RETURN, (hex(address), hex(self.cpu.reg_read(UC_ARM_REG_PC)))
        return self.cpu.reg_read(UC_ARM_REG_R0)

    def uart_vector(self):
        return self.get(FLASH + 4 * (LPUART1_IRQ + 16))

    def uart_interrupt(self):
        assert self.get(0xE000E110) & (1 << (LPUART1_IRQ % 32))
        self.call_address(self.uart_vector())

    def receive(self, data, now_ms, errors=0):
        self.uart_fifo.extend(data)
        self.uart_errors = errors
        self.uart_interrupt()
        while self.call('_LPUART1Read', UART_WORD) & 0xFF:
            self.call('_ELRSTBSFeed', self.get(UART_WORD, 2), now_ms)

    def usb_packet(self, status, endpoint, data):
        self.usb_status.append((status << 17) | (len(data) << 4) | endpoint)
        for pos in range(0, len(data), 4):
            self.usb_fifo.append(int.from_bytes(data[pos:pos + 4], 'little'))
        self.call('_USBCDCProcess')

    def usb_endpoint0_complete(self, *, out_flags=0, in_flags=0):
        if out_flags:
            endpoint_flag = 1 << 16
            self.put(USB + 0xB08, out_flags)
            self.usb_interrupts = 1 << 19
        else:
            endpoint_flag = 1
            self.put(ENDPOINT0_IN, self.get(ENDPOINT0_IN) & 0x7FFFFFFF)
            self.put(USB + 0x908, in_flags)
            self.usb_interrupts = 1 << 18
        self.put(USB + 0x818, endpoint_flag)
        self.call('_USBCDCProcess')
        self.usb_interrupts = 0

    def usb_setup(self, request_type, request, value=0, length=0):
        self.ep0_tx.clear()
        self.ep0_packets.clear()
        self.usb_packet(6, 0, struct.pack('<BBHHH', request_type, request, value, 0, length))
        self.usb_endpoint0_complete(out_flags=8)

    def cli(self, now_ms, command=None, busy=False):
        if command is not None:
            self.usb_packet(2, 1, command)
        self.usb_tx.clear()
        for _ in range(16):
            control = self.get(ENDPOINT1_IN) & 0x7FFFFFFF
            self.put(ENDPOINT1_IN, control | (0x80000000 if busy else 0))
            self.call('_BenchCLIProcess', now_ms)
        return self.usb_tx.decode('ascii')


def crsf(frame_type, payload):
    body = bytes([frame_type]) + payload
    crc = 0
    for byte in body:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ (0xD5 if crc & 128 else 0)) & 255
    return bytes([0xC8, len(body) + 1]) + body + bytes([crc])


def usb_enumerate(bench):
    bench.usb_interrupts = (1 << 12) | (1 << 13)
    bench.put(USB + 0x808, 6)
    bench.call('_USBCDCProcess')
    bench.usb_interrupts = 0

    bench.usb_setup(0x80, 6, 0x0100, 18)
    assert bench.ep0_packets == [18] and bench.ep0_tx[4:6] == b'\x02\x02'
    bench.usb_endpoint0_complete(in_flags=1)
    bench.usb_endpoint0_complete(out_flags=1)

    bench.usb_setup(0, 5, 3)  # SET_ADDRESS
    assert bench.ep0_packets == [0] and (bench.get(USB + 0x800) >> 4) & 127 == 3
    bench.usb_endpoint0_complete(in_flags=1)

    bench.usb_setup(0x80, 6, 0x0200, 9)
    assert bench.ep0_packets == [9] and bench.ep0_tx[:4] == b'\x09\x02\x43\x00'
    bench.usb_endpoint0_complete(in_flags=1)
    bench.usb_endpoint0_complete(out_flags=1)

    bench.usb_setup(0x80, 6, 0x0200, 67)
    assert bench.ep0_packets == [64]
    bench.usb_endpoint0_complete(in_flags=1)
    assert bench.ep0_packets == [64, 3]
    assert len(bench.ep0_tx) == 67 and bench.ep0_tx[-7:] == b'\x07\x05\x81\x02\x40\x00\x00'
    bench.usb_endpoint0_complete(in_flags=1)
    assert bench.get(USB + 0xB10) == (1 << 19) | 64  # status OUT armed
    bench.usb_endpoint0_complete(out_flags=1)

    bench.usb_setup(0, 9, 1)  # SET_CONFIGURATION(1)
    assert bench.ep0_packets == [0] and bench.var('uUSBCDCH743_usbConfigValue') == 1
    bench.usb_endpoint0_complete(in_flags=1)

    bench.usb_setup(0x21, 0x20, length=7)  # SET_LINE_CODING
    line_coding = struct.pack('<IBBB', 230400, 0, 0, 8)
    bench.usb_packet(2, 0, line_coding)
    bench.usb_endpoint0_complete(out_flags=1)
    assert bench.ep0_packets == [0]
    bench.usb_endpoint0_complete(in_flags=1)
    bench.usb_setup(0xA1, 0x21, length=7)  # GET_LINE_CODING
    assert bench.ep0_packets == [7] and bench.ep0_tx == line_coding
    bench.usb_endpoint0_complete(in_flags=1)
    bench.usb_endpoint0_complete(out_flags=1)
    assert bench.get(UART + 0x0C) == 64000


def main(binary):
    raw = [0, 172, 173, 991, 992, 993, 1811, 2047, 37, 89, 190, 450, 700, 800, 1200, 1400]
    micros = [int((value - 992) * 5 / 8) + 1500 for value in raw]
    packed = sum(value << (i * 11) for i, value in enumerate(raw)).to_bytes(22, 'little')
    rc = crsf(0x16, packed)
    link = crsf(0x14, bytes([72, 81, 98, 251, 1, 7, 3, 92, 82, 254]))
    bench = Bench(binary)
    bench.boot()
    bench.receive(rc, 10)
    bench.receive(link, 20)
    assert bench.var('_elrsRCFrames') == bench.var('_elrsLinkFrames') == 1
    assert struct.unpack('<16H', bench.cpu.mem_read(bench.addr('_elrsRaw'), 32)) == tuple(raw)
    assert struct.unpack('<16H', bench.cpu.mem_read(bench.addr('_elrsUs'), 32)) == tuple(micros)
    assert bench.var('_uartBytes') == bench.uart_reads == 40

    damaged = rc[:-1] + bytes([rc[-1] ^ 0x80])
    bench.receive(damaged + rc, 30)
    assert bench.var('_elrsCRCError') > 0 and bench.var('_elrsRCFrames') == 2
    bench.receive(rc[:15] + rc, 40)
    assert bench.var('_elrsRCFrames') == 3
    bench.receive(rc[:5], 50)
    bench.call('_ELRSTBSIdle', 55)
    bench.receive(rc, 56)
    assert bench.var('_elrsRCFrames') == 4
    bench.receive(rc[:4], 60)
    bench.receive(rc[:8], 61, errors=8)
    bench.receive(rc, 62)
    assert bench.var('_uartOverrun') == 1 and bench.var('_elrsRCFrames') == 5
    bench.receive(crsf(0x17, bytes([0, 0, 0])), 63)
    assert bench.var('_elrsSubsetFrames') == 1

    usb_enumerate(bench)
    assert 'PROJECT=ELRSTest FW=1.0.2' in bench.cli(80, b'VERSION\r\n')
    assert 'usb stage=5 reset=1 enum=1 setup=7 stall=0 set_cfg=1' in bench.cli(80, b'usb\r')
    assert not bench.cli(80, b'stat\r', busy=True)
    bench.receive(rc, 81)
    assert bench.var('_elrsRCFrames') == 6
    stats = bench.cli(90)
    assert 'baud=400000' in stats and 'rc_0x16=5' in stats and 'ore=1' in stats, stats
    assert 'LQ=98 RSSI1_dBm=-72 RSSI2_dBm=-81 SNR=-5' in stats, stats
    channels = bench.cli(100, b'channels\r')
    assert 'raw ' + ' '.join(map(str, raw)) in channels, channels
    assert 'us ' + ' '.join(map(str, micros)) in channels, channels
    assert 'OK channels on 10 Hz' in bench.cli(110, b'channels on\n')
    assert 'raw' in bench.cli(210)
    assert 'stale' in bench.cli(410)
    assert 'OK channels off' in bench.cli(420, b'channels off\n')
    assert not bench.cli(530)
    assert 'ERR command too long' in bench.cli(540, b'x' * 41 + b'\r')
    assert 'rc_hz=6' in bench.cli(1000, b'crsf stat\r')

    # Force one ring overrun, then prove reception resumes on the next frame.
    bench.receive(bytes([0xFF]) * 2048, 1020)
    assert bench.var('_uartDropped') == 1
    bench.receive(rc, 1025)
    assert bench.var('_elrsRCFrames') == 7

    standalone = Bench(binary, usb_power=False)
    standalone.boot()
    foreground = standalone.cpu.context_save()
    standalone.uart_fifo.extend(rc)
    standalone.uart_interrupt()
    standalone.cpu.context_restore(foreground)
    standalone.cpu.emu_start(standalone.addr('_LPUART1Read') | 1,
                             standalone.addr('_BenchCLIProcess'), count=200_000)
    assert standalone.var('_elrsRCFrames') == 1
    assert not standalone.cli(31)
    print('PASS: ARM reset, UART/CRSF, USB EP0 enumeration and 64+3 split, CDC line coding, CLI, USB busy and power failure')


if __name__ == '__main__':
    main(Path(sys.argv[1]))

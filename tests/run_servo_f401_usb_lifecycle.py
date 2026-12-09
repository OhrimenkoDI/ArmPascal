"""Run the linked ServoEEPROM CDC stack against a polled F401 OTG FS model."""

import argparse
from collections import deque
import hashlib
import json
from pathlib import Path
import struct

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0

from build_servo_f401_usb import ROOT
from compat.targets import TARGETS
from run_goz_f401_adxl_init import prepare_image
from run_goz_f401_full import symbols_at


TARGET = TARGETS['STM32F401CC']
WORK = ROOT / 'build/servo-f401-usb-lifecycle'
GRSTCTL, GINTSTS, GRXSTSP = 0x50000010, 0x50000014, 0x50000020
DCFG, DCTL, DAINTMSK = 0x50000800, 0x50000804, 0x5000081C
IN = (0x50000900, 0x50000920)
OUT = (0x50000B00, 0x50000B20)
FIFO = (0x50001000, 0x50002000)
ENABLE, DISABLE, STALL = 0x80000000, 0x40000000, 0x00200000
COMPLETE, SETUP = 1, 8
RESET, ENUM_DONE = 0x1000, 0x2000
DWT_COUNT = 0xE0001004
RX_ENTRY = {'global_nak': 1, 'setup': 6, 'out': 2, 'setup_done': 4, 'out_done': 3}
PREFIX = 'UUSBOTGCDC401_$$_'
HELP = b'servo 1000..2000 | servo get | servo off\r\n'
LINE = bytes.fromhex('00c20100000008')


class PolledOTG:
    def __init__(self, binary_path):
        self.binary = binary_path.read_bytes()
        self.symbols = symbols_at(binary_path.with_suffix('.symbols.txt'))
        self.stop = self.symbols['PASCALMAIN']
        self.cpu, _ = prepare_image(self.binary, TARGET, flash_base=TARGET.flash_base,
                                    stop_before=self.stop)
        self.events = 0
        self.reset_disables = set()
        self.status = deque()
        self.rx = deque()
        self.in_bytes = [bytearray(), bytearray()]
        self.writes = []
        self.registers = {base + 8: 0 for base in IN + OUT}
        self.cycles = 0
        self.cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, self.access,
                          begin=0x50000000, end=0x50002FFF)
        self.cpu.hook_add(UC_HOOK_MEM_READ, self.read_cycles,
                          begin=DWT_COUNT, end=DWT_COUNT + 3)

    def store(self, address, value):
        self.cpu.mem_write(address, struct.pack('<I', value))

    def load(self, address):
        return struct.unpack('<I', self.cpu.mem_read(address, 4))[0]

    def read_cycles(self, cpu, access, addr, size, value, _):
        assert size == 4 and addr == DWT_COUNT
        self.cycles += 84_001
        self.store(addr, self.cycles & 0xFFFFFFFF)

    def access(self, cpu, access, address, width, value, _):
        assert width == 4, (hex(address), width)
        if access == UC_MEM_READ:
            if address == GINTSTS:
                self.store(address, self.events | (0x10 if self.status else 0))
            elif address == GRXSTSP:
                entry = self.status.popleft()
                if entry >> 17 == RX_ENTRY['global_nak']:
                    self.events |= 0x80
                self.store(address, entry)
            elif address == FIFO[0]:
                self.store(address, self.rx.popleft())
            elif address in self.reset_disables:
                self.store(address, self.load(address) & ~(ENABLE | DISABLE))
                self.reset_disables.remove(address)
            elif address == DCTL:
                self.store(address, self.load(address) & ~0x600)
            elif address == GRSTCTL:
                self.store(address, 0x80000000)  # AHB idle, reset/flush command completed
            elif address in self.registers:
                self.store(address, self.registers[address])
            elif address in (IN[0] + 0x18, IN[1] + 0x18):
                self.store(address, 64)
            return
        self.writes.append((address, value))
        if address == GINTSTS:
            self.events &= ~value
        elif address in (IN[1], OUT[1]) and value & DISABLE and self.events & RESET:
            self.reset_disables.add(address)
        elif address == DCTL and value & 0x400:
            self.events &= ~0x80
        elif address == GRSTCTL and value & 0x20:
            fifo_number = (value >> 6) & 0x1F
            for endpoint in range(len(self.in_bytes)):
                if fifo_number in (endpoint, 0x10):
                    self.in_bytes[endpoint].clear()
        elif address in self.registers:
            self.registers[address] &= ~value
        elif address in FIFO:
            self.in_bytes[FIFO.index(address)] += struct.pack('<I', value)

    def call(self, symbol):
        self.cpu.reg_write(UC_ARM_REG_LR, self.stop | 1)
        self.cpu.emu_start(self.symbols[symbol] | 1, -1, count=200_000)
        assert self.cpu.reg_read(UC_ARM_REG_PC) == self.stop, symbol
        return self.cpu.reg_read(UC_ARM_REG_R0)

    def init(self):
        self.call(PREFIX + 'USBOTGCDCINIT')
        self.call('UCLI6_$$_CLI6INIT')
        assert not self.load(DCTL) & 2

    def poll(self):
        self.call(PREFIX + 'USBOTGCDCPROCESS')
        assert not self.status and not self.rx
        assert not self.load(DCTL) & 2
        assert not self.load(IN[0]) & STALL
        assert not self.load(OUT[0]) & STALL

    def configured(self):
        return bool(self.call(PREFIX + 'USBOTGCDCCONFIGURED$$LONGBOOL'))

    def event(self, flag):
        self.events |= flag
        self.poll()
        assert self.events == 0

    def rx_entry(self, kind, endpoint, payload=b'', pid=0):
        self.status.append(RX_ENTRY[kind] << 17 | pid << 15 | len(payload) << 4 | endpoint)
        padded = payload + bytes(-len(payload) % 4)
        self.rx.extend(value for (value,) in struct.iter_unpack('<I', padded))

    def complete_out(self, endpoint, payload, pid=2):
        assert self.load(OUT[endpoint]) & ENABLE, hex(OUT[endpoint])
        self.store(OUT[endpoint], self.load(OUT[endpoint]) & ~ENABLE)
        self.rx_entry('out', endpoint, payload, pid)
        self.rx_entry('out_done', endpoint)
        self.registers[OUT[endpoint] + 8] |= COMPLETE
        self.poll()

    def setup(self, request_type, request, value, length=0):
        assert self.load(OUT[0] + 0x10) >> 29 == 3
        self.rx_entry('setup', 0, struct.pack('<BBHHH', request_type, request, value, 0, length))
        self.rx_entry('setup_done', 0)
        self.registers[OUT[0] + 8] |= SETUP
        self.poll()

    def complete_in(self, endpoint):
        base = IN[endpoint]
        assert self.load(base) & ENABLE, (endpoint, self.writes[-10:])
        size = self.load(base + 0x10)
        assert size >> 19 == 1
        count = size & 0x7FFFF
        payload = self.in_bytes[endpoint]
        assert len(payload) == ((count + 3) & ~3), (endpoint, size, payload)
        self.in_bytes[endpoint] = bytearray()
        self.store(base, self.load(base) & ~ENABLE)
        self.registers[base + 8] |= COMPLETE
        self.poll()
        return bytes(payload[:count])

    def control_read(self, request_type, request, value, length):
        self.setup(request_type, request, value, length)
        response = bytearray()
        while len(response) < length:
            packet = self.complete_in(0)
            response.extend(packet)
            if len(packet) < 64:
                break
        self.complete_out(0, b'')
        return bytes(response)

    def set_address(self, address):
        start = len(self.writes)
        self.setup(0, 5, address)
        writes = self.writes[start:]
        address_write = next(i for i, (a, v) in enumerate(writes)
                             if a == DCFG and (v >> 4) & 0x7F == address)
        status_arm = next(i for i, (a, v) in enumerate(writes) if a == IN[0] and v & ENABLE)
        assert address_write < status_arm
        assert self.complete_in(0) == b''

    def configure(self, value):
        self.setup(0, 9, value)
        assert self.complete_in(0) == b''
        assert self.configured() == bool(value)
        assert self.load(DAINTMSK) == (0x30007 if value else 0x10001)

    def cli(self, command):
        self.complete_out(1, command)
        self.call('UCLI6_$$_CLI6PROCESS')
        self.poll()
        return self.complete_in(1)


def audit(binary):
    controller = PolledOTG(binary)
    controller.init()
    controller.event(RESET)
    controller.event(ENUM_DONE)
    assert not controller.configured()
    device = controller.control_read(0x80, 6, 0x100, 18)
    assert len(device) == 18 and device[8:12] == bytes.fromhex('bc2d0204')
    controller.set_address(7)
    descriptor = controller.control_read(0x80, 6, 0x200, 255)
    assert len(descriptor) == int.from_bytes(descriptor[2:4], 'little') > 64
    controller.configure(1)
    assert controller.control_read(0x80, 8, 0, 1) == b'\x01'
    assert controller.control_read(0xA1, 0x21, 0, 7) == LINE
    changed = bytes.fromhex('00e10000000008')
    controller.setup(0x21, 0x20, 0, 7)
    controller.complete_out(0, changed)
    assert controller.complete_in(0) == b''
    assert controller.control_read(0xA1, 0x21, 0, 7) == changed
    controller.setup(0x21, 0x22, 3)
    assert controller.complete_in(0) == b''
    assert controller.cli(b'help\r') == HELP
    for pulse in (1150, 1850):
        controller.cpu.mem_write(controller.symbols['U_$UPWM_$$_CURRENTPULSEUS'],
                                 struct.pack('<H', pulse))
        assert controller.cli(b'servo get\r') == f'SERVO CH1={pulse} us\r\n'.encode('ascii')
    # Leave an IN reply in the FIFO and an unread command in the RX queue.
    controller.complete_out(1, b'help\r')
    controller.call('UCLI6_$$_CLI6PROCESS')
    controller.poll()
    assert controller.load(IN[1]) & ENABLE
    assert bytes(controller.in_bytes[1]).startswith(HELP)
    controller.complete_out(1, b'servo get\r')
    assert controller.call(PREFIX + 'USBOTGCDCAVAILABLE$$LONGBOOL')
    controller.event(RESET)
    assert not controller.configured()
    assert not controller.in_bytes[1]
    assert not controller.call(PREFIX + 'USBOTGCDCAVAILABLE$$LONGBOOL')
    assert (controller.load(DCFG) >> 4) & 0x7F == 0
    controller.event(ENUM_DONE)
    controller.set_address(9)
    controller.configure(1)
    assert controller.control_read(0xA1, 0x21, 0, 7) == LINE
    assert controller.cli(b'help\r') == HELP
    return dict(imageBytes=len(controller.binary),
                sha256=hashlib.sha256(controller.binary).hexdigest(),
                mmioWrites=len(controller.writes), deviceDescriptor=device.hex(),
                configurationDescriptor=descriptor.hex(), verifiedReadOnlyCommands=['help', 'servo get'])


def acknowledge_bulk_stop(controller, *, reverse_order=False):
    # Release the modeled peripheral handshakes only after earlier conditions.
    assert not controller.load(IN[0]) & ENABLE
    if reverse_order:
        nak = ('out', 'in')
    else:
        nak = ('in', 'out')
    for direction in nak:
        if direction == 'in':
            controller.registers[IN[1] + 8] |= 0x40
            base = IN[1]
        else:
            controller.rx_entry('global_nak', 0)
            base = OUT[1]
        controller.poll()
        assert controller.load(base) & DISABLE
        assert not controller.load(IN[0]) & ENABLE
    for base in (IN[1], OUT[1]) if reverse_order else (OUT[1], IN[1]):
        controller.store(base, controller.load(base) & ~(ENABLE | DISABLE))
        controller.registers[base + 8] |= 2
        controller.poll()
        if base == (IN[1] if reverse_order else OUT[1]):
            assert not controller.load(IN[0]) & ENABLE
    assert controller.events == 0


def begin_shutdown(binary):
    controller = PolledOTG(binary)
    controller.init()
    controller.event(RESET)
    controller.event(ENUM_DONE)
    controller.set_address(7)
    controller.configure(1)
    controller.complete_out(1, b'help\r')
    controller.call('UCLI6_$$_CLI6PROCESS')
    controller.poll()
    assert controller.load(IN[1]) & ENABLE and controller.load(OUT[1]) & ENABLE
    return controller


def audit_active_deconfiguration(binary):
    controller = begin_shutdown(binary)
    start = len(controller.writes)
    controller.setup(0, 9, 0)
    if not controller.load(IN[0]) & ENABLE:
        # The initial poll must not disable EP1 without seeing the NAK flags.
        assert not controller.load(IN[1]) & DISABLE
        assert not controller.load(OUT[1]) & DISABLE
        acknowledge_bulk_stop(controller)
    assert controller.complete_in(0) == b''
    assert not controller.configured()
    assert controller.load(DAINTMSK) == 0x10001
    writes = controller.writes[start:]
    status = next(i for i, (address, value) in enumerate(writes) if address == IN[0] and value & ENABLE)
    disable = {address: next((i for i, (a, v) in enumerate(writes) if a == address and v & DISABLE), None)
               for address in (IN[1], OUT[1])}
    nak_in = next((i for i, (a, v) in enumerate(writes) if a == IN[1] and v & 0x08000000
                   and not v & DISABLE), None)
    nak_out = next((i for i, (a, v) in enumerate(writes) if a == DCTL and v & 0x200), None)
    fifo_flush = next((i for i, (a, v) in enumerate(writes) if a == GRSTCTL and v == 0x60), None)
    return dict(inNAKBeforeDisable=(None not in (nak_in, disable[IN[1]])
                                    and nak_in < disable[IN[1]] < status),
                outNAKBeforeDisable=(None not in (nak_out, disable[OUT[1]])
                                     and nak_out < disable[OUT[1]] < status),
                flushTx1AfterDisable=(None not in (fifo_flush, disable[IN[1]])
                                     and disable[IN[1]] < fifo_flush < status),
                bufferedReplyBytes=len(controller.in_bytes[1]))


def verify_orderly_deconfiguration(binary):
    writes = audit_active_deconfiguration(binary)
    assert writes == dict(inNAKBeforeDisable=True, outNAKBeforeDisable=True,
                          flushTx1AfterDisable=True, bufferedReplyBytes=0), writes
    controller = begin_shutdown(binary)
    controller.setup(0, 9, 1)
    acknowledge_bulk_stop(controller, reverse_order=True)
    assert controller.complete_in(0) == b''
    assert controller.configured()
    assert controller.load(DAINTMSK) == 0x30007
    assert controller.cli(b'help\r') == HELP

    controller = begin_shutdown(binary)
    controller.setup(0, 9, 0)
    controller.setup(0x80, 8, 0, 1)
    acknowledge_bulk_stop(controller, reverse_order=True)
    assert controller.complete_in(0) == b'\x01'
    controller.complete_out(0, b'')
    assert controller.configured()
    assert controller.cli(b'help\r') == HELP

    controller = begin_shutdown(binary)
    controller.setup(0, 9, 0)
    controller.event(RESET)
    assert not controller.configured()
    assert not controller.in_bytes[1]
    controller.event(ENUM_DONE)
    controller.set_address(9)
    controller.configure(1)
    assert controller.cli(b'help\r') == HELP

    controller = begin_shutdown(binary)
    controller.setup(0, 9, 0)
    # The host can finish the original IN before the peripheral implements SNAK.
    assert controller.complete_in(1) == HELP
    controller.rx_entry('global_nak', 0)
    controller.poll()
    assert controller.load(OUT[1]) & DISABLE
    assert not controller.load(IN[0]) & ENABLE
    controller.store(OUT[1], controller.load(OUT[1]) & ~(ENABLE | DISABLE))
    controller.registers[OUT[1] + 8] |= 2
    controller.poll()
    assert controller.complete_in(0) == b''
    assert not controller.configured()

    controller = begin_shutdown(binary)
    controller.setup(0, 9, 0)
    for _ in range(98):
        controller.poll()
        assert not controller.load(IN[0]) & ENABLE
    controller.call(PREFIX + 'USBOTGCDCPROCESS')
    assert controller.load(DCTL) & 2
    assert not controller.load(IN[0]) & ENABLE
    assert not controller.configured()
    return dict(**writes, repeatedConfiguration=True, supersedingSetup=True,
                resetDuringShutdown=True, concurrentInCompletion=True, missingHandshakeTimesOut=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build-root', type=Path, default=WORK)
    parser.add_argument('--audit-active-deconfiguration', action='store_true')
    parser.add_argument('--verify-orderly-deconfiguration', action='store_true')
    args = parser.parse_args()
    scenario = audit
    if args.audit_active_deconfiguration:
        scenario = audit_active_deconfiguration
    if args.verify_orderly_deconfiguration:
        scenario = verify_orderly_deconfiguration
    evidence = {profile: scenario(args.build_root / profile / 'ServoEEPROM.bin')
                for profile in ('debug', 'release')}
    print(json.dumps(evidence, indent=2))


if __name__ == '__main__':
    main()

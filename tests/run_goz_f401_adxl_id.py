"""Verify an isolated ADXL345 DEVID read on the GozStend PA4/PA5 software bus."""

import argparse
from datetime import datetime, timezone
import json
import re
from unittest.mock import patch

import f401_flash_runner as board
import f401_ram_runner as ram
import run_delay_f401 as delay
import run_dma_config as config
from emulator_version import engine_info


ROOT = ram.ROOT
SOURCE = ROOT/'tests/fixtures/F401AdxlIdProbe.mpas'
WORK = ROOT/'build/f401-adxl-id'
GPIOA, RCC = 0x40020000, 0x40023830
SDA_OUT, SCL_OUT = (config.alias(GPIOA+20, pin) for pin in (4, 5))
SDA_IN, SCL_IN = (config.alias(GPIOA+16, pin) for pin in (4, 5))
SKIPPED = 255


class Trace:
    def __init__(self):
        self.events = []
        self.registers = {RCC: 0, GPIOA: 0xA8000000, GPIOA+4: 0, GPIOA+8: 0x0C000000, GPIOA+12: 0x64000000}
        self.count = 0

    def read(self, address, value):
        self.events.append(('read', address, 4, value))

    def write(self, address, value):
        self.events.append(('write', address, 4, value))

    def field(self, address, mask, value):
        prior = self.registers[address]
        self.read(address, prior)
        self.registers[address] = (prior & ~mask) | value
        self.write(address, self.registers[address])

    def gpio(self, output):
        self.field(RCC, 1, 1)
        self.read(RCC, 1)
        for pin in (4, 5):
            mask = 3 << (2*pin)
            if output:
                self.field(GPIOA+8, mask, 0)
                self.field(GPIOA+4, 1 << pin, 1 << pin)
            self.field(GPIOA+12, mask, 0)
            self.field(GPIOA, mask, int(output) << (2*pin))

    def wait(self):
        self.read(delay.RCC_CFGR, 0)
        if self.count == 0:
            for kind, address, width, value in (('read', delay.DEMCR, 4, 0),
                                                 ('write', delay.DEMCR, 4, 0x1000000)):
                self.events.append((kind, address, width, value))
            self.events.append(('dsb',))
            self.read(delay.CTRL, 0)
            self.write(delay.CTRL, 1)
            self.events.append(('dsb',))
        else:
            self.read(delay.DEMCR, 0x1000000)
            self.read(delay.CTRL, 1)
        self.events += delay.counts(self.count, self.count+16001)
        self.count += 16001

    def clock(self, value=1):
        self.write(SCL_OUT, 1)
        self.wait()
        self.read(SCL_IN, value)

    def start(self, clock=1):
        self.write(SDA_OUT, 1)
        self.wait()
        self.clock(clock)
        if clock:
            self.read(SDA_IN, 1)
            self.write(SDA_OUT, 0)
            self.wait()
            self.write(SCL_OUT, 0)

    def stop(self):
        self.write(SCL_OUT, 0)
        self.write(SDA_OUT, 0)
        self.wait()
        self.clock()
        self.write(SDA_OUT, 1)
        self.wait()
        self.read(SDA_IN, 1)

    def send(self, value, ack=0):
        for bit in range(7, -1, -1):
            self.write(SDA_OUT, (value >> bit) & 1)
            self.wait()
            self.clock()
            self.write(SCL_OUT, 0)
        self.write(SDA_OUT, 1)
        self.wait()
        self.clock()
        self.read(SDA_IN, ack)
        self.write(SCL_OUT, 0)

    def receive_one(self, value):
        self.write(SDA_OUT, 1)
        for bit in range(7, -1, -1):
            self.wait()
            self.clock()
            self.read(SDA_IN, (value >> bit) & 1)
            self.write(SCL_OUT, 0)
        self.wait()
        self.clock()
        self.write(SCL_OUT, 0)

    def addressed_read(self, address, value):
        self.start()
        self.send(address << 1)
        self.send(0)
        self.start()
        self.send((address << 1) | 1)
        self.receive_one(value)
        self.stop()


def simulate(out):
    results = []
    for label in ('address-53', 'address-1d', 'both-addresses-nack', 'sda-held-low', 'scl-timeout'):
        trace = Trace()
        trace.gpio(False)
        trace.read(SCL_IN, 1)
        idle = label != 'sda-held-low'
        trace.read(SDA_IN, int(idle))
        expected = [2, SKIPPED, SKIPPED, SKIPPED]
        if idle:
            trace.write(SDA_OUT, 1)
            trace.write(SCL_OUT, 1)
            trace.gpio(True)
            if label == 'address-53':
                trace.addressed_read(0x53, 0xE5)
                expected = [3, 0, SKIPPED, 0xE5]
            elif label in ('address-1d', 'both-addresses-nack'):
                trace.start()
                trace.send(0xA6, ack=1)
                trace.stop()
                if label == 'address-1d':
                    trace.addressed_read(0x1D, 0xE5)
                    expected = [3, 2, 0, 0xE5]
                else:
                    trace.start()
                    trace.send(0x3A, ack=1)
                    trace.stop()
                    expected = [3, 2, 2, SKIPPED]
            else:
                trace.start(clock=0)
                expected = [3, 7, SKIPPED, SKIPPED]
            trace.gpio(False)
        values, execution = config.observe(out, ram.RAM_TARGET, trace.events, image_name=SOURCE.stem, result_count=4)
        assert values == expected, (label, values, expected)
        results.append({'case': label, 'values': values, 'mmioEvents': len(trace.events), 'execution': execution})
    return results


def run_board(serial, image, symbols, folder):
    result_address, = [address for label, address in symbols.items() if label.endswith('_$$_RESULTS')]
    with patch.object(board, 'SERIAL', serial), patch.object(ram, 'SERIAL', serial):
        values, report = ram.run(image, symbols, result_address, 5, folder, run_ms=400)
        verify = board.call(folder, 'postprobe', '-r32', '0x40020000', 4, '-r32', '0xE000ED28', 8)
    modes = re.search(r'0x40020000\s*:\s*([0-9a-f]{8})', verify, re.I)
    faults = re.search(r'0xE000ED28\s*:\s*([0-9a-f]{8})\s+([0-9a-f]{8})', verify, re.I)
    assert modes and int(modes[1], 16) & 0xF00 == 0
    assert faults and tuple(int(value, 16) for value in faults.groups()) == (0, 0)
    assert values[4] == 0x600D0099, values
    report.update(values=values, evidence=folder.relative_to(ROOT).as_posix(), postprobeLogSha256=ram.sha(folder/'postprobe.log'),
                  status='sensor-confirmed' if values[3] == 0xE5 else 'sensor-unconfirmed', pinsRestoredToInput=True)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--probe-serial', help='Run the verified release SRAM image on this authorized F401')
    args = parser.parse_args()
    if args.probe_serial and not re.fullmatch(r'[0-9A-Fa-f]{24}', args.probe_serial):
        parser.error('expected a 24-character hexadecimal ST-Link serial')
    report = {'createdUtc': datetime.now(timezone.utc).isoformat(), 'emulator': engine_info(), 'images': [],
              'sourceSha256': ram.sha(SOURCE)}
    for profile in ('debug', 'release'):
        out = WORK/profile
        image, symbols, _ = ram.build(SOURCE, [], out, profile, libraries=['gpio-f401', 'delay-f401'])
        report['images'].append({'profile': profile, 'binSha256': ram.sha(image), 'cases': simulate(out),
                                 'disasmSha256': ram.sha(out/f'{SOURCE.stem}.disasm.txt')})
    if args.probe_serial:
        folder = WORK/'board'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        report['hardware'] = run_board(args.probe_serial.upper(), image, symbols, folder)
    (ROOT/'reports/goz-f401-adxl-id.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print('ADXL345 probe emulator cases:', sum(len(item['cases']) for item in report['images']))
    if 'hardware' in report:
        print('Board SDA/SCL, 0x53 status, 0x1D status, DEVID, marker:', report['hardware']['values'])


if __name__ == '__main__':
    main()

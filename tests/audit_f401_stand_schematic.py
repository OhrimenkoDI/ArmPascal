"""Verify the I2C wiring of the user-supplied F401 DipTrace schematic."""

import argparse
import hashlib
import json
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]


def blocks(text, indent, kind, header):
    line_pattern = rf'^{" "*indent}\({kind} {header}\n(.*?)^{" "*indent}\)'
    return list(re.finditer(line_pattern, text, re.M | re.S))


def field(text, name):
    return re.search(rf'\({name} ([^\n]+)\)', text)[1].strip('"')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('schematic', type=Path)
    path = parser.parse_args().schematic
    data = path.read_bytes()
    schematic = data.decode('cp1251').replace('\r\n', '\n')
    assert schematic.startswith('(Source "DipTrace-Schematic" ')
    parts = {int(field(m[3], 'Number')): m for m in blocks(schematic, 4, 'Part', r'"([^"\n]*)" "([^"\n]*)"')}
    nets = {m[1]: m for m in blocks(schematic, 4, 'Net', r'"([^"\n]*)"')}
    pins = {}
    for name in ('AC-SCL', 'AC-SDA', 'DTR', 'STM+3.3V'):
        net = nets[name]
        members = re.search(r'^      \(Parts\n(.*?)^      \)', net[2], re.M | re.S)[1]
        pins[name] = []
        for part_id, pin_id in re.findall(r'\(pt (\d+) (\d+)\)', members):
            part = parts[int(part_id)]
            pin, = blocks(part[3], 8, 'Pin', rf'{pin_id} [^\n]*')
            pins[name].append({'ref': part[2], 'part': part[1], 'pin': field(pin[1], 'Name'),
                               'pinNumber': field(pin[1], 'StringNumber')})
    expected = {'AC-SCL': {('DD3', 'SCL'), ('DD5', 'A5'), ('R4', '1')},
                'AC-SDA': {('DD3', 'SDA'), ('DD5', 'A4'), ('R5', '1')},
                'DTR': {('DD5', 'B8'), ('U103', 'VoA')}}
    for net, members in expected.items():
        assert {(item['ref'], item['pin']) for item in pins[net]} == members, (net, pins[net])
    pullups = {(item['ref'], item['pin'], item['part']) for item in pins['STM+3.3V'] if item['ref'] in ('R4', 'R5')}
    assert pullups == {('R4', '2', '2 кОм 1206'), ('R5', '2', '2 кОм 1206')}
    b9, = [pin for pin in blocks(parts[17][3], 8, 'Pin', r'\d+ [^\n]*') if field(pin[1], 'Name') == 'B9']
    assert field(b9[1], 'NetNumber') == '-1'
    report = {'status': 'passed static wiring audit', 'schematic': str(path), 'sha256': hashlib.sha256(data).hexdigest(),
              'netLines': {name: 1 + schematic.count('\n', 0, nets[name].start()) for name in expected},
              'netEndpoints': {name: pins[name] for name in expected}, 'pullupSupplyNet': 'STM+3.3V',
              'pullups': [{'ref': ref, 'pin': pin, 'value': value} for ref, pin, value in sorted(pullups)],
              'pb9Connected': False}
    (ROOT/'reports/f401-stand-schematic-audit.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print('DipTrace: ADXL345 SCL=PA5, SDA=PA4; PB8=DTR, PB9 unconnected.')


if __name__ == '__main__':
    main()

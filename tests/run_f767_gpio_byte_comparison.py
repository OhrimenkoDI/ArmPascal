"""Verify a proved Byte comparison written through an imported F767 GPIO alias."""

import argparse
from contextlib import contextmanager
import json
import re
from unittest.mock import patch

import apc
import arm_emulator as arm
import compare_targets as native
import run_record_strings as native_execution
from compat.corpus import sha, verify_snapshot
from compat.project import read_source
from compat.targets import get_target
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ


WORK = native.ROOT / 'build/f767-gpio-byte-comparison'
PROJECT = native.ROOT / 'legacy-snapshots/autonomy-20261206/GOZ-Shuttle'
SOURCE = PROJECT / 'Navi/uDriveFunMit.mpas'
TARGET = get_target('STM32F767ZI')
MARKER = 0x600D00A8
PORTS = (0x40020C14, 0x40020414, 0x40020014)
BITS = (15, 9, 15)
SEEDS = (0x5AA50011, 0xA55A0300, 0xC33C3333)
DIRECTIONS = (0, 1, 128, 255)
LAYOUT = [84, 2]
START, STOP = 0x39600000, 0x39610000
EXPECTED = LAYOUT + [marker+index for index in range(len(DIRECTIONS)) for marker in (START,STOP)]


def expected_trace(address):
    trace = []
    for direction in DIRECTIONS:
        for port, bit, seed, compare in zip(PORTS,BITS,SEEDS,(0,1,0)):
            trace.extend([('read', address, 1, direction), ('read', port, 4, seed),
                          ('write', port, 4, (seed & ~(1 << bit)) | ((direction==compare) << bit))])
    return trace


def fixtures():
    text, _ = read_source(SOURCE)
    layout = re.search(r'(?ims)^[ \t]*tspeedRampData\s*=\s*record\b.*?^[ \t]*end\s*;', text)[0]
    layout = '\n'.join(line.split('//')[0].rstrip() for line in layout.splitlines())
    body = []
    for index, direction in enumerate(DIRECTIONS):
        start = 2 + 2 * index
        body.extend([f'  SpeedState.Direction:={direction};', f'  Results[{start}]:=${START+index:08X};',
                     '  ApplyDirection(SpeedState);', f'  Results[{start+1}]:=${STOP+index:08X};'])
    entry_code = '\n'.join(body)
    sources = {
        'DirectionPinOwner.mpas': '''unit DirectionPinOwner;
var SourceA:sbit at GPIOD_ODR.15;
    SourceB:sbit at GPIOB_ODR.9;
    SourceC:sbit at GPIOA_ODR.15;
implementation
end.
''',
        'ByteDirectionProbe.mpas': f'''program ByteDirectionProbe;
uses DirectionPinOwner;
const ForwardValue=0;
      BackwardValue=1;
type
{layout}
var SpeedState:tspeedRampData;
    DirectionA:sbit at SourceA;
    DirectionB:sbit at SourceB;
    DirectionC:sbit at SourceC;
    Results:array[0..{len(EXPECTED)}] of DWord;
procedure ApplyDirection(var State:tspeedRampData);
begin
  DirectionA:=(State.Direction=ForwardValue);
  DirectionB:=(State.Direction=BackwardValue);
  DirectionC:=(SpeedState.Direction=0);
end;
begin
  Results[0]:=SizeOf(SpeedState);
  Results[1]:=DWord(@SpeedState.Direction)-DWord(@SpeedState);
{entry_code}
  Results[{len(EXPECTED)}]:=${MARKER:08X};
  while true do;
end.
''',
    }
    folder = WORK / 'inputs'
    folder.mkdir(parents=True, exist_ok=True)
    for name, source in sources.items():
        path = folder / name
        data = source.replace('\n', '\r\n').encode('ascii')
        if path.exists():
            assert path.read_bytes() == data, path
        else:
            path.write_bytes(data)
    return folder / 'ByteDirectionProbe.mpas', folder / 'DirectionPinOwner.mpas'


@contextmanager
def watch(emulator, results, record):
    original = emulator.Uc
    address = record+LAYOUT[1]
    begins = {results+4*(2+2*i): START+i for i in range(len(DIRECTIONS))}
    ends = {results+4*(3+2*i): STOP+i for i in range(len(DIRECTIONS))}
    trace = []

    def factory(*args):
        cpu = original(*args)
        execute = cpu.emu_start
        active = False

        def hook(uc, operation, addr, width, value, _):
            nonlocal active
            write = operation != UC_MEM_READ
            if write and width==4 and begins.get(addr)==value:
                for port, word in zip(PORTS,SEEDS):
                    uc.mem_write(port, word.to_bytes(4, 'little'))
                active = True
            if write and width==4 and ends.get(addr)==value:
                active = False
            if active and (addr==address or 0x40000000<=addr<0x60000000 or 0xE0000000<=addr<0xF0000000):
                if not write:
                    value = int.from_bytes(uc.mem_read(addr,width),'little')
                trace.append(('write' if write else 'read',addr,width,value))

        def start(*args, **kwargs):
            cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE,hook)
            return execute(*args, **kwargs)

        cpu.emu_start = start
        return cpu

    with patch.object(emulator, 'Uc', factory):
        yield trace
    assert trace == expected_trace(address), trace


def run_native(entry, owner):
    with patch.object(native, 'WORK', WORK / 'native'):
        compiler = native.prepare_native(TARGET)
        out, result = native.build_native(compiler,TARGET,entry,[owner])
        symbols = {row['name']:row['address'] for row in result['symbols']}
        with watch(native_execution,symbols['_Results'],symbols['_SpeedState']) as trace:
            values = native_execution.native_values(out,result,TARGET,compiler,entry.stem,len(EXPECTED),MARKER)
    assert values == EXPECTED, values
    return {'values': values,'trace': trace,'binSha256': result['sha256'],
            'listingSha256': sha(out / (entry.stem + '.lst'))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native-only', action='store_true')
    args = parser.parse_args()
    snapshot = verify_snapshot(PROJECT)
    entry, owner = fixtures()
    report = {'target': TARGET.name, 'inputSha256': {path.name:sha(path) for path in (SOURCE,entry,owner)},
              'mPARM': run_native(entry,owner), 'profiles': {}, 'hardwareTested': False}
    if not args.native_only:
        for profile in ('debug', 'release'):
            out = WORK / profile
            result = apc.build(entry,[owner],out,profile,target=TARGET.name)
            symbols = (out / (entry.stem + '.symbols.txt')).read_text().splitlines()

            def resolve(name):
                address, = (int(parts[0],16) for line in symbols
                            if len(parts := line.split())==3 and parts[2].endswith('_$$_'+name))
                return address

            with watch(arm,resolve('RESULTS'),resolve('SPEEDSTATE')) as trace:
                values, _ = arm.execute_target(out,entry.stem,len(EXPECTED),MARKER,TARGET)
            assert values == EXPECTED, (profile, values)
            report['profiles'][profile] = {'values': values,'trace': trace,'binSha256': result['sha256'],
                                          'disassemblySha256': sha(out / (entry.stem + '.disasm.txt'))}
    assert snapshot == verify_snapshot(PROJECT)
    (WORK / 'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()

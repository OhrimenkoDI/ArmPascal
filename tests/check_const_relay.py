"""Trace an imported string constant through two VAR calls on the Cortex-M7 model."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tmp/testdeps')]
import apc
import compare_targets as native
from compat.targets import get_target
from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE,
                     UC_MODE_MCLASS, UC_MODE_THUMB, UC_PROT_EXEC, UC_PROT_READ)
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP, UC_ARM_REG_XPSR

NAME = 'ConstRelay'
MARKER = 0x60131549
TARGET = get_target('STM32H743VI')
VERSION = b'Rel-001'
EXPECTED = [len(VERSION), *VERSION, 1, ord('Z')]
HEADER = 'function Observe(var InputText: string[80]; var VersionText: string[80]): Boolean;'
SOURCES = {
    'Values': """unit Values;
const Origin = 'Rel-001';
implementation
end.
""",
    'Measure': f"""unit Measure;
var Saved: array[0..9] of DWord;
{HEADER}
implementation
procedure Collect(var Text: string[80]; Token: DWord; Status: Byte);
var I: Word;
begin
  Saved[0]:=strlen(Text);
  for I:=0 to strlen(Text)-1 do Saved[1+I]:=Text[I];
end;
{HEADER}
begin
  Collect(VersionText, 0, 0);
  InputText[0]:='Z';
  Result:=True;
end;
end.
""",
    'Client': """unit Client;
uses Values, Measure;
procedure RunProbe;
implementation
const Version=Origin;
var Buf:string[80];
procedure RunProbe;
begin
  Buf:='ABC';
  if Observe(Buf,Version) then Saved[8]:=1;
  Saved[9]:=Buf[0];
end;
end.
""",
    NAME: """program ConstRelay;
uses Client, Measure;
var Results:array[0..10] of DWord;
    I:Word;
begin
  RunProbe;
  for I:=0 to 9 do Results[I]:=Saved[I];
  Results[10]:=$60131549;
  while true do;
end.
""",
}


def addresses(out, image, legacy):
    if legacy:
        names = {s['name']: s['address'] for s in image['symbols']}
        return names['_Observe'], names['Measure_Collect'], names['_Results']
    names = {fields[2]: int(fields[0], 16) for line in (out/(NAME+'.symbols.txt')).read_text().splitlines()
             if len(fields := line.split()) == 3}
    observe, = [v for k, v in names.items() if k.startswith('MEASURE_$$_OBSERVE$')]
    collect, = [v for k, v in names.items() if k.startswith('MEASURE_$$_COLLECT$')]
    results, = [v for k, v in names.items() if k.endswith('_$$_RESULTS')]
    return observe, collect, results


def trace(out, image, first_value, compiler=None):
    data = (out/(NAME+'.bin')).read_bytes()
    digest = sha256(data).hexdigest()
    assert image['sha256'] == digest
    observe, collect, results = addresses(out, image, compiler is not None)
    config = native.machine(TARGET, compiler)
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(config['cpuModel'])
    for base, size in config['regions']:
        cpu.mem_map(base, size)
    for base, size in config['ramRegions']:
        cpu.mem_write(base, b'\xa5'*size)
    flash = config['flashBase']
    cpu.mem_write(flash, data)
    cpu.mem_protect(flash, config['regions'][0][1], UC_PROT_READ | UC_PROT_EXEC)
    sp, reset = struct.unpack_from('<II', data)
    cpu.reg_write(UC_ARM_REG_SP, sp)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    calls, reads = [], []
    expected = VERSION+b'\0'

    def entry(machine, pc, _width, _user):
        r0, r1 = machine.reg_read(UC_ARM_REG_R0), machine.reg_read(UC_ARM_REG_R1)
        if pc == observe:
            assert not calls
            assert any(base <= r0 and r0+81 <= base+size for base, size in config['ramRegions'])
            assert machine.mem_read(r0, len(first_value)) == first_value
            assert flash <= r1 and r1+len(expected) <= flash+len(data), hex(r1)
            assert machine.mem_read(r1, len(expected)) == expected
        else:
            assert len(calls) == 1 and calls[0][1] == r0
        calls.append((r0, r1))

    def read(_machine, _access, address, width, _value, _user):
        if len(calls) == 2:
            offset = address-calls[0][1]
            if 0 <= offset < len(expected):
                reads.append((offset, width))

    def finish(machine, _access, address, width, value, _user):
        if address == final and width == 4 and value == MARKER:
            machine.emu_stop()

    for address in (observe, collect):
        cpu.hook_add(UC_HOOK_CODE, entry, begin=address, end=address)
    cpu.hook_add(UC_HOOK_MEM_READ, read, begin=flash, end=flash+len(data)-1)
    final = results+len(EXPECTED)*4
    cpu.hook_add(UC_HOOK_MEM_WRITE, finish, begin=final, end=final+3)
    cpu.emu_start(reset, 0, count=2_000_000)
    assert len(calls) == 2
    assert {i for offset, width in reads for i in range(offset, offset+width)} == set(range(len(expected))), reads
    first, second = calls[0]
    assert cpu.mem_read(first, len(first_value)) == b'Z'+first_value[1:]
    assert cpu.mem_read(second, len(expected)) == expected
    values = list(struct.unpack('<11I', cpu.mem_read(results, 44)))
    assert values == EXPECTED+[MARKER], values
    return dict(sha256=digest, bytes=len(data), values=values[:-1], first=hex(first), second=hex(second),
                forwarded=hex(calls[1][0]), readOffsetsAndWidths=reads,
                observePC=hex(observe), collectPC=hex(collect))


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument('--mparm-copy', action='store_true', help='Also verify a local mPARM copy')
    options.add_argument('--mparm-only', action='store_true', help='Only verify the mPARM reference')
    args = parser.parse_args()
    root = Path(tempfile.mkdtemp(prefix='relay-tests-', dir=ROOT/'build'))
    print(root, flush=True)
    report = dict(target=TARGET.name, hardwareTested=False, oracle=EXPECTED, cases={})
    if args.mparm_copy or args.mparm_only:
        native.WORK = root/'native'
        compiler = native.prepare_native(TARGET)
    for case in ('plain', 'concat'):
        work = root/case
        work.mkdir()
        sources = SOURCES.copy()
        first = b'ABC\0'
        if case == 'concat':
            sources['Client'] = sources['Client'].replace("Buf:='ABC';", "Buf:='ABC'+Version;")
            first = b'ABC'+VERSION+b'\0'
        hashes, images = {}, {}
        for name, text in sources.items():
            path = work/(name+'.mpas')
            blob = text.replace('\n','\r\n').encode('ascii')
            path.write_bytes(blob)
            hashes[path.name] = sha256(blob).hexdigest()
        source = work/(NAME+'.mpas')
        units = [work/(name+'.mpas') for name in sources if name != NAME]
        if args.mparm_copy or args.mparm_only:
            native.WORK = work/'native'
            out, image = native.build_native(compiler, TARGET, source, units, options=('-SSA','-O11111114'),
                                             libraries=('__Lib_String.emcl',))
            images['mPARM'] = trace(out, image, first, compiler)
        if not args.mparm_only:
            for mode in ('debug', 'release'):
                out = work/mode
                image = apc.build(source, units, out, mode, target=TARGET.name)
                images[mode] = trace(out, image, first)
        report['cases'][case] = dict(sources=hashes, images=images)
        for label, item in images.items():
            print(case, label, item['second'], len(item['readOffsetsAndWidths']), item['values'], flush=True)
    (root/'verified.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()

"""Trace RAM reads, two scalar pointers and the value passed to each memcpy."""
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
                     UC_MEM_READ, UC_MODE_MCLASS, UC_MODE_THUMB, UC_PROT_EXEC, UC_PROT_READ)
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_SP,
                               UC_ARM_REG_XPSR, UC_ARM_REG_LR)

TARGET = get_target('STM32H743VI')
NAME = 'AddressProbe'
MARKER = 0x60131600
BLOCK = bytes.fromhex('cd ab 34 12 30 20 10 f0')
EXPECTED = [BLOCK[0], int.from_bytes(BLOCK[:4], 'little'), *struct.unpack('<II', BLOCK)]
SOURCE = """program AddressProbe;
var Results: array[0..4] of DWord;
    Block: array[0..1] of DWord;
function GetAddress(Key:Byte):DWord;
begin
  Result:=DWord(@Block[0]);
end;
procedure Probe(Address:DWord);
var P:^Byte; Q:^DWord; V,W:DWord;
begin
  P:=Address;
  Q:=Address;
  memcpy(@V,Address,4);
  memcpy(@W,GetAddress(0)+4,4);
  Results[0]:=P^;
  Results[1]:=Q^;
  Results[2]:=V;
  Results[3]:=W;
end;
begin
  Block[0]:=$1234ABCD;
  Block[1]:=$F0102030;
  Probe(GetAddress(0));
  Results[4]:=$60131600;
  while true do;
end.
"""
NAMED = (SOURCE.replace('program AddressProbe;', 'program AddressProbe;\nconst Size=4;')
         .replace('V,W:DWord;', 'V,W:DWord; Key:Byte;')
         .replace('  memcpy(@W,GetAddress(0)+4,4);', '  Key:=37;\n  memcpy(@W,GetAddress(Key)+Size,4);'))


def addresses(out, image, legacy):
    if legacy:
        names = {s['name']: s['address'] for s in image['symbols']}
        return [names[k] for k in ('_Block', '_Results', '_GetAddress', '_Probe', '_memcpy')]
    names = {fields[2]: int(fields[0], 16) for line in (out/(NAME+'.symbols.txt')).read_text().splitlines()
             if len(fields := line.split()) == 3}
    storage = []
    for token in ('BLOCK', 'RESULTS'):
        address, = [v for k, v in names.items() if k.endswith('_$$_'+token)]
        storage.append(address)
    functions = []
    for token in ('GETADDRESS', 'PROBE', 'MIKROMEMCPY'):
        address, = [v for k, v in names.items() if '_$$_'+token+'$' in k]
        functions.append(address)
    return storage+functions


def trace(out, image, key, compiler=None):
    raw = (out/(NAME+'.bin')).read_bytes()
    digest = sha256(raw).hexdigest()
    assert digest == image['sha256']
    block, results, getter, probe, copy = addresses(out, image, compiler is not None)
    config = native.machine(TARGET, compiler)
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(config['cpuModel'])
    for base, size in config['regions']:
        cpu.mem_map(base, size)
    for base, size in config['ramRegions']:
        cpu.mem_write(base, b'\xa5'*size)
    flash = config['flashBase']
    cpu.mem_write(flash, raw)
    cpu.mem_protect(flash, config['regions'][0][1], UC_PROT_READ | UC_PROT_EXEC)
    sp, reset = struct.unpack_from('<II', raw)
    cpu.reg_write(UC_ARM_REG_SP, sp)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    calls, copies, direct = [], [], []
    active = None

    def in_ram(addr, count):
        return any(base <= addr and addr+count <= base+size for base, size in config['ramRegions'])

    assert in_ram(block, 8) and in_ram(results, 20)

    def entry(machine, pc, _width, _user):
        nonlocal active
        if active and pc == active['resumePC']:
            assert active['reads'] == [(i, 1) for i in range(4)], active
            assert active['writes'] == [(i, 1) for i in range(4)], active
            assert machine.mem_read(active['dest'], 4) == machine.mem_read(active['src'], 4)
            active = None
        if pc not in (getter, probe, copy):
            return
        assert active is None
        r0, r1, r2 = (machine.reg_read(reg) for reg in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2))
        if pc == getter:
            calls.append(('GetAddress', r0 & 255))
        elif pc == probe:
            calls.append(('Probe', r0))
        else:
            assert r1 == block+4*len(copies) and r2 == 4 and in_ram(r0, 4), (r0, r1, r2)
            assert r0+4 <= block or block+8 <= r0
            assert r0+4 <= results or results+20 <= r0
            calls.append(('memcpy', r1))
            active = dict(src=r1, dest=r0, count=r2, reads=[], writes=[],
                          resumePC=machine.reg_read(UC_ARM_REG_LR) & ~1)
            copies.append(active)

    def memory(machine, access, address, width, value, _user):
        if access != UC_MEM_READ and address == results+16 and width == 4 and value == MARKER:
            machine.emu_stop()
        if not calls:
            return
        if block <= address < block+8:
            assert access == UC_MEM_READ
            if active:
                active['reads'].append((address-active['src'], width))
            else:
                direct.append((address-block, width))
        if active and active['dest'] <= address < active['dest']+4:
            assert access != UC_MEM_READ
            active['writes'].append((address-active['dest'], width))

    cpu.hook_add(UC_HOOK_CODE, entry)
    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, memory)
    cpu.emu_start(reset, 0, count=2_000_000)
    assert active is None and len(copies) == 2
    assert abs(copies[1]['dest']-copies[0]['dest']) >= 4
    expected = [('GetAddress', 0), ('Probe', block), ('memcpy', block),
                ('GetAddress', key), ('memcpy', block+4)]
    assert calls == expected, calls
    assert sorted(direct) == [(0, 1), (0, 4)], direct
    assert cpu.mem_read(block, 8) == BLOCK
    values = list(struct.unpack('<5I', cpu.mem_read(results, 20)))
    assert values == EXPECTED+[MARKER], values
    return dict(sha256=digest, bytes=len(raw), values=values[:-1], block=block, calls=calls,
                copies=copies, pointerReads=direct, getAddressPC=getter, memcpyPC=copy)


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument('--mparm-copy', action='store_true', help='Also verify a local mPARM copy')
    options.add_argument('--mparm-only', action='store_true', help='Verify the mPARM reference only')
    args = parser.parse_args()
    root = Path(tempfile.mkdtemp(prefix='address-values-', dir=ROOT/'build'))
    print(root, flush=True)
    report = dict(target=TARGET.name, hardwareTested=False, oracle=EXPECTED, cases={})
    if args.mparm_copy or args.mparm_only:
        native.WORK = root/'native'
        compiler = native.prepare_native(TARGET)
    for case, source, key in [('literal', SOURCE, 0), ('named', NAMED, 37)]:
        work = root/case
        work.mkdir()
        path = work/(NAME+'.mpas')
        data = source.replace('\n','\r\n').encode('ascii')
        path.write_bytes(data)
        images = {}
        if args.mparm_copy or args.mparm_only:
            native.WORK = work/'native'
            out, image = native.build_native(compiler, TARGET, path, [], options=('-SSA','-O11111114'),
                                             libraries=('__Lib_String.emcl',))
            images['mPARM'] = trace(out, image, key, compiler)
        if not args.mparm_only:
            for mode in ('debug', 'release'):
                out = work/mode
                image = apc.build(path, [], out, mode, target=TARGET.name)
                images[mode] = trace(out, image, key)
        report['cases'][case] = dict(sourceSha256=sha256(data).hexdigest(), images=images)
        for label, item in images.items():
            print(case, label, hex(item['block']), item['calls'], item['values'], flush=True)
    (root/'verified.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()

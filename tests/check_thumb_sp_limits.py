"""D195. Verify every Thumb-1 SP word offset and narrow transfers via a low register."""
import argparse
import json
from pathlib import Path
import struct
import tempfile
from unittest.mock import patch

import check_abi_rtl as bench
import check_g030_cli as sample
from check_thumb_frame import call

REV = '228bf6eda4375511ac28d53416aff5152e290b4b'
COMPILER = 'f3cdff2cdf5744ab82022854e3653007c9f90e897b76f553a069f54be9014ccf'


def cases():
    for load, op in [(True, 'ldr'), (False, 'str')]:
        for index in range(256):
            yield op+str(index), load, 4, index*4, f'{op} r0,[sp,#{index*4}]', [(0x9800 if load else 0x9000) | index]
        for width, suffix, base in [(1, 'b', 0x7008), (2, 'h', 0x8008)]:
            for index in range(32):
                asm = f'mov r1,sp\n  {op}{suffix} r0,[r1,#{index*width}]'
                code = [0x4669, base | (0x0800 if load else 0) | (index << 6)]
                yield op+suffix+str(index), load, width, index*width, asm, code


def program():
    lines = ['program EabiHeap;', '{$mode objfpc}{$H-}', 'var Output:Pointer; Index:Word;']
    refs = []
    for name, _, _, _, asm, _ in cases():
        name = 'Test'+name
        lines.extend([f'function {name}(X:LongWord):LongWord; cdecl; assembler; nostackframe;',
                      'asm', '  '+asm, 'end;'])
        refs.append('@'+name)
    # Link the functions without ever transferring control from main to a store probe.
    lines.extend([f'const Table:array[0..{len(refs)-1}] of Pointer=(', ',\n'.join(refs), ');',
                  'begin Output:=Table[Index]; while True do; end.'])
    return '\n'.join(lines)+'\n'


def execute(target, out):
    image = (out/'image.bin').read_bytes()
    syms = {fields[2].split('_$$_TEST')[1].split('$')[0]: int(fields[0], 16)
            for line in (out/'symbols.txt').read_text().splitlines()
            if len(fields := line.split()) == 3 and fields[2].startswith('P$EABIHEAP_$$_TEST')}
    a = bench.arm
    cpu = bench.Uc(bench.UC_ARCH_ARM, bench.UC_MODE_THUMB | bench.UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(a.UC_CPU_ARM_CORTEX_M0)
    cpu.mem_map(target.flash_base, target.flash_bytes)
    cpu.mem_map(target.ram_base, target.ram_bytes)
    cpu.mem_write(target.flash_base, image)
    sp, stop = target.stack_top-2048, target.flash_base+target.flash_bytes-8
    frame = bytes((i*71+5) % 256 for i in range(1040))
    value = 0x1234ABCD
    checked = 0
    for name, load, width, offset, _, code in cases():
        addr = syms[name.upper()]
        encoded = struct.pack('<'+'H'*(len(code)+1), *code, 0x4770)
        assert cpu.mem_read(addr, len(encoded)) == encoded, (name, cpu.mem_read(addr, 8).hex(), encoded.hex())
        cpu.mem_write(sp-8, frame)
        cpu.reg_write(a.UC_ARM_REG_XPSR, 1 << 24)
        cpu.reg_write(a.UC_ARM_REG_SP, sp)
        cpu.reg_write(a.UC_ARM_REG_LR, stop | 1)
        cpu.reg_write(a.UC_ARM_REG_R0, value)
        for i in range(4, 12):
            cpu.reg_write(a.UC_ARM_REG_R0+i, 0x70000000+i)
        cpu.emu_start(addr | 1, stop, count=4)
        assert cpu.reg_read(a.UC_ARM_REG_PC) == stop and cpu.reg_read(a.UC_ARM_REG_SP) == sp
        assert all(cpu.reg_read(a.UC_ARM_REG_R0+i) == 0x70000000+i for i in range(4, 12))
        expected = bytearray(frame)
        part = slice(8+offset, 8+offset+width)
        result = value
        if load:
            result = int.from_bytes(expected[part], 'little')
        else:
            expected[part] = value.to_bytes(4, 'little')[:width]
        assert cpu.reg_read(a.UC_ARM_REG_R0) == result and cpu.mem_read(sp-8, len(frame)) == expected, name
        checked += 1
    assert checked == 640
    return dict(calls=checked, size=len(image), sha256=bench.sha(out/'image.bin'),
                disassembly=bench.sha(out/'disasm.txt'))


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--rtl', type=Path, required=True)
    args = parser.parse_args()
    exe, units = args.compiler.resolve(), args.rtl.resolve()
    assert bench.sha(exe) == COMPILER
    work = Path(tempfile.mkdtemp(prefix='sp-limits-', dir=bench.ROOT/'build'))
    print(work, flush=True)
    with patch.multiple(sample, REV=REV, COMPILER=COMPILER):
        sample.prepare(work/'src', exe)
    import apc
    from compat.rtl import ensure_compact_rtl
    from compat.targets import get_target
    target = get_target(sample.CPU)
    bench.cli(exe, target.name, '--verify', units)
    gnu = bench.rtl['gnu_tools'](None)
    default = ensure_compact_rtl(apc.backend())
    config = work/'implicit'
    config.mkdir()
    flags = ['-n', '-Tembedded', '-CpARMV6M', '-CfSOFT', '-FD'+str(gnu), '-XParm-none-eabi-', '-Fu'+str(default)]
    (config/'compiler-args.json').write_text(json.dumps(flags))
    results = dict(compiler=COMPILER, revision=REV, hardwareTested=False, cases={})
    for abi, folder in [('explicit', units), ('implicit', config)]:
        for mode in ('debug', 'release'):
            out = bench.link(exe, folder, work/abi/'heap', target, mode, gnu)
            entry = call(out, target, 'SETMEMORYMANAGER', [target.ram_base+0x800], None)
            with patch.object(bench, 'SOURCE', program()):
                out = bench.link(exe, folder, work/abi/'offsets', target, mode, gnu)
            checks = execute(target, out)
            print(abi, mode, checks, flush=True)
            results['cases'][abi+'-'+mode] = dict(heap=entry, offsets=checks)
    (work/'verified.json').write_text(json.dumps(results, indent=2)+'\n')


if __name__ == '__main__':
    main()

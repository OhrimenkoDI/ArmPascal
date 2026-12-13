"""Verify H7 transfer-complete aliases against independent status word samples."""
import json
from pathlib import Path
import re
import struct
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tmp/testdeps')]
import apc
import arm_emulator as model
from compat.targets import get_target

LIBS = ['uart-dma-registers-h7']
NAME = 'StatusRead'
MARKER = 0x600D6130


def source():
    statements = []
    stimuli = []
    for address, register, first in [(0x40020000, 'DMA1_LISR', 0), (0x40020004, 'DMA1_HISR', 4),
                                     (0x40020400, 'DMA2_LISR', 0), (0x40020404, 'DMA2_HISR', 4)]:
        for i, mask in enumerate((0x20, 0x800, 0x200000, 0x8000000)):
            flag = f'TCIF{first+i}_{register}_bit'
            for word in (mask, 0xffffffff ^ mask):
                statements.append(f'  if {flag} <> 0 then Results[{len(stimuli)}]:=1;')
                stimuli.append((address, word))
    return '\n'.join([f'program {NAME};', 'var Results: array[0..32] of DWord;', 'begin',
                      *statements, '  Results[32]:=$600D6130;', '  while true do;', 'end.', '']), stimuli


def execute(target, out, stimuli):
    asm = (out/(NAME+'.disasm.txt')).read_text()
    calls = re.findall(r'(?im)^\s*[0-9a-f]+:.*\bbl\s+\w+ <[^>]*__APCVOLATILELOAD32[^>]*>', asm)
    assert len(calls) == len(stimuli), len(calls)
    reads = []
    start = model.Uc.emu_start

    def feed(machine, _, address, size, value, user):
        expected, word = stimuli[len(reads)]
        assert address == expected and size == 4, (address, expected, size)
        machine.mem_write(address, struct.pack('<I', word))
        reads.append((address, word))

    def instrument(cpu, *args, **kwargs):
        cpu.hook_add(model.UC_HOOK_MEM_READ, feed, begin=0x40020000, end=0x40020fff)
        return start(cpu, *args, **kwargs)

    with patch.object(model.Uc, 'emu_start', instrument):
        results, stats = model.execute_target(out, NAME, 32, MARKER, target)
    assert reads == stimuli and results == [1, 0]*16, (reads, results)
    assert len(stats['mmio']) == 32 and all(e['operation'] == 'read' for e in stats['mmio'])
    return dict(reads=reads, calls=len(calls))


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    root = Path(tempfile.mkdtemp(prefix='tcif-', dir=ROOT/'build'))
    print(root, flush=True)
    path = root/(NAME+'.mpas')
    code, stimuli = source()
    path.write_bytes(code.replace('\n','\r\n').encode('ascii'))
    results = {'hardwareTested': False}
    for chip in ('STM32H743VI', 'STM32H723ZG'):
        for mode in ('debug', 'release'):
            out = root/chip/mode
            built = apc.build(path, [], out, mode, target=chip, libraries=LIBS)
            item = execute(get_target(chip), out, stimuli)
            item['sha256'] = built['sha256']
            results[chip+'-'+mode] = item
    (root/'verified.json').write_text(json.dumps(results, indent=2)+'\n')


if __name__ == '__main__':
    main()

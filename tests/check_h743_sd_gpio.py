"""Trace selected GPIO aliases in neutral code, in the Cortex-M7 model only."""
import json
from pathlib import Path
import struct
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tmp/testdeps')]
import apc
import arm_emulator as model
from compat.targets import get_target

SOURCE = """program ProbeBits;
var Results: array[0..1] of DWord;
begin
  MODE130_GPIOC_MODER_bit := 0;
  MODE131_GPIOC_MODER_bit := 1;
  PUPD130_GPIOC_PUPDR_bit := 1;
  PUPD131_GPIOC_PUPDR_bit := 0;
  Results[0] := 17;
  Results[1] := $60131531;
  while true do;
end.
"""
TARGET = get_target('STM32H743VI')
MODER, PUPDR = 0x58020800, 0x5802080C
WORD = struct.Struct('<I')


def trace(out, initial):
    events = []
    start = model.Uc.emu_start

    def observe(cpu, operation, address, width, value, user):
        events.append((address, width, None if operation == model.UC_MEM_READ else value))

    def instrument(cpu, *args, **kwargs):
        cpu.mem_map(0x58020000, 0x1000)
        cpu.mem_write(MODER, WORD.pack(initial))
        cpu.mem_write(PUPDR, WORD.pack(initial))
        cpu.hook_add(model.UC_HOOK_MEM_READ | model.UC_HOOK_MEM_WRITE, observe,
                     begin=0x58020000, end=0x58020fff)
        return start(cpu, *args, **kwargs)

    with patch.object(model.Uc, 'emu_start', instrument):
        result, _ = model.execute_target(out, 'ProbeBits', 1, 0x60131531, TARGET)
    expected = []
    for address, first, final in [(MODER, initial & 0xFBFFFFFF, (initial & 0xF3FFFFFF) | 0x08000000),
                                  (PUPDR, initial | 0x04000000, (initial & 0xF3FFFFFF) | 0x04000000)]:
        expected.extend([(address, 4, None), (address, 4, first), (address, 4, None), (address, 4, final)])
    assert result == [17] and events == expected, (result, events, expected)
    return events


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    root = Path(tempfile.mkdtemp(prefix='gpio-status-', dir=ROOT/'build'))
    print(root, flush=True)
    source = root/'ProbeBits.mpas'
    source.write_bytes(SOURCE.replace('\n','\r\n').encode('ascii'))
    report = dict(hardwareTested=False)
    for mode in ('debug', 'release'):
        out = root/mode
        built = apc.build(source, [], out, mode, target=TARGET.name, libraries=('sdmmc-registers-h743',))
        tests = {hex(n):trace(out, n) for n in (0, 0xffffffff, 0x55555555, 0xaaaaaaaa)}
        report[mode] = dict(sha256=built['sha256'], tests=tests)
    (root/'verified.json').write_text(json.dumps(report, indent=2)+'\n')


if __name__ == '__main__':
    main()

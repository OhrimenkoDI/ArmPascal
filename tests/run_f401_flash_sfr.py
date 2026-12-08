"""Check predefined F401 Flash register addresses, widths and order in ARM code."""

import json
import re

import apc
from compat.targets import TARGETS
from run_dma_config import MARKER, observe, write


ROOT = apc.ROOT
WORK = ROOT / 'build/f401-flash-sfr'
NAME = 'FlashSFRProbe'
KEYR = 0x40023C04
SR = 0x40023C0C
CR = 0x40023C10
EVENTS = [
    ('read', CR, 4, 0x80000000),
    ('write', KEYR, 4, 0x45670123),
    ('write', KEYR, 4, 0xCDEF89AB),
    ('read', SR, 4, 0x10000),
    ('read', SR, 4, 0x10000),
    ('read', SR, 4, 0),
    ('write', SR, 4, 0xF3),
    ('read', CR, 4, 0),
    ('write', CR, 4, 0x80000000),
]


def main():
    source = write(WORK / 'inputs' / (NAME + '.mpas'), f"""
program {NAME};
var Results: array[0..2] of dword;
procedure Probe;
begin
  if (FLASH_CR and $80000000) <> 0 then begin
    FLASH_KEYR := $45670123;
    FLASH_KEYR := $CDEF89AB;
  end;
  while (FLASH_SR and $10000) <> 0 do;
  FLASH_SR := $F3;
  FLASH_CR := FLASH_CR or $80000000;
  asm
    DSB
    ISB
  end;
end;
function CheckShadow: dword;
var FLASH_SR: dword;
begin
  FLASH_SR := 29;
  result := FLASH_SR;
end;
begin
  Probe;
  Results[0] := 17;
  Results[1] := CheckShadow();
  Results[2] := ${MARKER:X};
  while true do;
end.
""")
    images = []
    for name in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            build = apc.build(source, [], out, profile, target=name)
            values, _ = observe(out, TARGETS[name], EVENTS, image_name=NAME, result_count=2)
            assert values == [17, 29], (name, profile, values)
            asm = (out / (NAME + '.disasm.txt')).read_text(encoding='ascii')
            probe = re.search(r'<P\$FLASHSFRPROBE_\$\$_PROBE>:\n(.*?)(?:\n\n|\Z)', asm, re.S | re.I)[1]
            assert re.search(r'\bdsb\s+sy\n[^\n]*\bisb\s+sy\b', probe), probe
            images.append(dict(target=name, profile=profile, imageSha256=build['sha256']))
    report = dict(status='passed', images=images, mmioEvents=EVENTS, hardwareAccessed=False)
    (ROOT / 'reports/f401-flash-sfr.json').write_text(
        json.dumps(report, indent=2) + '\n', encoding='utf-8', newline='\n'
    )
    print(f'{len(images)} ARM images passed with {len(EVENTS)} MMIO events per image.')


if __name__ == '__main__':
    main()

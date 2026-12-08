"""Verify repeated names for a single GPIO, serial and DTCM bit."""

import json
from pathlib import Path
import struct
import subprocess
from unittest.mock import patch

import apc
from compat.targets import get_target
import run_dma_config as config
import run_f767_fixed_ram as fixed
from run_systick_legacy import sha


ROOT = apc.ROOT
WORK = ROOT / 'build/chained-sbits'
F401 = get_target('STM32F401RC')
PROGRAM = '''program AliasProbe;
uses FlagUnit;
var Results: array[0..1] of DWord;
begin
  LedAlias := KeyAlias;
  if PendingAlias then ClearAlias := 1;
  Results[0] := KeyAlias;
  Results[1] := $600D0099;
  while true do;
end.
'''
UNIT = '''unit FlagUnit;
var KeyBit:sbit at GPIOB_IDR.8; KeyAlias:sbit at KeyBit;
    LedBit:sbit at GPIOC_ODR.13; LedAlias:sbit at LedBit;
    PendingBit:sbit at DMA2_HISR.10; PendingAlias:sbit at PendingBit;
    ClearBit:sbit at DMA2_HIFCR.10; ClearAlias:sbit at ClearBit;
implementation
end.
'''


def verify_native():
    reference = json.loads((ROOT / 'reports/goz-window-f767-reference.json').read_bytes())
    original = ROOT / reference['logs'] / 'GOZWindow.bin'
    assert sha(original) == reference['hexBinSha256']
    image = original.read_bytes()
    gnu = Path(apc.backend().tools({'root': ROOT})['armGnuBin'])
    argv = [str(gnu / 'arm-none-eabi-objdump.exe'), '-D', '-b', 'binary', '-marm', '-Mforce-thumb',
            '--adjust-vma=0x08000000', '--start-address=0x08007250', '--stop-address=0x08007324', str(original)]
    dump = subprocess.check_output(argv, text=True)
    by_address = {line.strip().split(':',1)[0]:line.lower() for line in dump.splitlines() if ':' in line}
    aliases = [('l_OverSizeL', 'XP1_I2', 0x08007260, 'ubfx', 0x0800737C, 0x2000F008),
               ('LED_Green', 'XP9_O2', 0x0800731C, 'bfi', 0x080073B4, 0x2000F018)]
    evidence = []
    for name, parent, instruction_address, mnemonic, literal, storage in aliases:
        rendered = by_address[f'{instruction_address:x}']
        assert mnemonic in rendered and rendered.rstrip().endswith('#1, #1'), rendered
        assert struct.unpack_from('<I', image, literal-0x08000000)[0] == storage
        evidence.append({'name':name, 'parent':parent, 'address':storage, 'bit':1,
                         'instructionAddress':instruction_address, 'instruction':rendered.strip()})
    return {'nativeImageSha256':sha(original), 'aliases':evidence}


def build_f401(profile):
    source = config.write(WORK / 'inputs/AliasProbe.mpas', PROGRAM)
    unit = config.write(WORK / 'inputs/FlagUnit.mpas', UNIT)
    out = WORK / 'f401' / profile
    built = apc.build(source, [unit], out, profile, target=F401.name)
    key, led = config.alias(0x40020410, 8), config.alias(0x40020814, 13)
    checks = [
        ('read', key, 4, 1),
        ('write', led, 4, 1),
        ('read', 0x40026404, 4, 1 << 10),
        ('write', 0x4002640C, 4, 1 << 10),
        ('read', key, 4, 1),
    ]
    values, execution = config.observe(out, F401, checks, image_name='AliasProbe')
    assert values == [1], values
    image = out / 'AliasProbe.bin'
    assert sha(image) == built['sha256']
    assert 'sbit' not in (out / 'generated/FlagUnit.pas').read_text().lower()
    return {'target':F401.name, 'profile':profile, 'imageSha256':built['sha256'], 'trace':checks, 'value':values}


def build_f767(profile):
    with patch.object(fixed, 'WORK', WORK / 'fixed-ram'):
        source, units = fixed.inputs()
    unit = units[0]
    contents = unit.read_text(encoding='ascii')
    direct = 'PrimaryFlag: sbit at MainStatus.7;'
    assert contents.count(direct) == 1
    config.write(unit, contents.replace(direct, '''Bit7: sbit at MainStatus.7;
    FlagName: sbit at Bit7;
    PrimaryFlag: sbit at FlagName;'''))
    out = WORK / 'f767' / profile
    built = apc.build(source, units, out, profile, target=fixed.TARGET.name)
    image = out / f'{fixed.NAME}.bin'
    assert sha(image) == built['sha256']
    symbols = {parts[2]: int(parts[0], 16)
               for line in image.with_suffix('.symbols.txt').read_text().splitlines() if len(parts := line.split()) == 3}
    values, accesses = fixed.execute(image, symbols)
    generated = (out / 'generated/FixedBlock.pas').read_text().lower()
    assert all(name not in generated for name in ('flagname','primaryflag','bit7'))
    return {'target':fixed.TARGET.name, 'profile':profile, 'imageSha256':built['sha256'], 'trace':accesses, 'value':values}


def main():
    report = {'status':'passed', 'hardwareTested':False, 'native':verify_native(), 'images':[]}
    for profile in ('release','debug'):
        report['images'] += [build_f401(profile), build_f767(profile)]
    (ROOT / 'reports/chained-sbits.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print('Chained GPIO, serial and DTCM sbit traces passed on ARM.')


if __name__ == '__main__':
    main()

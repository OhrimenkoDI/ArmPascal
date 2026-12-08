"""Execute the predefined Flash size and the legacy F401 EEPROM layout on ARM."""

import json

import apc
from compat.corpus import verify_snapshot
from compat.targets import TARGETS
import f401_ram_runner as ram
from run_dma_config import write
from run_record_layout import observe


ROOT = apc.ROOT
WORK = ROOT / 'build/target-flash-size'
SERVO = ROOT / 'legacy-snapshots/autonomy-20261206/ServoEEPROM'
MARKER = 0x600D0071
EXPECTED = {
    'STM32G030F6': [0x8000, 32],
    'STM32F401CC': [0x40000, 256, 0x0803FFFF, 0x08020000, 0x0803FFFF, 5, 40, 1],
    'STM32F401RC': [0x40000, 256, 0x0803FFFF, 0x08020000, 0x0803FFFF, 5, 40, 1],
    'STM32F401RE': [0x80000, 512, 0x0807FFFF, 0x08060000, 0x0807FFFF, 7, 56, 1],
    'STM32F767ZI': [0x200000, 2048],
    'STM32H743VI': [0x200000, 2048],
}


def main():
    verify_snapshot(SERVO)
    images = []
    for name, expected in EXPECTED.items():
        servo = name.startswith('STM32F401')
        uses = 'uses uMCUConfig;' if servo else ''
        checks = (
            'Results[2] := MCU_FLASH_END_ADDRESS; '
            'Results[3] := EEPROM_FLASH_ADDRESS; '
            'Results[4] := EEPROM_FLASH_END_ADDRESS; '
            'Results[5] := EEPROM_FLASH_SECTOR; '
            'Results[6] := EEPROM_FLASH_CR_SNB; '
            'if MCUConfigValid() then Results[7] := 1 else Results[7] := 0;' if servo else ''
        )
        source = write(WORK / ('servo' if servo else 'core') / 'FlashSizeProbe.mpas', f"""
program FlashSizeProbe;
{uses}
const FlashSize = __Flash_Size;
type FlashBlocks = array[1..FlashSize div 1024] of byte;
var Results: array[0..{len(expected)}] of dword;
begin
  Results[0] := FlashSize;
  Results[1] := SizeOf(FlashBlocks);
  {checks}
  Results[{len(expected)}] := ${MARKER:X};
  while true do;
end.
""")
        units = [SERVO / 'uMCUConfig.mpas'] if servo else []
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            result = apc.build(source, units, out, profile, target=name)
            values, _ = observe(out, source.stem, len(expected), MARKER, TARGETS[name])
            assert values == expected, (name, profile, values)
            images.append(dict(target=name, profile=profile, values=values, imageSha256=result['sha256']))
        if name == 'STM32F401CC':
            out = WORK / name / 'sram'
            ram.build(source, units, out, 'release')
            values, _ = observe(out, source.stem, len(expected), MARKER, ram.ram_target(name))
            assert values == expected, (name, 'sram', values)
            assert (out / 'generated/APCDeviceMemory.pas').read_bytes() == (
                WORK / name / 'release/generated/APCDeviceMemory.pas'
            ).read_bytes()
    verify_snapshot(SERVO)
    report = dict(status='passed', images=images, f401SramValues=EXPECTED['STM32F401CC'],
                  mcuConfigSha256=ram.sha(SERVO / 'uMCUConfig.mpas'))
    (ROOT / 'reports/target-flash-size.json').write_text(
        json.dumps(report, indent=2) + '\n', encoding='utf-8', newline='\n'
    )
    print(f'{len(images)} Flash images and one SRAM image passed.')


if __name__ == '__main__':
    main()

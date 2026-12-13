"""Build native MiniSTM32H743 projects with ArmPascal libraries."""
import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from apc import backend
from compat.armbuild import build as build_target
from compat.rtl import ensure_compact_rtl
from mini_h743_clock import write_unit as write_lcd_clocks

EXAMPLES = ROOT/'examples'/'MiniSTM32H743'
STM32CUBE = ROOT/'libraries'/'stm32cube'/'h7'
UNIT_PATHS = (STM32CUBE, EXAMPLES/'arm-pascal-common', EXAMPLES/'arm-pascal-common'/'hse25')
LCD_ASSETS = EXAMPLES/'arm-pascal-common'/'assets'
LCD_PROJECT = '03-LCD_Test'
ADC_PROJECT = '07-ADC_Test'
USB_BOOT_PROJECT = '11-ExtMem_Boot_USB'
PROJECTS = {'01-GPIO': ('01-GPIO', '01-GPIO-W25Qxx'), '02-ExtMem_Boot': ('02-ExtMem_Boot',),
            LCD_PROJECT: (LCD_PROJECT, LCD_PROJECT+'_0_96_W25Qxx', LCD_PROJECT+'_1_8',
                          LCD_PROJECT+'_1_8_W25Qxx'),
            '04-SD_Test': ('04-SD_Test',),
            '06-SPIFlash_Test': ('06-SPIFlash_Test',),
            ADC_PROJECT: (ADC_PROJECT, ADC_PROJECT+'_LCD1_8'),
            '09-PWR_Test': ('09-PWR_Test',),
            '10-FLASH_EraseProgram': ('10-FLASH_EraseProgram',),
            USB_BOOT_PROJECT: (USB_BOOT_PROJECT,)}
H7_TARGETS = ('STM32H743VI', 'STM32H750VB')


def project_variants(project, target):
    variants = PROJECTS.get(project, ())
    if target == 'STM32H750VB':
        if project == '01-GPIO':
            return ('01-GPIO', '01-GPIO_W25Qxx')
        if project == '10-FLASH_EraseProgram':
            return ()
    return variants


def build(project, variant, profile, output, clock=None, target='STM32H743VI'):
    if target not in H7_TARGETS:
        raise ValueError(f'Unsupported MiniSTM32H7xx target {target}.')
    if project == '10-FLASH_EraseProgram' and target == 'STM32H750VB':
        raise ValueError('The SDK Flash test accesses sectors 2–6 outside the STM32H750VB guaranteed 128 KiB.')
    if variant not in project_variants(project, target):
        raise ValueError(f'{project}/{variant}: the pure Pascal port is not available yet.')
    source = EXAMPLES/project/'arm-pascal'/'main.pp'
    if not source.is_file():
        raise FileNotFoundError(source)
    if not output.is_relative_to(ROOT/'build') or output == ROOT/'build':
        raise ValueError('Set the build output to a subdirectory of build/.')
    if clock is not None and project != LCD_PROJECT:
        raise ValueError('The configurable clock tree is available for 03-LCD_Test.')
    module = backend()
    rtl = ensure_compact_rtl(module, 'ARMV7EM', 'VFPV3_D16')
    config = {
        'name': 'arm_pascal', 'target': target, 'source': source, 'root': ROOT,
        'output': output, 'compiler': ROOT/'fpc-arm'/'source'/'compiler'/'ppcrossarm.exe',
        'rtl': rtl, 'fpu': 'VFPV3_D16',
        'unitPaths': list(UNIT_PATHS),
        'interruptBindings': [{'vectorIndex': 15, 'symbol': 'APC_ISR_15', 'policy': 'ICS_AUTO'}],
        'h743PowerStartup': True,
        'h743QspiXip': variant.endswith('W25Qxx'),
        'recordLinkMap': True,
    }
    if project == '10-FLASH_EraseProgram':
        config['sramSections'] = ['axi']
    if project == ADC_PROJECT:
        config['unitPaths'].insert(0, EXAMPLES/LCD_PROJECT/'arm-pascal')
    if project in (USB_BOOT_PROJECT, '06-SPIFlash_Test'):
        config['unitPaths'].insert(0, EXAMPLES/'02-ExtMem_Boot'/'arm-pascal')
    with module.project_lock(output):
        (output/'mini_target.pas').write_bytes(('unit mini_target;\r\ninterface\r\nconst\r\n'
            f'  MiniH750 = {target == "STM32H750VB"};\r\n  MiniUSBLoader = {project == USB_BOOT_PROJECT};\r\n'
            'implementation\r\nend.\r\n').encode('ascii'))
        if project in (LCD_PROJECT, ADC_PROJECT):
            panel = int('1_8' in variant)
            write_lcd_clocks(output, {'pllN': 96} if project == ADC_PROJECT else clock,
                             panel, use_lse=project == LCD_PROJECT)
            resources = LCD_ASSETS/('tft18' if panel else 'tft96')/'lcd_resources.pas'
            (output/'lcd_resources.pas').write_bytes(resources.read_bytes())
        result = build_target(config, profile, module)
        if project == '10-FLASH_EraseProgram' and result['flashBytes'] > 0x40000:
            (output/'build-result.json').unlink(missing_ok=True)
            raise ValueError('The Flash test image overlaps the application erase region.')
        result.update(flashBase=f'{result["targetProfile"]["flash_base"]:#010x}',
                      variant=variant, scope='MiniSTM32H743 native Pascal')
        module.publish_statistics(config, result)
        marker = output/'build-result.json'
        temporary = marker.with_suffix('.tmp')
        temporary.write_text(json.dumps(result, indent=2)+'\n', encoding='utf-8')
        temporary.replace(marker)
    print(f'{project} / {variant} / {profile}: {result["flashBytes"]} bytes Flash, '
          f'{result["staticRamBytes"]} bytes static RAM')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project')
    parser.add_argument('--variant')
    parser.add_argument('--target', choices=H7_TARGETS, default=H7_TARGETS[0])
    parser.add_argument('--profile', choices=('debug', 'release'), default='debug')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--clock', type=json.loads, help='LCD clock tree JSON from the project manifest')
    args = parser.parse_args()
    variant = args.variant or args.project
    try:
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', args.project) or not re.fullmatch(
                r'[A-Za-z0-9][A-Za-z0-9_.-]*', variant):
            raise ValueError('Invalid project or variant name.')
        base = 'mini-h750-pascal' if args.target == 'STM32H750VB' else 'mini-h743-pascal'
        output = args.output or ROOT/'build'/base/args.project/variant/args.profile
        build(args.project, variant, args.profile, output.resolve(), args.clock, args.target)
    except (OSError, RuntimeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())

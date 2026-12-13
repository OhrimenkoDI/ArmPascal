"""Expose the native MiniSTM32H743 projects in the editor."""
import json
import os
import re
import sys

from project import ROOT

TOOLS = ROOT/'tools'
sys.path.insert(0, str(TOOLS))
from build_mini_h743_pascal import EXAMPLES, LCD_ASSETS, LCD_PROJECT, PROJECTS, UNIT_PATHS, project_variants
from mini_h743_clock import plan as clock_plan

BUILDER = TOOLS/'build_mini_h743_pascal.py'
H750_EXAMPLES = EXAMPLES.with_name('MiniSTM32H750')
FIXED_CLOCKS = {
    '01-GPIO': 'HSI 64 MHz · CPU/AHB 24 MHz · APB 12 MHz · VOS3 · HSI48 for RNG',
    '02-ExtMem_Boot': 'HSE 25 MHz · CPU 240 MHz · AHB/APB 120 MHz · VOS2 · LSE for RTC',
    '04-SD_Test': 'HSI 64 MHz / PLL1Q 48 MHz SDMMC1 / HSI48 + CRS USB FS / SD read-only',
    '06-SPIFlash_Test': 'HSI 64 MHz / PLL1Q 48 MHz SPI1 / HCLK 64 MHz QUADSPI / HSI48 + CRS USB FS / dual NOR read-only',
    '07-ADC_Test': 'HSE 25 MHz · CPU 240 MHz · AHB 120 MHz · APB 60 MHz · VOS1',
    '09-PWR_Test': 'HSE 25 MHz · CPU 240 MHz · AHB/APB 120 MHz · VOS2',
    '10-FLASH_EraseProgram': 'HSE 25 MHz · CPU 240 MHz · AHB/APB 120 MHz · VOS2',
    '11-ExtMem_Boot_USB': 'HSE 25 MHz · CPU 240 MHz · AHB 120 MHz · APB 60 MHz · HSI48 + CRS for USB · LSE for RTC',
}


def example_sources():
    return [EXAMPLES/name/'arm-pascal'/'main.pp' for name in sorted(PROJECTS)
            if (EXAMPLES/name/'arm-pascal'/'main.pp').is_file()]


def variants(path, config):
    return project_variants(path.parent.name, config['target'])


def has_clock_tree(path):
    return path.parent.name == LCD_PROJECT


def clock_summary(path, config):
    if path.parent.name == '01-GPIO' and config['target'] == 'STM32H750VB':
        return 'HSE 25 MHz · CPU 240 MHz · AHB 120 MHz · APB 60 MHz · VOS2 · HSI48 for RNG'
    if not has_clock_tree(path):
        return FIXED_CLOCKS.get(path.parent.name, 'Native ArmPascal port is pending')
    clock, _, rates = clock_plan(config['miniH743'].get('clock'))
    source = {'hsi': 'HSI 64 MHz', 'hse': f"HSE {clock['hseMHz']} MHz",
              'hse-bypass': f"HSE bypass {clock['hseMHz']} MHz"}[clock['source']]
    return f'{source} → CPU {float(rates[1]/1_000_000):g} MHz'


def validate(path, config):
    options = config['miniH743']
    if not isinstance(options, dict) or set(options) - {'variant', 'clock'}:
        raise ValueError('MiniSTM32H743 settings accept a Pascal variant and LCD clock tree.')
    source = (path.parent/config['source']).resolve()
    target = config.get('target')
    directory = {'STM32H743VI': EXAMPLES, 'STM32H750VB': H750_EXAMPLES}.get(target)
    native = EXAMPLES/path.parent.name/'arm-pascal'/'main.pp'
    if path.parent.parent != directory or source not in {native, path.parent/'main.pp'}:
        raise ValueError('Expected a MiniSTM32H7xx project with a matching ArmPascal target.')
    variant = options.get('variant', path.parent.name)
    if not isinstance(variant, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', variant):
        raise ValueError('Invalid MiniSTM32H743 variant name.')
    if 'clock' in options:
        if not has_clock_tree(path):
            raise ValueError('Clock tree configuration is available for 03-LCD_Test.')
        clock_plan(options['clock'])


def command(path, config, profile, output):
    project = path.parent.name
    variant = config['miniH743'].get('variant', project)
    if variant not in variants(path, config):
        raise ValueError(f'{project}/{variant}: the pure Pascal port is not available yet.')
    if (path.parent/config['source']).resolve() != EXAMPLES/project/'arm-pascal'/'main.pp':
        raise ValueError('Open this example using the WeAct examples selector to update its manifest.')
    args = [sys.executable, '-u', str(BUILDER), project, '--profile', profile,
            '--variant', variant, '--output', str(output), '--target', config['target']]
    if 'clock' in config['miniH743']:
        args += ['--clock', json.dumps(config['miniH743']['clock'], separators=(',', ':'))]
    return args


def register_examples(target='STM32H743VI'):
    from project import MANIFEST, load, save
    registered = []
    for source in example_sources():
        project = source.parent.parent.name
        if not project_variants(project, target):
            continue
        root = EXAMPLES if target == 'STM32H743VI' else H750_EXAMPLES
        path = root/project/MANIFEST
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            config = load(path)
            if 'miniH743' not in config:
                continue
        else:
            name = target+'_'+re.sub('[^A-Za-z0-9_]', '_', project)
            config = {'version': 1, 'name': name, 'target': target,
                      'profile': 'debug', 'miniH743': {'variant': project}, 'debug': {}}
        native_source = os.path.relpath(source, path.parent).replace('\\', '/')
        if config.get('source') != native_source:
            config['source'] = native_source
            save(path, config)
        registered.append(path)
    return registered


if __name__ == '__main__':
    for manifest in register_examples():
        print(manifest)

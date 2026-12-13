"""Manifests for the three ArmPascal CoreBoard RTC builds."""
import sys

from project import MANIFEST, ROOT, load, save

BUILDER = ROOT/'tools'/'build_weact_core_pascal.py'
CORE_BOARD = ROOT/'examples'/'WeActCoreBoard'
TARGETS = ('STM32C011F6', 'STM32G030F6', 'STM32G031F8')
RTC_CLOCKS = {'LSE': 'LSE crystal · 32.768 kHz', 'LSI': 'LSI internal · 32 kHz nominal'}


def validate(path, config):
    if (config['weactCore'] != '01-RTC' or config['target'] not in TARGETS or
            path.parent != CORE_BOARD/config['target'] or config['source'] != '../01-RTC/main.pp'):
        raise ValueError('Expected a WeAct CoreBoard RTC manifest and matching target.')
    if config.get('rtcClock', 'LSE') not in tuple(RTC_CLOCKS):
        raise ValueError('RTC clock must be LSE or LSI.')


def command(config, profile, output):
    return [sys.executable, '-u', str(BUILDER), config['target'], '--profile', profile,
            '--rtc-clock', config.get('rtcClock', 'LSE'), '--output', str(output)]


def register_examples():
    paths = []
    for target in TARGETS:
        path = CORE_BOARD/target/MANIFEST
        if not path.is_file():
            path.parent.mkdir(parents=True, exist_ok=True)
            save(path, {'version': 1, 'name': target+'_RTC', 'target': target,
                        'profile': 'release', 'source': '../01-RTC/main.pp', 'weactCore': '01-RTC', 'debug': {}})
        elif 'weactCore' not in load(path):
            continue
        paths.append(path)
    return paths

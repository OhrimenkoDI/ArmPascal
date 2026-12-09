"""Build all modules of the pinned GOZ-Window STM32F767ZI W7 project."""
import argparse
from pathlib import Path

import apc
from compat.corpus import verify_snapshot


SNAPSHOT = apc.ROOT / 'legacy-snapshots/autonomy-20261206/GOZ-Window'
INCLUDES = apc.ROOT / 'legacy-snapshots/include-dependencies/2a0aa9370b00a96b'
FIXES = (
    'goz-window-ether-addresses', 'goz-window-move', 'goz-window-hal-byte-access',
    'goz-window-fillchar', 'goz-window-ether-mmio', 'goz-window-hal-set',
    'goz-window-dwt', 'goz-window-scb-cache-sfr', 'goz-window-gpio-mmio',
    'goz-window-moveex', 'goz-window-delay-cycle', 'goz-window-sqrt-f4',
    'goz-window-compile-with', 'goz-window-strtofloat', 'goz-window-vector-real',
    'goz-window-uart5-rx', 'goz-window-atan2', 'goz-window-position-char',
    'goz-window-hal-scalar-constants', 'goz-window-hal-rcc',
    'goz-window-hal-word-pointers', 'goz-window-usart-division',
    'goz-window-hal-dac-scb', 'goz-window-ether-constants', 'goz-window-ether-casts',
    'goz-window-device-sfr', 'goz-window-modbus-counts',
)
LIBRARIES = (
    'systick-f767', 'uart2-rx-dma-f767', 'nvic-f767', 'gpio-f767', 'bit-ops-f767',
    'delay-f767', 'uart-f767', 'clock-hse8-f767', 'pwm-goz-f767', 'pow-goz-f767',
)


def build(output, profile):
    files = (verify_snapshot(SNAPSHOT), verify_snapshot(INCLUDES))
    result = apc.build(SNAPSHOT / 'GOZWindow.mppar', [], output, profile,
                       include_dirs=(INCLUDES,), fixes=FIXES, libraries=LIBRARIES)
    if files != (verify_snapshot(SNAPSHOT), verify_snapshot(INCLUDES)):
        raise RuntimeError('The project snapshot changed during compilation')
    project = result['legacyProject']
    if (result['target'] != 'STM32F767ZI' or len(project['sources']) != 25
            or project['excludedUnits'] or 'w7' not in result['preprocessing']['flags']):
        raise RuntimeError('Expected the full 25-module STM32F767ZI W7 application')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', default='release', choices=('release', 'debug'))
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    output = args.output or apc.ROOT/'build'/'goz-window-arm'/args.profile
    build(output,args.profile)


if __name__ == '__main__':
    main()

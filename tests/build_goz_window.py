"""Build all modules of the pinned GOZ-Window STM32F767ZI W7 project."""
import argparse
from pathlib import Path

import apc
from compat.corpus import verify_snapshot
from compat.goz_window_envelopes import FIX as ENVELOPE_CRC_FIX
from compat.goz_window_ether_casts import CHECKSUM_FIX
from compat.goz_window_tcp_control import FIX as TCP_CONTROL_FIX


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


FEATURES = {'tcp-control': TCP_CONTROL_FIX, 'envelope-crc': ENVELOPE_CRC_FIX,
            'input-crc': 'goz-window-input-crc-inline', 'internet-checksum': CHECKSUM_FIX}


def build(output, profile, *, compact=False, optimize_size=False, features=()):
    selected = set(features)
    unknown = selected.difference(FEATURES)
    if unknown:
        raise ValueError(f'Unknown GOZ-Window build features: {", ".join(sorted(unknown))}')
    files = (verify_snapshot(SNAPSHOT), verify_snapshot(INCLUDES))
    fixes, libraries = FIXES, LIBRARIES
    if compact:
        fixes += ('goz-window-startup-fp', 'goz-window-compact-io', 'goz-window-command-prefixes')
        libraries += ('startup-fp-goz-f767', 'window-io-f767', 'goz-commands-f767')
    fixes += tuple(fix for name, fix in FEATURES.items() if name in selected)
    result = apc.build(SNAPSHOT / 'GOZWindow.mppar', [], output, profile,
                       include_dirs=(INCLUDES,), fixes=fixes, libraries=libraries, optimize_size=optimize_size)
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
    parser.add_argument('--compact', action='store_true',
                        help='Use the verified compact startup, fixed I/O and command prefixes')
    parser.add_argument('--optimize-size', action='store_true', help='Use size optimization for Release')
    parser.add_argument('--feature', action='append', choices=tuple(FEATURES), default=[],
                        help='Enable an additional verified optimization (repeat to select multiple)')
    args = parser.parse_args()
    directory = 'goz-window-arm-compact' if args.compact else 'goz-window-arm'
    if args.optimize_size:
        directory += '-size'
    for feature in FEATURES:
        if feature in args.feature:
            directory += f'-{feature}'
    output = args.output or apc.ROOT/'build'/directory/args.profile
    build(output, args.profile, compact=args.compact, optimize_size=args.optimize_size, features=args.feature)


if __name__ == '__main__':
    main()

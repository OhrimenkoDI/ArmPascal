"""Build the complete pinned Aero15t source list with ARM Pascal."""

import argparse
from pathlib import Path

import apc
from audit_aero15t_frontend import INCLUDES, PERIPHERAL_FIXES, PERIPHERALS, PROJECT, SNAPSHOT, UNITS
from compat.aero15t_dtcm import PROFILE
from compat.corpus import verify_snapshot


def build(output, profile, *, optimize_size=False, nucleo_clock=False, windows_ip=False):
    before = verify_snapshot(SNAPSHOT), verify_snapshot(INCLUDES)
    fixes, libraries = PERIPHERAL_FIXES, PERIPHERALS
    if nucleo_clock:
        libraries += ('clock-hse8-f767', 'delay-f767')
    if windows_ip:
        fixes += ('goz-f767-windows-ip',)
    result = apc.build(PROJECT, UNITS, output, profile, include_dirs=(INCLUDES,),
                       fixes=fixes, libraries=libraries, dtcm_layout=PROFILE,
                       optimize_size=optimize_size)
    if before != (verify_snapshot(SNAPSHOT), verify_snapshot(INCLUDES)):
        raise RuntimeError('The Aero15t source snapshots changed during compilation')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', choices=('debug', 'release'), default='release')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--optimize-size', action='store_true')
    parser.add_argument('--nucleo-clock', action='store_true',
                        help='Use the Nucleo HSE bypass input and 216 MHz clock')
    parser.add_argument('--windows-ip', action='store_true',
                        help='Use 10.17.3.15 on the Windows bench subnet')
    args = parser.parse_args()
    options = ('nucleo' if args.nucleo_clock else '', 'compact' if args.optimize_size else '',
               'windows-ip' if args.windows_ip else '')
    variant = '-'.join(part for part in options if part) or 'modbus'
    output = args.output or apc.ROOT / 'build' / f'aero15t-{variant}-full' / args.profile
    result = build(output, args.profile, optimize_size=args.optimize_size, nucleo_clock=args.nucleo_clock,
                   windows_ip=args.windows_ip)
    print(f"{result['flashBytes']} bytes Flash, {result['staticRamBytes']} bytes static RAM",
          f"SHA-256 {result['sha256']}")


if __name__ == '__main__':
    main()

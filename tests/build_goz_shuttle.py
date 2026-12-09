"""Build all modules of the pinned GOZ-Shuttle STM32F767ZI project."""

import argparse
from pathlib import Path

import apc
from compat.corpus import verify_snapshot


SNAPSHOT = apc.ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Shuttle'
INCLUDES = apc.ROOT/'legacy-snapshots/include-dependencies/2a0aa9370b00a96b'
FIXES = (
    'ether-address-copies', 'goz-shuttle-load-pg-exit', 'goz-shuttle-primitive-with',
    'goz-shuttle-ramp-with', 'goz-shuttle-drive-real', 'goz-shuttle-display', 'goz-shuttle-pwm-predicate', 'goz-shuttle-uart2-sfr', 'goz-shuttle-supercycle',
    'goz-shuttle-track-stop', 'goz-shuttle-compile-with', 'goz-shuttle-cam-with', 'goz-f767-prefix-literals', 'legacy-f767-powergraph', 'goz-f767-eeprom-registers',
    'goz-shuttle-strtofloat', 'goz-shuttle-vector-real', 'goz-shuttle-atan2',
    'goz-shuttle-position-char', 'goz-shuttle-legacy-trig', 'goz-shuttle-ether-mmio', 'goz-window-move',
    'goz-window-hal-byte-access', 'goz-window-hal-set', 'goz-window-fillchar',
    'goz-window-dwt', 'goz-window-scb-cache-sfr', 'goz-window-gpio-mmio', 'goz-window-moveex',
    'goz-window-delay-cycle', 'goz-window-sqrt-f4', 'goz-window-hal-scalar-constants',
    'goz-window-hal-rcc', 'goz-window-hal-word-pointers', 'goz-window-hal-dac-scb', 'goz-window-usart-division',
    'goz-window-ether-constants', 'goz-f767-ether-casts',
)
LIBRARIES = (
    'systick-f767', 'uart2-rx-dma-f767', 'uart-f767', 'gpio-f767', 'nvic-f767',
    'pwm-goz-f767', 'timer-registers-f767', 'eeprom-registers-f767', 'i2c2-f767', 'clock-hse8-f767', 'bit-ops-f767',
)


def build(output, profile, *, optimize_size=True, windows_adapter=False):
    manifests=(verify_snapshot(SNAPSHOT),verify_snapshot(INCLUDES))
    fixes=FIXES+('goz-f767-windows-ip',) if windows_adapter else FIXES
    result=apc.build(SNAPSHOT/'G3D.mppar',[],output,profile,include_dirs=(INCLUDES,),
                     fixes=fixes,libraries=LIBRARIES,dtcm_layout='goz-shuttle',
                     optimize_size=optimize_size and profile=='release',legacy_fpscr=True)
    if manifests!=(verify_snapshot(SNAPSHOT),verify_snapshot(INCLUDES)):
        raise RuntimeError('The project snapshot changed during compilation')
    project=result['legacyProject']
    if (result['target']!='STM32F767ZI' or len(project['sources'])!=29
            or project['excludedUnits'] or 't2g3d' not in result['preprocessing']['flags']):
        raise RuntimeError('Expected the complete 29-module STM32F767ZI T2G3D application')
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile',default='release',choices=('release','debug'))
    parser.add_argument('--output',type=Path)
    parser.add_argument('--normal-optimization',action='store_true')
    parser.add_argument('--windows-adapter',action='store_true',
                        help='Use 10.17.3.15/24 on the current Windows Ethernet bench')
    args=parser.parse_args()
    profile_dir=args.profile+('-windows' if args.windows_adapter else '')
    output=args.output or apc.ROOT/'build/goz-shuttle-arm'/profile_dir
    build(output,args.profile,optimize_size=not args.normal_optimization,windows_adapter=args.windows_adapter)


if __name__=='__main__':
    main()

"""Build all modules of the pinned GOZ-G2T STM32F767ZI project."""

import argparse
from pathlib import Path

import apc
from compat.corpus import verify_snapshot


SNAPSHOT = apc.ROOT/'legacy-snapshots/autonomy-20261206/GOZ-G2T'
INCLUDES = apc.ROOT/'legacy-snapshots/include-dependencies/2a0aa9370b00a96b'
FIXES = (
    'ether-address-copies', 'goz-g2t-load-pg-exit', 'goz-g2t-primitive-with',
    'goz-g2t-cam-with', 'goz-g2t-supercycle', 'goz-g2t-main-level', 'goz-g2t-lidar-startup',
    'goz-g2t-compile-with', 'goz-g2t-strtofloat', 'goz-g2t-vector-real', 'goz-g2t-atan2',
    'goz-g2t-position-char', 'goz-g2t-legacy-trig', 'goz-g2t-ether-mmio',
    'goz-g2t-uart5-rx', 'goz-g2t-serial-sfr', 'goz-g2t-indexed-word-bytes', 'goz-g2t-drive-odometry', 'goz-g2t-monitor-display', 'goz-g2t-geometry-real', 'goz-g2t-hash-track', 'goz-f767-prefix-literals', 'legacy-f767-powergraph', 'goz-f767-eeprom-registers',
    'goz-window-move', 'goz-window-hal-byte-access', 'goz-window-hal-set', 'goz-window-fillchar',
    'goz-window-dwt', 'goz-window-scb-cache-sfr', 'goz-window-gpio-mmio', 'goz-window-moveex',
    'goz-window-delay-cycle', 'goz-window-sqrt-f4', 'goz-window-hal-scalar-constants',
    'goz-window-hal-rcc', 'goz-window-hal-word-pointers', 'goz-window-hal-dac-scb',
    'goz-window-usart-division', 'goz-window-ether-constants', 'goz-f767-ether-casts',
)
LIBRARIES = (
    'systick-f767', 'uart2-rx-dma-f767', 'uart-f767', 'gpio-f767', 'nvic-f767',
    'pwm-goz-f767', 'timer-registers-f767', 'clock-hse8-f767', 'bit-ops-f767',
    'eeprom-registers-f767', 'i2c2-f767', 'can1-f767',
)


def build(output, profile, *, optimize_size=True, windows_adapter=False):
    manifests=(verify_snapshot(SNAPSHOT),verify_snapshot(INCLUDES))
    fixes=FIXES+('goz-f767-windows-ip',) if windows_adapter else FIXES
    result=apc.build(SNAPSHOT/'G2T.mppar',[],output,profile,include_dirs=(INCLUDES,),
                     fixes=fixes,libraries=LIBRARIES,dtcm_layout='goz-g2t',
                     optimize_size=optimize_size and profile=='release',legacy_fpscr=True)
    if manifests!=(verify_snapshot(SNAPSHOT),verify_snapshot(INCLUDES)):
        raise RuntimeError('The project snapshot changed during compilation')
    project=result['legacyProject']
    if (result['target']!='STM32F767ZI' or len(project['sources'])!=35
            or project['excludedUnits'] or not {'g6t','t11'}.issubset(result['preprocessing']['flags'])):
        raise RuntimeError('Expected the complete 35-module STM32F767ZI G6T/T11 application')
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
    output=args.output or apc.ROOT/'build/goz-g2t-arm'/profile_dir
    build(output,args.profile,optimize_size=not args.normal_optimization,windows_adapter=args.windows_adapter)


if __name__=='__main__':
    main()

"""Build the WeAct C011/G030/G031 RTC example with the ArmPascal RTL."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from apc import backend
from compat.armbuild import build as build_target
from compat.rtl import ensure_compact_rtl

EXAMPLE = ROOT/'examples'/'WeActCoreBoard'/'01-RTC'
CONFIGS = {
    'STM32C011F6': (48_000_000, 48_000_000, 1, 0x4002105C, 0),
    'STM32G030F6': (16_000_000, 64_000_000, 2, 0x4002105C, 0x30020802),
    'STM32G031F8': (16_000_000, 64_000_000, 2, 0x4002105C, 0x32020802),
}
RTC_CLOCKS = {'LSE': (1, 32768), 'LSI': (2, 32000)}


def build(target, profile, output, rtc='LSE'):
    output = output.resolve()
    if not output.is_relative_to(ROOT/'build') or output == ROOT/'build':
        raise ValueError('Set the build output to a subdirectory of build/.')
    reset, clock, flash_latency, rtc_register, pll = CONFIGS[target]
    selection, rtc_frequency = RTC_CLOCKS[rtc]
    config_unit = ('unit weact_m0_config;\r\ninterface\r\nconst\r\n'
                   f'  ResetClockHz = {reset};\r\n  SystemClockHz = {clock};\r\n'
                   f'  FlashWaitStates = {flash_latency};\r\n  RTCClockControl = ${rtc_register:X};\r\n'
                   f'  RTCClockSource = {selection};\r\n  RTCSynchPrediv = {rtc_frequency//128 - 1};\r\n'
                   f'  UsePLL = {bool(pll)};\r\n  PLLConfig = ${pll:X};\r\nimplementation\r\nend.\r\n')
    module = backend()
    config = {
        'name': 'arm_pascal', 'target': target, 'source': EXAMPLE/'main.pp', 'root': ROOT,
        'output': output, 'compiler': ROOT/'fpc-arm'/'source'/'compiler'/'ppcrossarm.exe',
        'rtl': ensure_compact_rtl(module, 'ARMV6M', 'SOFT'), 'fpu': 'SOFT', 'unitPaths': [],
        'nativeSysTick': True, 'recordLinkMap': True,
    }
    with module.project_lock(output):
        (output/'weact_m0_config.pas').write_bytes(config_unit.encode('ascii'))
        result = build_target(config, profile, module)
        result.update(scope='WeAct CoreBoard native Pascal', variant='01-RTC', flashBase='0x08000000', rtcClock=rtc)
        module.publish_statistics(config, result)
        marker = output/'build-result.json'
        tmp = marker.with_suffix('.tmp')
        tmp.write_text(json.dumps(result, indent=2)+'\n', encoding='utf-8')
        tmp.replace(marker)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target', choices=[*CONFIGS, 'all'])
    parser.add_argument('--profile', choices=('debug', 'release', 'both'), default='both')
    parser.add_argument('--rtc-clock', choices=RTC_CLOCKS, default='LSE')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    targets = CONFIGS if args.target == 'all' else [args.target]
    profiles = ['debug', 'release'] if args.profile == 'both' else [args.profile]
    if args.output and (len(targets) > 1 or len(profiles) > 1):
        parser.error('--output requires one target and one profile')
    try:
        for target in targets:
            for profile in profiles:
                result = build(target, profile, args.output or ROOT/'build'/'weact-core-pascal'/target/profile,
                               args.rtc_clock)
                print(f'{target} / 01-RTC / {profile}: {result["flashBytes"]} bytes Flash')
    except (OSError, ValueError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())

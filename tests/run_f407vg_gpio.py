"""Compare STM32F405RG/F407VG A/B/C register addresses and compiled bit-band GPIO."""
import argparse
import json
import re

import compare_targets as native
import investigate_bits as bits
import run_gpio as gpio
from compat.gpio import gpio_profile
from compat.targets import get_target
from emulator_version import engine_info


ROOT = native.ROOT
DEVICES = {'STM32F405RG': 'f405rg', 'STM32F407VG': 'f407vg'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--target', choices=DEVICES, default='STM32F407VG')
    target = get_target(parser.parse_args().target)
    label = DEVICES[target.name]
    work = ROOT / 'build' / (label+'-gpio')
    native.WORK = work / 'native'
    bits.WORK = work / 'probe'
    gpio.WORK = work / 'arm-pascal'
    source = bits.prepare()
    compiler = native.prepare_native(target)
    profile = gpio_profile(target.name)
    defs = compiler / 'Defs' / (target.name+'.mpas')
    definitions = defs.read_text(encoding='cp1251')
    for register, address in profile.registers.items():
        match = re.search(r'\b'+register+r'\s*:\s*dword;\s*absolute\s*(0x[0-9a-f]+)', definitions, re.I)
        assert match and int(match[1],16) == address, register
    regs = bits.addresses(compiler, target)
    expected, trace = bits.reference(target, regs)
    out, built = native.build_native(compiler, target, source, [])
    actual = bits.observe(out, built, target, compiler)
    assert actual['values'] == expected and bits.normalize(actual['trace']) == trace
    report = {'status': 'passed', 'hardwareTested': False, 'emulator': engine_info(),
              'registers': profile.registers, 'definitionsSha256': native.sizes.sha(defs),
              'mPARM': {'binSha256': built['sha256'], 'values': len(expected), 'transactions': len(trace)},
              'profiles': {}}
    translated = gpio.source_with_layer(source, target, regs)
    for name in ('debug', 'release'):
        out, meta = gpio.compile_source(translated, target, name, 'port-a')
        actual = gpio.observe_port(out, meta, target, compiler, regs)
        assert actual['values'] == expected and bits.normalize(actual['trace']) == trace
        report['profiles'][name] = dict(meta, values=len(expected), transactions=len(trace))
        print(f'{target.name} {name}: {len(expected)} values and {len(trace)} GPIO bus accesses', flush=True)
    (ROOT / 'reports' / (label+'-gpio-probe.json')).write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()

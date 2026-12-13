"""Verify the F401RC and F401RE conversions against their own vendor targets."""
import json
import struct
from pathlib import Path
from unittest.mock import patch

import run_f401_signed as signed
import run_f401_unsigned as unsigned
from compat.targets import get_target

WORK = signed.ROOT/'build/f401-r-series'
DEVICES = {'STM32F401RC': (256, 64), 'STM32F401RE': (512, 96)}


def verify_series(target, module, is_signed):
    root = module.WORK
    result = json.loads((root/'verified.json').read_bytes())
    assert result['target'] == target.name and not result['hardwareTested']
    assert result['lowering'] == signed.sha(signed.ROOT/'compat/extended_narrowing.py')
    original = root/'pristine/compiler'
    device = signed.legacy.native_config(target)[0]
    assert device == target.name
    vendor = signed.legacy.machine(target, original)
    assert vendor['regions'][0] == (0, target.flash_bytes)
    assert vendor['ramRegions'] == [(target.ram_base, target.ram_bytes)]
    inputs = result['nativeInputs'] if is_signed else result['native']['inputs']
    suites = result['native'] if is_signed else result['native']['suites']
    for suffix in ('.mlk', '.mpas'):
        definition = 'Defs/'+device+suffix
        assert inputs[str(Path(definition))] == signed.sha(original/definition)
    assert suites.keys() == result['images'].keys()
    rows = {}
    for name, suite in result['images'].items():
        probes = suites[name]
        assert set(probes['modes']) == set(signed.OPTIONS)
        for option, row in probes['modes'].items():
            folder = root/'native'/name/option/device/'mikroPascal'
            assert signed.sha(folder/(name+'.mpas')) == probes['source']
            assert signed.sha(folder/(name+'.bin')) == row['sha256']
            assert ('Name='+device) in (folder/(name+'.mppar')).read_text('ascii').splitlines()
        assert len(suite['images']) == 4
        for mode, row in suite['images'].items():
            folder = root/'images'/name/mode
            data = (folder/(name+'.bin')).read_bytes()
            sp, pc = struct.unpack_from('<II', data)
            assert sp == target.stack_top and pc & 1
            assert target.flash_base <= pc-1 < target.flash_base+len(data)
            assert len(data) == row['flash'] <= target.flash_bytes
            assert len(suite['expected']) == row['checks']
            assert row['sha256'] == signed.sha(folder/(name+'.bin'))
            row['disassembly'] = signed.sha(folder/(name+'.disasm.txt'))
        rows[name] = dict(source=suite['source'], nativeSource=probes['source'],
                          modes={k: {key: value for key, value in v.items() if key != 'changedAfter'}
                                 for k, v in probes['modes'].items()}, images=suite['images'])
    return inputs, rows, result.get('diagnostics', {})


def run(name):
    target = get_target(name)
    flash, ram = DEVICES[name]
    assert (target.flash_bytes, target.ram_bytes) == (flash*1024, ram*1024)
    root = WORK/name
    # The original drivers use module-level settings. Both need the selected
    # target because unsigned conversions reuse the signed mPARM runner.
    with patch.object(signed, 'TARGET', target), patch.object(unsigned, 'TARGET', target), \
            patch.object(signed, 'WORK', root/'signed'), patch.object(unsigned, 'WORK', root/'unsigned'):
        signed.main()
        unsigned.main()
        inputs, rows, diagnostics = verify_series(target, signed, True)
        other, extra, _ = verify_series(target, unsigned, False)
    assert inputs == other and not rows.keys() & extra.keys()
    rows.update(extra)
    arm = [item for suite in rows.values() for item in suite['images'].values()]
    native = [item for suite in rows.values() for item in suite['modes'].values()]
    assert len(arm) == len(native) == 36 and len({v['compiler'] for v in arm}) == 1
    assert sum(v['checks'] for v in arm) == 9276
    assert sum(len(v['differences']) for v in native) == 34
    assert len(diagnostics) == 10
    return dict(target=target.report(), initialSP=hex(target.stack_top), inputs=inputs,
                suites=rows, diagnostics=diagnostics)


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    results = {device: run(device) for device in DEVICES}
    report = dict(hardwareTested=False, model='Cortex-M4', options=signed.OPTIONS,
                  lowering=signed.sha(signed.ROOT/'compat/extended_narrowing.py'), devices=results)
    (WORK/'verified.json').write_bytes((json.dumps(report, indent=2)+'\n').encode('ascii'))


if __name__ == '__main__':
    main()

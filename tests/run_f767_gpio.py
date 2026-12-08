"""Exercise production GPIO sbit lowering for STM32F767ZI ports C through G."""

import json

import apc
from compat.frontend import CompatibilityError
from compat.gpio import gpio_profile
from compat.targets import get_target
import run_dma_config as probe
from run_systick_legacy import sha


ROOT = apc.ROOT
WORK = ROOT / 'build/f767-gpio'
TARGET = get_target('STM32F767ZI')
NAME = 'F767GpioProbe'
PORTS = (('C', 0), ('D', 3), ('E', 5), ('F', 8), ('G', 15))


def check_diagnostic():
    unit = probe.write(WORK / 'inputs/BadPort.mpas', '''unit BadPort;
var
  Led: sbit at GPIOH_ODR.1;
implementation
end.
''')
    source = probe.write(WORK / 'inputs/BadPortProgram.mpas', '''program BadPortProgram;
uses BadPort;
begin Led:=1; end.
''')
    try:
        apc.build(source, [unit], WORK / 'diagnostic', 'release', target=TARGET.name)
    except CompatibilityError as err:
        assert (err.path, err.line, err.code) == (str(unit.resolve()), 3, 'MP022'), err
        assert 'GPIO001' in str(err)
        return {'source': unit.name, 'line': err.line, 'code': err.code}
    raise AssertionError('GPIOH access accepted')


def prepare():
    profile = gpio_profile(TARGET.name)
    declarations, commands, events = [], [], []
    for index, (port, bit) in enumerate(PORTS):
        output = f'Output{port}'
        source = f'Input{port}'
        odr = profile.resolve(f'GPIO{port}_ODR', bit, write=True)
        idr = profile.resolve(f'GPIO{port}_IDR', bit)
        declarations.extend((f'{output}: sbit at GPIO{port}_ODR.{bit};',
                             f'{source}: sbit at GPIO{port}_IDR.{bit};'))
        commands.extend((f'{output} := {source};', f'Results[{2*index}] := {output};',
                         f'{output} := Payload;', f'Results[{2*index+1}] := {output};'))
        old = 0xA5A50000 | (0x9683 & ~(1 << bit))
        on = old | (1 << bit)
        events.extend((('read', idr, 4, 1 << bit), ('read', odr, 4, old), ('write', odr, 4, on),
                       ('read', odr, 4, on), ('read', odr, 4, on), ('write', odr, 4, old),
                       ('read', odr, 4, old)))
    source = probe.write(WORK / 'inputs' / f'{NAME}.mpas',
                         f'program {NAME};\nvar Results: array[0..10] of DWord; Payload: Byte;\n'
                         + '\n'.join(declarations) + '\nbegin\nPayload := 254;\n' + '\n'.join(commands)
                         + '\nResults[10] := $600D0099; while true do;\nend.\n')
    return source, events


def main():
    source, events = prepare()
    report = {'status': 'passed', 'hardwareTested': False,
              'sourceSha256': sha(source), 'eventsPerImage': len(events), 'images': [],
              'rejectedImport': check_diagnostic()}
    for profile in ('release', 'debug'):
        folder = WORK / profile
        result = apc.build(source, [], folder, profile, target=TARGET.name)
        assert sha(folder / f'{NAME}.bin') == result['sha256']
        values, _ = probe.observe(folder, TARGET, events, image_name=NAME, result_count=10)
        assert values == [1, 0] * 5
        report['images'].append({'profile': profile, 'imageSha256': result['sha256'],
                                 'disasmSha256': sha(folder / f'{NAME}.disasm.txt'), 'values': values})
    (ROOT / 'reports/f767-gpio.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print('GPIO C through G preserve adjacent bits and reject GPIOH before code generation.', flush=True)


if __name__ == '__main__':
    main()

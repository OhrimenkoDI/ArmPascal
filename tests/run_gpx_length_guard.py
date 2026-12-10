"""Compare bounded length guards with a mathematical oracle and mPARM."""
import json

import apc
import compare_targets as native
from arm_emulator import execute_target
from compat.targets import get_target
from run_record_strings import native_values


WORK = apc.ROOT / 'build/gpx-length-guard'
NAME = 'LengthCapacityProbe'
MARKER = 0x600D00B8
CAPACITY = 8192
USAGES = (0, 7680, 7681, 7682, 7935, 7936, 7937, 8191, 8192, 8193, 65535)
STRING_LENGTHS = ((0,0), (1,1), (256,255))


def program():
    expected, statements = [], []
    for left,right in STRING_LENGTHS:
        strings = 'X'*min(left,255), 'Y'*right
        statements.append(f"  FirstText:='{strings[0]}'; SecondText:='{strings[1]}';")
        if left > 255:
            statements.append('  FirstText[255]:=88; FirstText[256]:=0;')
        for used in USAGES:
            position = len(expected)
            statements.append(f'  Results[{position}]:=IsFull({used}); Results[{position+1}]:=HasRoom({used});')
            expected.extend((int(left+right > CAPACITY-used), int(left <= CAPACITY-used)))
    return '\r\n'.join([
        f'program {NAME};',
        f'const Capacity={CAPACITY};',
        f'var Results:array[0..{len(expected)}] of DWord; FirstText,SecondText:string[300];',
        'function IsFull(Used:Word):Byte;',
        'begin',
        '  Result:=0;',
        '  if (Length(FirstText)+Length(SecondText)) > (Capacity-Used) then Result:=1;',
        'end;',
        'function HasRoom(Used:Word):Byte;',
        'begin',
        '  Result:=0;',
        '  if Length(FirstText) <= Capacity-Used then Result:=1;',
        'end;',
        'begin', *statements, f'  Results[{len(expected)}]:={MARKER};',
        '  while true do;', 'end.', '',
    ]), expected


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    source = WORK / (NAME + '.mpas')
    code, expected = program()
    source.write_bytes(code.encode('ascii'))
    native.WORK = WORK / 'native'
    native_target = get_target('STM32H743VI')
    compiler = native.prepare_native(native_target)
    native_out, legacy = native.build_native(
        compiler, native_target, source, [], options=('-SSA', '-O11111114'),
        libraries=('__Lib_String.emcl',),
    )
    native_result = native_values(native_out, legacy, native_target, compiler, NAME, len(expected), MARKER)
    native_expected = [
        check
        for left,right in STRING_LENGTHS
        for used in USAGES
        for check in (int(left+right > ((CAPACITY-used) & 0xFFFF)),
                      int(left <= ((CAPACITY-used) & 0xFFFF)))
    ]
    assert native_result == native_expected, (native_result, native_expected)
    differences = [i for i, (a, b) in enumerate(zip(expected, native_result)) if a != b]
    print('mPARM differences:', differences, flush=True)
    images = []
    for name in ('STM32H743VI', 'STM32H723ZG', 'STM32F401RC'):
        target = get_target(name)
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            built = apc.build(source, [], out, profile, target=name)
            values, _ = execute_target(out, NAME, len(expected), MARKER, target)
            assert values == expected, (name, profile, values)
            images.append({'target': name, 'profile': profile, 'sha256': built['sha256']})
            print(name, profile, len(values), 'capacity checks passed', flush=True)
    (WORK / 'results.json').write_text(json.dumps({
        'values': expected, 'nativeValues': native_result, 'nativeDifferences': differences,
        'nativeSha256': legacy['sha256'], 'images': images,
    }, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()

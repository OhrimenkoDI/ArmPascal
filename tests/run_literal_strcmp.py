"""Compare StrCmp literals on ARM Pascal and the installed mPARM."""
import argparse
import json

import apc
import compare_targets as native
from arm_emulator import execute_target
from compat.targets import get_target
from run_record_strings import native_values


WORK = apc.ROOT / 'build/literal-strcmp'
NAME = 'LiteralStrCmpProbe'
MARKER = 0x600D00B1
CASES = (
    ('', ''), ('', 'A'), ('A', ''), (' ', ' '), ('A', 'Z'),
    ('Z', 'A'), ('ab', 'abc'), ('abc', 'ab'), ('abz', 'abq'),
    ('W' * 255, 'W' * 255), ('W' * 255, 'W' * 254 + 'Z'),
)


def program():
    expected = []
    statements = []
    literal_first = []

    def store(expression, value, *, reversed_literal=False):
        if reversed_literal:
            literal_first.append(len(expected))
        statements.append(f'  Results[{len(expected)}]:={expression};')
        expected.append(value & 0xFFFFFFFF)

    for text, literal in CASES:
        left, right = text.encode('ascii') + b'\0', literal.encode('ascii') + b'\0'
        difference = next((a - b for a, b in zip(left, right) if a != b), 0)
        statements.append(f"  Input:='{text}';")
        store(f"DWord(LongInt(StrCmp(Input,'{literal}')))", difference)
        store(f"DWord(LongInt(StrCmp('{literal}',Input)))", -difference, reversed_literal=True)
    statements.append("  Input:='abzX'; Input[2]:=0;")
    store("DWord(LongInt(StrCmp(Input,'ab')))", 0)
    store('Input[3]', 88)
    statements.append("  Input:='a'; Input[0]:=255;")
    store("DWord(LongInt(StrCmp(Input,'A')))", 190)
    store("DWord(LongInt(StrCmp('A',Input)))", -190, reversed_literal=True)
    store("SizeOf(StrCmp(Input,'A'))", 2)
    store("DWord(LongInt(Compare(Input)))", 223)
    store("DWord(LongInt(StrCmp('ok',FixedText)))", 0, reversed_literal=True)
    statements.append("  SmallText:='ab';")
    store("DWord(LongInt(StrCmp(SmallText,'abcd')))", -99)
    store("DWord(LongInt(StrCmp('abcd',SmallText)))", 99, reversed_literal=True)
    return '\r\n'.join([
        f'program {NAME};',
        "const FixedText:string[2]='ok';",
        f'var Results:array[0..{len(expected)}] of DWord;',
        '    Input:string[255]; SmallText:string[2];',
        'function Compare(var Value:string):Integer;',
        "begin Result:=StrCmp(Value,' '); end;",
        'begin', *statements, '  Results[%d]:=$%08X;' % (len(expected), MARKER),
        '  while true do;', 'end.', '',
    ]), expected, literal_first


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native-only', action='store_true')
    args = parser.parse_args()
    source = WORK / (NAME + '.mpas')
    source.parent.mkdir(parents=True, exist_ok=True)
    data, expected, literal_first = program()
    source.write_bytes(data.encode('ascii'))
    native.WORK = WORK / 'native'
    target = get_target('STM32H743VI')
    compiler = native.prepare_native(target)
    native_out, reference = native.build_native(
        compiler, target, source, [], libraries=('__Lib_String.emcl',),
    )
    values = native_values(native_out, reference, target, compiler, NAME, len(expected), MARKER)
    native_expected = [0 if i in literal_first else value for i, value in enumerate(expected)]
    assert values == native_expected, (values, native_expected)
    differences = [i for i, (left, right) in enumerate(zip(values, expected)) if left != right]
    print(target.name, len(values) - len(differences), 'mPARM results matched,',
          len(differences), 'literal-first discrepancies', flush=True)
    if args.native_only:
        return
    images = []
    for name in ('STM32H743VI', 'STM32H723ZG', 'STM32F401RC'):
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            built = apc.build(source, [], out, profile, target=name)
            values, _ = execute_target(out, NAME, len(expected), MARKER, get_target(name))
            assert values == expected, (name, profile, values, expected)
            images.append({'target': name, 'profile': profile, 'sha256': built['sha256']})
            print(name, profile, len(values), 'results matched', flush=True)
    (WORK / 'results.json').write_text(json.dumps({
        'values': expected, 'nativeValues': native_expected, 'nativeDifferences': differences,
        'nativeSha256': reference['sha256'], 'images': images,
    }, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()

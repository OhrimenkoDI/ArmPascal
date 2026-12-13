"""Verify 16-bit arguments in source-level callback fields and copied variables."""
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests'), str(ROOT/'tmp/testdeps')]
import apc
import compare_targets as legacy
from arm_emulator import execute_target
from compat.targets import get_target
from run_record_strings import native_values

WORK = ROOT/'build/callback-word-1102'
NAME = 'CallbackWord'
MARKER = 0x600D1122
CPUS = ('STM32G030F6', 'STM32F103RB', 'STM32F401CC', 'STM32F401RC', 'STM32F401RE',
        'STM32F405RG', 'STM32F407VG', 'STM32F767ZI', 'STM32H743VI', 'STM32H723ZG')
WORDS = (0, 1, 255, 256, 257, 32767, 32768, 0xA55A, 0xFF00, 65534, 65535)


def source():
    expected = [4, 8]
    calls = []
    for value in WORDS:
        calls.append(f'  Check({value});')
        high, low = divmod(value, 256)
        expected.extend([value, high, low, high, value, low])
    text = f"""program {NAME};
type TReader = function(P:^Byte; N:Word):Byte;
     TContainer = record Tag:DWord; Reader:^TReader; end;
var Holder:TContainer; CopyFn:^TReader;
    Seen: Word; Cell: Byte; Index: Word;
    Results: array[0..{len(expected)}] of DWord;

function Split(P:^Byte; N:Word):Byte;
begin
  Seen := N;
  P^ := N and 255;
  Result := N shr 8;
end;

procedure Check(Value:Word);
begin
  Cell := 17;
  Results[Index+1] := Holder.Reader^(@Cell,Value);
  Results[Index] := Seen;
  Results[Index+2] := Cell;
  Cell := 33;
  Seen := 0;
  Results[Index+3] := CopyFn^(@Cell,Value);
  Results[Index+4] := Seen;
  Results[Index+5] := Cell;
  Index := Index+6;
end;

begin
  Holder.Reader := @Split;
  CopyFn := Holder.Reader;
  Results[0] := SizeOf(CopyFn);
  Results[1] := SizeOf(Holder);
  Index := 2;
{chr(10).join(calls)}
  Results[{len(expected)}] := {MARKER};
  while true do;
end.
"""
    path = WORK/'inputs'/(NAME+'.mpas')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace('\n','\r\n').encode('ascii'))
    return path, expected


def native(path, expected, target):
    device = legacy.native_config(target)[0]
    if target.name == 'STM32H723ZG' and not (legacy.sizes.IDE/'Defs'/(device+'.mlk')).is_file():
        return dict(skipped='No STM32H723ZG.mlk in vendor installation')
    with patch.object(legacy, 'WORK', WORK/'control'/target.name):
        compiler = legacy.prepare_native(target)
        out, meta = legacy.build_native(compiler, target, path, [])
    values = native_values(out, meta, target, compiler, NAME, len(expected), MARKER)
    assert values == expected, (target.name, values)
    return dict(device=device, sha256=meta['sha256'], checks=len(values), compiler=sha256((compiler/'mPARM.exe').read_bytes()).hexdigest())


def image(path, expected, target, profile):
    out = WORK/'images'/target.name/profile
    meta = apc.build(path, [], out, profile, target=target.name)
    assert meta['target'] == target.name and meta['profile'] == profile
    assert sha256((out/(NAME+'.bin')).read_bytes()).hexdigest() == meta['sha256']
    code = (out/(NAME+'.disasm.txt')).read_text('ascii')
    match = re.search(r'^\w+ <P\$CALLBACKWORD_\$\$_CHECK\$WORD>:\n(.*?)(?:\n\n|\Z)', code, re.M | re.S)
    assert match and len(re.findall(r'\bblx\s+r\d+', match[1])) == 2, target.name
    values, stats = execute_target(out, NAME, len(expected), MARKER, target)
    assert values == expected, (target.name, profile, values)
    return dict(sha256=meta['sha256'], checks=len(values), compiler=meta['compilerSha256'],
                flash=meta['flashBytes'], ram=meta['staticRamBytes'], stack=stats['observedStackBytes'])


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    path, expected = source()
    rows = {}
    for cpu in CPUS:
        target = get_target(cpu)
        rows[cpu] = dict(native=native(path, expected, target),
                         debug=image(path, expected, target, 'debug'),
                         release=image(path, expected, target, 'release'))
    result = dict(hardwareTested=False, inputs=WORDS, expected=expected, targets=rows,
                  source=sha256(path.read_bytes()).hexdigest())
    (WORK/'verified.json').write_bytes((json.dumps(result, indent=2)+'\n').encode())


if __name__ == '__main__':
    main()

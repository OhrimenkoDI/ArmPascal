"""F401CC boundary tests for binary64 narrowing to unsigned storage."""
from pathlib import Path
import json
import math
import re
import struct
from unittest.mock import patch

import run_f401_signed as signed
import run_extended_narrowing as standard
from run_f401_signed import TARGET, ROOT, OPTIONS, apc, legacy, execute_target, sha

WORK = ROOT/'build/f401-unsigned'
NAME = 'Unsigned401'
MARKER = 0x600D5132
EXTRA = [math.nextafter(float(n), d) for n in
         (-2**31, -65536, -256, -1, 0, 1, 256, 65536, 2**31, 2**32)
         for d in (-math.inf, math.inf)]
BITS = list(dict.fromkeys([*standard.BITS, *signed.scalar.BITS,
                          *(struct.unpack('<Q', struct.pack('<d', n))[0] for n in EXTRA)]))
COLUMNS = ('byte', 'word', 'dword', 'Byte(X)', 'Word(X)', 'DWord(X)', 'result DWord', 'half')


def expected():
    values = []
    for bits in BITS:
        x, = struct.unpack('<d', struct.pack('<Q', bits))
        row = [standard.oracle(bits, x, mask) for mask in (255, 65535, 4294967295)]
        values.extend(row+row+[row[2], standard.oracle(bits, x/2.0, 0xFFFFFFFF)])
    return values


def source(folder, native):
    folder.mkdir(parents=True, exist_ok=True)
    file = folder/(NAME+'.mpas')
    n = len(BITS)*len(COLUMNS)
    lines = [f'program {NAME};', f'var Results: array[0..{n}] of DWord;',
             '    X: Extended; Index: Word;']
    if native:
        lines.append('    Raw: ^DWord;')
    lines.extend(['function ReturnDWord(V: Extended): DWord;',
                  'begin Result:=V; end;',
                  'function Half(V: Extended): DWord;',
                  'begin Result:=V / 2.0; end;',
                  'procedure Check(V: Extended);',
                  'var B: Byte; W: Word; D: DWord;', 'begin',
                  '  B:=V; W:=V; D:=V;',
                  '  Results[Index]:=B; inc(Index);',
                  '  Results[Index]:=W; inc(Index);',
                  '  Results[Index]:=D; inc(Index);',
                  '  Results[Index]:=Byte(V); inc(Index);',
                  '  Results[Index]:=Word(V); inc(Index);',
                  '  Results[Index]:=DWord(V); inc(Index);',
                  '  Results[Index]:=ReturnDWord(V); inc(Index);',
                  '  Results[Index]:=Half(V); inc(Index);',
                  'end;', 'begin', '  Index:=0;'])
    for bits in BITS:
        lo, hi = '$%08X' % (bits & 0xFFFFFFFF), '$%08X' % (bits >> 32)
        if native:
            lines += ['  Raw:=^DWord(@X);', f'  Raw^:={lo};', '  inc(Raw);', f'  Raw^:={hi};']
        else:
            lines += [f'  System.PLongWord(@X)^:={lo};',
                      f'  System.PLongWord(System.PtrUInt(@X)+4)^:={hi};']
        lines.append('  Check(X);')
    lines.extend([f'  Results[{n}]:={MARKER};', '  while true do;', 'end.', ''])
    file.write_bytes('\r\n'.join(lines).encode('ascii'))
    return file


def standard_expected():
    values = []
    for bits in standard.BITS:
        x, = struct.unpack('<d', struct.pack('<Q', bits))
        values.extend((standard.oracle(bits, x, 255), standard.oracle(bits, x, 65535),
                       standard.oracle(bits, x/100, 65535), standard.oracle(bits, x, 4294967295)))
    values.extend((48+i//10)*256+48+i%10 for i in range(100))
    return values


def native_control(suites):
    from types import SimpleNamespace
    with patch.object(legacy, 'WORK', WORK/'pristine'):
        pristine = legacy.prepare_native(TARGET)
    device, folder, libs = legacy.native_config(TARGET)
    names = ['mPARM.exe', 'Defs/'+device+'.mlk', 'Defs/'+device+'.mpas',
             *['Uses/'+folder+'/'+lib for lib in libs]]
    manifest = {str(Path(name)): sha(pristine/name) for name in names}
    with patch.object(legacy, 'WORK', WORK/'native'):
        compiler = legacy.prepare_native(TARGET)
    records = {}
    for name, generator, reference, marker in suites:
        path = generator(WORK/'inputs'/name/'native', True)
        suite = SimpleNamespace(NAME=name, MARKER=marker)
        rows = {}
        for mode in OPTIONS:
            with patch.object(signed, 'WORK', WORK):
                row = signed.original(compiler, path, suite, reference, mode, manifest)
            before = row.pop('inputsBefore')
            assert before == manifest
            rows[mode] = row
            print(name, mode, len(row['differences']), row['differences'][:3], flush=True)
        records[name] = dict(source=sha(path), modes=rows)
    return dict(inputs=manifest, suites=records)


def probes():
    return [(NAME, source, expected(), MARKER),
            (standard.NAME, standard.source, standard_expected(), standard.MARKER)]


def run_image(name, path, reference, marker, profile, fpu):
    folder = WORK/'images'/name/(profile+'-'+fpu)
    result = apc.build(path, [], folder, profile, target=TARGET.name, fpu=fpu)
    assert result['target'] == TARGET.name
    assert result['fpu'] == ('SOFT' if fpu == 'soft' else 'FPV4_S16')
    assert result['compilerSha256'] == result['rtlCompilerSha256']
    assert sha(folder/(name+'.bin')) == result['sha256']
    values, stats = execute_target(folder, name, len(reference), marker, TARGET)
    differences = [(i, a, b) for i, (a, b) in enumerate(zip(values, reference, strict=True)) if a != b]
    assert not differences, (name, profile, fpu, differences[:10])
    code = (folder/(name+'.disasm.txt')).read_text('ascii')
    calls = re.findall(r'\bbl\s+\w+ <[^>]*MIKROTRUNCEXTENDEDTOUNSIGNED\$', code)
    assert len(calls) == (8 if name == NAME else 4), (name, len(calls))
    assert 'MIKROTRUNCEXTENDEDTOSIGNED' not in code
    assert not re.search(r'\bv\w+(?:\.\w+)?\.f64\b', code)
    assert '<float64_mul>' in code or '<float64_div>' in code
    return dict(sha256=result['sha256'], flash=result['flashBytes'], ram=result['staticRamBytes'],
                compiler=result['compilerSha256'], rtl=result['rtlFingerprint'], checks=len(values),
                stack=stats['observedStackBytes'], unsignedCallSites=len(calls))


def check_arm():
    result = {}
    for name, generator, reference, marker in probes():
        path = generator(WORK/'inputs'/name/'arm', False)
        rows = {}
        for profile in ('debug', 'release'):
            for fpu in ('auto', 'soft'):
                rows[profile+'-'+fpu] = run_image(name, path, reference, marker, profile, fpu)
        result[name] = dict(source=sha(path), expected=reference, images=rows)
    return result


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    images = check_arm()
    native = native_control(probes())
    for name, info in native['suites'].items():
        for option, row in info['modes'].items():
            assert not row['differences'], (name, option, row['differences'][:10])
    rows = [r for s in images.values() for r in s['images'].values()]
    assert len(rows) == 8 and len({r['compiler'] for r in rows}) == 1
    assert sum(r['checks'] for r in rows) == 2768
    result = dict(hardwareTested=False, model='Cortex-M4', target=TARGET.name,
                  inputs=[f'{bits:016x}' for bits in BITS], columns=COLUMNS,
                  lowering=sha(ROOT/'compat/extended_narrowing.py'), images=images,
                  native=native, options=OPTIONS)
    (WORK/'verified.json').write_bytes((json.dumps(result, indent=2)+'\n').encode('ascii'))


if __name__ == '__main__':
    main()

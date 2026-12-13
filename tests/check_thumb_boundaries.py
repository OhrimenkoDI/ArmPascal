"""D195. Thumb-1 SP adjustment around immediate limits with and without a fifth argument."""
import argparse
import json
from pathlib import Path
import re
import tempfile
from unittest.mock import patch

from check_thumb_frame import bench, call

SIZES = tuple(edge+i for edge in (508,1016) for i in range(-64,17,4))


def source(stacked):
    lines = ['program EabiHeap;', '{$mode objfpc}{$H-}', 'var Output:LongWord;',
             'function Tiny(X:LongWord):LongWord; cdecl;', 'begin Result:=X+3; end;']
    for n in SIZES:
        lines.extend([f'function Frame{n}(A,B,C,D,E:LongWord):LongWord; cdecl;',
                      f'var Bytes:array[0..{n-1}] of Byte;', 'begin',
                      '  Bytes[0]:=A+B;', f'  Bytes[{n-1}]:=C+D;',
                      f'  Result:=Tiny(Bytes[0])+Bytes[{n-1}]+E;', 'end;'])
    lines.extend(['begin', '  Output:=0;'])
    for n in SIZES:
        lines.append(f'  Output:=Output+Frame{n}(1,2,3,4,5);')
    text = '\n'.join(lines+['  while True do;', 'end.', ''])
    if not stacked:
        text = text.replace('D,E:', 'D:').replace('+E;', ';').replace('4,5);','4);')
    return text


def check(out, target, stacked):
    asm = (out/'disasm.txt').read_text()
    rows = []
    immediates = set()
    register_pairs = 0
    for n in SIZES:
        name = f'FRAME{n}'
        extra = [0x12345678] if stacked else []
        info = call(out,target,name,[11,22,33,44]+extra,sum(extra)+113,check_nested=True)
        code = asm.split('_$$_'+name+'$',1)[1].split('\n\n')[0]
        sp = info['sp']-info['nestedSp'][0]
        assert n<=sp<=n+128, (n,sp)
        adjust = re.findall(r'\b(?:add|sub)\s+sp, [^;\n\t]+',code)
        if any('sp, r' in op for op in adjust):
            assert len(adjust)==2 and all('sp, r' in op for op in adjust), adjust
            register_pairs += 1
        else:
            def delta(op):
                return sum(int(line.split('#')[1]) for line in adjust if line.startswith(op))
            assert 0<delta('sub')==delta('add')<=1016, adjust
            immediates.add(delta('sub'))
        rows.append(dict(size=n,depthAtCall=sp,peak=info['stack'],adjust=adjust))
    required = {500,508,516,1012} if stacked else {504,512,1008,1016}
    assert register_pairs and required<=immediates, (register_pairs,immediates)
    return dict(binary=bench.sha(out/'image.bin'),rows=rows)


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler',required=True,type=Path)
    exe = parser.parse_args().compiler.resolve()
    work = Path(tempfile.mkdtemp(prefix='edges-',dir=bench.ROOT/'build'))
    print(work,flush=True)
    bench.setup(work)
    from compat.targets import get_target
    target = get_target('STM32G030F6')
    units = bench.cli(exe,target.name)
    inputs = json.loads((units/'rtl-result.json').read_bytes())['inputs']
    assert inputs['compilerSha256']==bench.sha(exe) and inputs['abiFlag']=='-CaEABI'
    gnu = bench.rtl['gnu_tools'](None)
    results = dict(hardwareTested=False,compiler=bench.sha(exe),target=target.name)
    for group,stacked in [('four',False), ('five',True)]:
        results[group] = {}
        with patch.object(bench,'SOURCE',source(stacked)):
            for mode in ('debug','release'):
                out = bench.link(exe,units,work/group,target,mode,gnu)
                results[group][mode] = check(out,target,stacked)
    (work/'verified.json').write_bytes((json.dumps(results,indent=2)+'\n').encode())


if __name__ == '__main__':
    main()

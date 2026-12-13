"""Cortex-M execution of shadowed locals across long WITH blocks and calls."""
from pathlib import Path
import hashlib
import json
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tmp/testdeps')]
from run_record_layout import observe
from compat.targets import get_target
import apc

WORK = ROOT/'build/with-shadow'
SEEDS = (0, 7, 257, 65535)
ROUNDS = 64
MARKER = 0x600D0B17


def make_probe():
    names = [f'L{i}' for i in range(16)]
    outputs = ['Packet', 'Tag', 'Item.Tag', 'Item.Acc', 'Carry', *names]
    size = len(outputs)*len(SEEDS)
    lines = [
        'program WithShadow;',
        'type TPacket=record B0,B17:Byte; end;',
        '     TItem=record Tag,Acc:DWord; end;',
        f'var Results:array[0..{size+2}] of DWord;',
        '    Packet:TPacket; Item:TItem;',
        'procedure MixState(var X:DWord; A,B,C,D,E:DWord);',
        'begin X:=(X xor A)+(B xor C)+(D xor E); end;',
        'procedure Exercise(Seed,Offset:DWord);',
        'var Packet,Tag,Carry:DWord;',
        '    '+','.join(names)+':DWord;',
        'begin',
        '  Packet:=Seed+100000; Tag:=Seed+200000; Carry:=Seed+300000;',
        *[f'  {name}:=(Seed xor {i*313})+{i*997};' for i,name in enumerate(names)],
        '  Item.Tag:=Seed+17; Item.Acc:=Seed+31;',
        '  with Item do begin',
    ]
    for j in range(ROUNDS):
        lines.extend([f'    Tag:=(Tag xor {j*71})+{j+1};', f'    Acc:=Acc+Tag+{names[j%16]};'])
        if j % 8 == 3:
            lines.append('    MixState(Acc,Tag,Packet,L3,L9,Carry);')
    lines.extend(['  end;', '  MixState(Carry,Packet,Tag,L0,L11,L15);'])
    lines.extend(f'  Results[Offset+{i}]:={value};' for i,value in enumerate(outputs))
    lines.extend(['end;', 'begin', '  Packet.B0:=165; Packet.B17:=90;'])
    lines.extend(f'  Exercise({seed},{i*len(outputs)});' for i,seed in enumerate(SEEDS))
    lines.extend([f'  Results[{size}]:=Packet.B0; Results[{size+1}]:=Packet.B17;',
                  f'  Results[{size+2}]:=$600D0B17;', '  while True do;', 'end.', ''])
    return '\r\n'.join(lines).encode('ascii')


def reference(seed):
    packet, local_tag, carry = seed+100000, seed+200000, seed+300000
    saved = [(seed ^ (313*i)) + 997*i for i in range(16)]
    tag, acc = seed+17, seed+31
    for j in range(ROUNDS):
        tag = (tag ^ (71*j)) + j+1
        acc += tag + saved[j % 16]
        if j % 8 == 3:
            acc = (acc ^ tag) + (packet ^ saved[3]) + (saved[9] ^ carry)
    carry = (carry ^ packet) + (local_tag ^ saved[0]) + (saved[11] ^ saved[15])
    return [packet, local_tag, tag, acc, carry, *saved]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    WORK.mkdir(parents=True, exist_ok=True)
    source = WORK/'WithShadow.mpas'
    source.write_bytes(make_probe())
    expected = [n for s in SEEDS for n in reference(s)] + [165, 90]
    assert all(0 <= n < 2**32 for n in expected)
    files = [source, Path(__file__).resolve(), ROOT/'compat/record_members.py',
             ROOT/'fpc-arm/source/compiler/ppcrossarm.exe', ROOT/'tests/run_record_layout.py']
    rows = []
    for name in ('STM32G030F6', 'STM32F103RB', 'STM32F401CC', 'STM32F767ZI', 'STM32H743VI'):
        target = get_target(name)
        for profile in ('debug', 'release'):
            out = WORK/name/profile
            info = apc.build(source, [], out, profile, target=name)
            assert sha(out/'WithShadow.bin') == info['sha256']
            values, stats = observe(out, source.stem, len(expected), MARKER, target,
                                    watch_symbols=('_$$_EXERCISE$', '_$$_MIXSTATE$'))
            assert values == expected, (name, profile, values)
            calls = stats['watchedCalls']
            assert sorted(calls.values()) == [len(SEEDS), len(SEEDS)*(ROUNDS//8+1)], calls
            assert not stats['unalignedRamAccesses']
            listing = (out/'WithShadow.disasm.txt').read_text()
            sites = re.findall(r'^\s*([0-9a-f]+):.*\bbl\s+\w+ <[^>]*_\$\$_MIXSTATE\$', listing, re.M)
            assert len(sites) == ROUNDS//8+1, sites
            row = dict(target=name, profile=profile, sha256=info['sha256'], flash=info['flashBytes'],
                       staticRam=info['staticRamBytes'], stack=stats['observedStackBytes'],
                       checks=len(values), calls=calls, mixSites=sites, instructions=stats['executedInstructions'])
            rows.append(row)
            print(name, profile, row['checks'], row['stack'], flush=True)
    report = dict(inputs={p.relative_to(ROOT).as_posix():sha(p) for p in files}, seeds=SEEDS,
                  rounds=ROUNDS, expected=expected, hardwareTested=False, rows=rows)
    (WORK/'verified.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())


if __name__ == '__main__':
    main()

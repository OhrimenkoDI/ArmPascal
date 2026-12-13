"""Pass indexed bytes from an imported Char array pointer to an imported Byte parameter."""
from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tmp/testdeps')]
import apc
import arm_emulator as model
from compat.targets import get_target
from unicorn.arm_const import UC_ARM_REG_R0


TARGET = get_target('STM32H743VI')
NAME = 'CharArgument'
SOURCES = {
    'CharData': """unit CharData;
var P:^array[0..255] of Char;
    I:Word;
implementation
end.
""",
    'ByteSink': """unit ByteSink;
var Results:array[0..257] of DWord;
procedure Take(B:Byte);
implementation
procedure Take(B:Byte);
begin
  Results[Results[256]]:=B;
  Inc(Results[256]);
end;
end.
""",
    NAME: """program CharArgument;
uses CharData, ByteSink;
var Backing:array[0..255] of Byte;
    K:Word;
begin
  for K:=0 to 255 do Backing[K]:=(K*73+151) and $FF;
  P:=@Backing;
  Results[256]:=0;
  for K:=0 to 255 do begin
    I:=K;
    Take(P^[I]);
  end;
  Results[257]:=$60131616;
  while true do;
end.
""",
}


def trace(out, expected):
    symbols = {parts[2]: int(parts[0], 16) for line in (out/(NAME+'.symbols.txt')).read_text().splitlines()
               if len(parts := line.split()) == 3}
    backing, = [v for k, v in symbols.items() if k.endswith('_$$_BACKING')]
    take, = [v for k, v in symbols.items() if 'BYTESINK_$$_TAKE$' in k]
    assert TARGET.ram_base <= backing and backing+256 <= TARGET.ram_base+TARGET.ram_bytes
    start = model.Uc.emu_start
    reads, calls = [], []

    def read(cpu, operation, address, width, value, user):
        reads.append((address-backing, width))

    def entry(cpu, pc, width, user):
        calls.append(cpu.reg_read(UC_ARM_REG_R0))

    def instrument(cpu, *args, **kwargs):
        cpu.hook_add(model.UC_HOOK_MEM_READ, read, begin=backing, end=backing+255)
        cpu.hook_add(model.UC_HOOK_CODE, entry, begin=take, end=take)
        return start(cpu, *args, **kwargs)

    with patch.object(model.Uc, 'emu_start', instrument):
        values, stats = model.execute_target(out, NAME, 257, 0x60131616, TARGET)
    assert reads == [(i, 1) for i in range(256)], reads
    assert calls == expected, calls
    assert values == expected+[256], values
    return dict(model=stats['cpuModel'], backing=hex(backing), byteReads=len(reads),
                take=hex(take), argsR0=calls, calls=values[-1], data=values[:-1])


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    root = Path(tempfile.mkdtemp(prefix='ptr-arg-', dir=ROOT/'build'))
    print(root, flush=True)
    hashes = {}
    for name, text in SOURCES.items():
        path = root/(name+'.mpas')
        data = text.replace('\n', '\r\n').encode('ascii')
        path.write_bytes(data)
        hashes[path.name] = sha256(data).hexdigest()
    units = [root/(name+'.mpas') for name in SOURCES if name != NAME]
    # Multiplication by an odd number permutes every byte, distinguishing the data from I.
    expected = [(i*73+151) % 256 for i in range(256)]
    assert sorted(expected) == list(range(256))
    report = dict(target=TARGET.name, hardwareTested=False, sources=hashes, expected=expected)
    for mode in ('debug', 'release'):
        out = root/mode
        image = apc.build(root/(NAME+'.mpas'), units, out, mode, target=TARGET.name)
        digest = sha256((out/(NAME+'.bin')).read_bytes()).hexdigest()
        assert digest == image['sha256']
        report[mode] = dict(sha256=digest, **trace(out, expected))
        print(mode, 'verified all 256 byte arguments')
    (root/'verified.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()

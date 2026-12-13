"""Re-enter an imported call with equal writable literal arguments and an impure key."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tmp/testdeps')]
import apc
from arm_emulator import execute_target
from compat.targets import get_target

NAME = 'LiteralEvaluation'
MARKER = 0x600D1531
HEADER = 'function RecordCall(Key: Word; var Caption: TBig; var Units: TSmall; var LowText, HighText: TSmall): Boolean;'
SOURCES = {
    'Recorder': f"""unit Recorder;
type TBig=string[12]; TSmall=string[8];
var Saved: array[0..31] of DWord;
    Evaluations, Calls: Word;
{HEADER}
implementation
{HEADER}
var Slot: Word;
begin
  Slot:=Calls*16;
  Inc(Calls);
  Saved[Slot]:=Key;
  Saved[Slot+1]:=Evaluations;
  Saved[Slot+2]:=Byte(Caption[0]);
  Saved[Slot+3]:=Byte(Units[0]);
  Saved[Slot+4]:=Byte(LowText[0]);
  Saved[Slot+5]:=Byte(HighText[0]);
  Caption[0]:='A';
  Units[0]:='B';
  LowText[0]:='C';
  HighText[0]:='D';
  Saved[Slot+6]:=Byte(Caption[0]);
  Saved[Slot+7]:=Byte(Units[0]);
  Saved[Slot+8]:=Byte(LowText[0]);
  Saved[Slot+9]:=Byte(HighText[0]);
  Saved[Slot+10]:=Byte(Caption[2]);
  Saved[Slot+11]:=Byte(Units[2]);
  Saved[Slot+12]:=Byte(LowText[2]);
  Saved[Slot+13]:=Byte(HighText[2]);
  Saved[Slot+14]:=Byte(LowText[3]);
  Saved[Slot+15]:=Byte(HighText[3]);
  Result:=True;
end;
end.
""",
    'Caller': """unit Caller;
uses Recorder;
procedure RunProbe;
implementation
function NextKey(Step: Word): Word;
begin
  Inc(Evaluations);
  Result:=Step+10;
end;
procedure RunProbe;
var I: Word;
begin
  Evaluations:=0;
  Calls:=0;
  for I:=0 to 1 do
    RecordCall(NextKey(I),'XYZ','XYZ','XYZ','XYZ');
end;
end.
""",
    NAME: """program LiteralEvaluation;
uses Caller, Recorder;
var Results: array[0..34] of DWord;
    I: Word;
begin
  RunProbe;
  for I:=0 to 31 do Results[I]:=Saved[I];
  Results[32]:=Evaluations;
  Results[33]:=Calls;
  Results[34]:=$600D1531;
  while true do;
end.
""",
}


def expected():
    values = []
    for i in range(2):
        values.extend([10+i, 1+i, *b'XXXX', *b'ABCD', *b'ZZZZ', 0, 0])
    return values+[2, 2]


def trace_entries(target, out, image, compiler=None):
    """Observe argument order and the actual buffer spans at function entry."""
    import struct
    import compare_targets as native
    from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_SP, UC_ARM_REG_XPSR

    if compiler:
        symbols = {row['name']: row['address'] for row in image['symbols']}
        key, record, results = (symbols[name] for name in ('Caller_NextKey', '_RecordCall', '_Results'))
        # mPARM allocates only the three literal bytes and the NUL.
        sizes = [4, 4, 4, 4]
    else:
        symbols = {parts[2]: int(parts[0], 16) for line in (out/(NAME+'.symbols.txt')).read_text().splitlines()
                   if len(parts := line.split()) == 3}
        key, = [v for k, v in symbols.items() if k.startswith('CALLER_$$_NEXTKEY$')]
        record, = [v for k, v in symbols.items() if k.startswith('RECORDER_$$_RECORDCALL$')]
        results, = [v for k, v in symbols.items() if k.endswith('_$$_RESULTS')]
        sizes = [13, 9, 9, 9]
    config = native.machine(target, compiler)
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(config['cpuModel'])
    for base, size in config['regions']:
        cpu.mem_map(base, size)
    for base, size in config['ramRegions']:
        cpu.mem_write(base, b'\xa5'*size)
    data = (out/(NAME+'.bin')).read_bytes()
    cpu.mem_write(config['flashBase'], data)
    sp, reset = struct.unpack_from('<II', data)
    cpu.reg_write(UC_ARM_REG_SP, sp)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    calls, buffers = [], []

    def entry(machine, pc, _width, _user):
        value = machine.reg_read(UC_ARM_REG_R0)
        calls.append(('NextKey' if pc == key else 'RecordCall', value))
        if pc == record:
            addresses = [machine.reg_read(UC_ARM_REG_R0+i) for i in (1, 2, 3)]
            addresses.append(struct.unpack('<I', machine.mem_read(machine.reg_read(UC_ARM_REG_SP), 4))[0])
            spans = sorted((p, p+n) for p, n in zip(addresses, sizes))
            assert all(end <= start for (_, end), (start, _) in zip(spans, spans[1:])), spans
            for address, length in zip(addresses, sizes):
                assert any(base <= address and address+length <= base+size for base, size in config['ramRegions'])
                assert machine.mem_read(address, length) == b'XYZ'+bytes(length-3)
            buffers.append([hex(address) for address in addresses])

    def complete(machine, _access, address, width, value, _user):
        if address == final and width == 4 and value == MARKER:
            machine.emu_stop()

    final = results + 4*len(expected())
    for address in (key, record):
        cpu.hook_add(UC_HOOK_CODE, entry, begin=address, end=address)
    cpu.hook_add(UC_HOOK_MEM_WRITE, complete, begin=final, end=final+3)
    cpu.emu_start(reset, 0, count=2_000_000)
    assert cpu.mem_read(final, 4) == struct.pack('<I', MARKER)
    assert calls == [('NextKey', 0), ('RecordCall', 10), ('NextKey', 1), ('RecordCall', 11)], calls
    return dict(calls=calls, addresses=buffers, bytesPerArgument=sizes)


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--mparm-copy', action='store_true', help='Include a local copy of mPARM')
    group.add_argument('--mparm-only', action='store_true', help='Check only a local copy of mPARM')
    args = parser.parse_args()
    base = ROOT/'build/eval-1531'
    base.mkdir(parents=True, exist_ok=True)
    job = Path(tempfile.mkdtemp(prefix='loop-', dir=base))
    print(job, flush=True)
    target = get_target('STM32H743VI')
    report = dict(target=target.name, hardwareTested=False, oracle=expected(), sources={}, images={})
    for key, text in SOURCES.items():
        path = job/(key+'.mpas')
        data = text.replace('\n','\r\n').encode('ascii')
        path.write_bytes(data)
        report['sources'][path.name] = hashlib.sha256(data).hexdigest()
    source = job/(NAME+'.mpas')
    units = [job/'Recorder.mpas', job/'Caller.mpas']

    def record(label, out, built, values, compiler=None):
        data = (out/(NAME+'.bin')).read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        assert digest == built['sha256']
        print(label, values, flush=True)
        assert values == report['oracle'], (label, values, report['oracle'])
        entries = trace_entries(target, out, built, compiler)
        report['images'][label] = dict(values=values, bytes=len(data), sha256=digest, entries=entries)

    if args.mparm_only or args.mparm_copy:
        import compare_targets as native
        from run_record_strings import native_values
        native.WORK = job/'native'
        compiler = native.prepare_native(target)
        out, image = native.build_native(compiler, target, source, units, options=('-SSA','-O11111114'),
                                         libraries=('__Lib_String.emcl',))
        observed = native_values(out, image, target, compiler, NAME, len(report['oracle']), MARKER)
        record('mPARM', out, image, observed, compiler)
    if not args.mparm_only:
        for mode in ('debug', 'release'):
            out = job/mode
            image = apc.build(source, units, out, mode, target=target.name)
            observed, stats = execute_target(out, NAME, len(report['oracle']), MARKER, target)
            assert not stats['mmio']
            record(mode, out, image, observed)
    (job/'verified.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()

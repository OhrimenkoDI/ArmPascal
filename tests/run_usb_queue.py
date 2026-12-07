"""Byte-exact production RX queue routines; deterministic USB boundary model."""
from collections import deque
import hashlib
import json
from pathlib import Path
import random

import compare_targets as native
from run_record_strings import native_values
from run_record_layout import observe
from emulator_version import engine_info
from compat.targets import TARGETS
from compat.frontend import translate, CompatibilityError
import apc

ROOT = native.ROOT
WORK = ROOT / 'build/usb-queue-tests'
SNAPSHOT = ROOT / 'legacy-snapshots/autonomy-20261206/ServoEEPROM/uUSBOTGCDC401.mpas'
SNAPSHOT_SHA = '40da70676bf0ac983edef12cb17dbd05982a81a6f45e3c401159d6fdcc9f32c5'
MARKER = 0x600D0055


def extract():
    data = SNAPSHOT.read_bytes()
    assert hashlib.sha256(data).hexdigest() == SNAPSHOT_SHA, 'Snapshot changed'
    manifest = json.loads((SNAPSHOT.parent/'corpus-manifest.json').read_text(encoding='utf-8'))
    assert next(f['sha256'] for f in manifest['files'] if f['path'] == SNAPSHOT.name) == SNAPSHOT_SHA
    impl = data.index(b'implementation')
    spans = []
    for label, start, end, offset in [
        ('constants', b'const\n', b'type\n', 0),
        ('variables', b'var\n', b'  USBCDCLineCoding :', impl),
        ('routines', b'procedure USBOTGCDCProcess;', b'function USBOTGCDCConfigured', impl),
    ]:
        a = data.index(start, offset)
        b = data.index(end, a)
        raw = data[a:b]
        spans.append((label, raw, {'byteStart': a, 'byteEndExclusive': b,
                                 'firstLine': data[:a].count(b'\n')+1,
                                 'sha256': hashlib.sha256(raw).hexdigest()}))
    assert spans[2][1].count(b'function ') == 2
    assert spans[2][1].count(b'procedure ') == 1
    return spans


def datasets():
    cases = {
        'EmptyClampFull': [('read', 2, 0), ('feed', 0, 7), ('feed', 1, 0),
            ('read', 2, 0), ('feed', 63, 1), ('feed', 64, 64),
            ('feed', 255, 193), ('read', 1, 0), ('feed', 65, 200),
            ('read', 130, 0), ('feed', 128, 128), ('read', 65, 0)],
        'AllByteValues': [op for seed in range(0, 256, 64)
                          for op in [('feed', 64, seed), ('read', 64, 0)]],
        'RepeatedWrap': [op for i in range(12)
                         for op in [('feed', 64, (i*47)&255), ('read', 63, 0)]]
    }
    rng = random.Random(202612070624)
    for group in range(2):
        cases['Interleave'+str(group)] = [
            ('feed', rng.choice([0, 1, 2, 63, 64, 65, 127, 128, 255]), rng.randrange(256))
            if rng.randrange(2) else ('read', rng.choice([0, 1, 2, 31, 64, 129]), 0)
            for _ in range(24)]
    return cases


def reference(ops):
    queue = deque()
    memory = bytearray([0xA5]*128)
    head = tail = polls = 0
    expected = []
    labels = []

    def emit(value, label):
        expected.append(value)
        labels.append(label)

    def state(label):
        for field, value in [('head', head), ('tail', tail), ('available', bool(queue)),
                             ('polls', polls), ('boundaryErrors', 0)]:
            emit(int(value), label+'/'+field)

    state('initial')
    for step, (action, count, seed) in enumerate(ops):
        label = f'{step}:{action}({count},{seed})'
        if action == 'feed':
            polls += 1
            accepted = min(min(count, 64), 127-len(queue))
            for i in range(accepted):
                value = (seed+i)&255
                queue.append(value)
                memory[head] = value
                head = (head+1)%128
        else:
            for i in range(count):
                value = queue.popleft() if queue else 0
                # Empty reads must not move the cursor, including after a NUL byte.
                if head != tail:
                    tail = (tail+1)%128
                emit(value, label+f'/byte{i}')
        state(label)
    for i, value in enumerate(memory):
        emit(value, f'finalRing[{i}]')
    return expected, labels


def generate(name, ops, spans):
    expected, labels = reference(ops)
    count = len(expected)
    constants, variables, routines = [raw for label, raw, info in spans]
    declaration = f'''  Results : array[0..{count}] of dword;
  ResultIndex, TestIndex : word;
  MockCount, MockSeed : byte;
  MockPolls, MockErrors : dword;

procedure USB_Polling_Proc;
begin inc(MockPolls); end;

function Gen_Read(p : ^byte; n : byte; ep : byte) : byte;
var k : word;
begin
  if n <> 64 then inc(MockErrors);
  if ep <> 1 then inc(MockErrors);
  if dword(p) <> dword(@USBCDCReadBuf[0]) then inc(MockErrors);
  for k := 0 to 63 do begin
    p^ := byte(word(MockSeed)+k);
    inc(p);
  end;
  result := MockCount;
end;

'''
    harness = '''procedure Emit(value : dword);
begin Results[ResultIndex] := value; inc(ResultIndex); end;

procedure CaptureState;
begin
  Emit(USBCDCRxHead); Emit(USBCDCRxTail);
  if USBOTGCDCAvailable() then Emit(1) else Emit(0);
  Emit(MockPolls); Emit(MockErrors);
end;

procedure FeedPacket(n, seed : byte);
begin MockCount := n; MockSeed := seed; USBOTGCDCProcess(); CaptureState(); end;

procedure ReadBytes(n : word);
var i : word; ch : char;
begin
  if n > 0 then
    for i := 1 to n do begin ch := USBOTGCDCReadByte(); Emit(byte(ch)); end;
  CaptureState();
end;

begin
  ResultIndex := 0; MockPolls := 0; MockErrors := 0;
  USBCDCRxHead := 0; USBCDCRxTail := 0;
  for TestIndex := 0 to 127 do USBCDCRxBuf[TestIndex] := char(165);
  CaptureState();
'''
    for action, n, seed in ops:
        harness += f'  FeedPacket({n}, {seed});\n' if action == 'feed' else f'  ReadBytes({n});\n'
    harness += f'''  for TestIndex := 0 to 127 do Emit(byte(USBCDCRxBuf[TestIndex]));
  if ResultIndex = {count} then Results[{count}] := 0x{MARKER:X};
  while true do;
end.
'''
    def encode(s): return s.replace('\n', '\r\n').encode('ascii')
    source = WORK/'inputs'/('USBQueue'+name+'.mpas')
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(encode('program '+source.stem+';\n')+constants+variables+
                       encode(declaration)+routines+encode(harness))
    assert routines in source.read_bytes(), 'Production bytes must remain intact'
    return source, expected, labels


def compare(actual, expected, labels, context):
    assert len(actual) == len(expected), context
    differences = [(labels[i], a, e) for i, (a, e) in enumerate(zip(actual, expected)) if a != e]
    assert not differences, (context, differences[:20])


def main():
    spans = extract()
    # Keep the full driver rejected: extraction does not implement callbacks/MMIO.
    try:
        from compat.callback_project import CallbackProject
        source_text = SNAPSHOT.read_text(encoding='ascii')
        callbacks = CallbackProject([source_text], [SNAPSHOT])
        translate(source_text, str(SNAPSHOT), project_callbacks=callbacks)
    except CompatibilityError as exc:
        assert exc.code == 'MP018' and exc.line == 37 and 'external ABI' in str(exc), str(exc)
        blocked = {'code': exc.code, 'line': exc.line, 'message': str(exc)}
    else:
        raise AssertionError('Full USB module unexpectedly accepted; revisit scope')
    inputs = {name: generate(name, ops, spans) for name, ops in datasets().items()}
    measured = [Path(__file__), ROOT/'tests/run_record_strings.py',
                ROOT/'tests/run_record_layout.py', ROOT/'tests/compare_targets.py',
                ROOT/'compat/strings.py', ROOT/'compat/frontend.py',
                ROOT/'compat/records.py', ROOT/'compat/callbacks.py', ROOT/'compat/callback_project.py']
    report = {'status': 'running', 'hardwareTested': False, 'emulator': engine_info(),
        'scope': 'Three byte-identical RX queue routines and original constants/variables extracted into a program. Gen_Read and USB_Polling_Proc are deterministic in-memory test models. Not a complete driver, project or hardware test; no interrupt/concurrency claim.',
        'snapshot': str(SNAPSHOT.relative_to(ROOT)), 'snapshotSha256': SNAPSHOT_SHA,
        'copiedSpans': {label: info for label, raw, info in spans},
        'sourceHashes': {str(p.relative_to(ROOT)): native.sizes.sha(p) for p in measured},
        'fpcSha256': native.sizes.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
        'fullModuleRejection': blocked,
        'datasets': {name: {'operations': datasets()[name], 'expected': expected,
                           'labels': labels, 'probeSha256': native.sizes.sha(source)}
                     for name, (source, expected, labels) in inputs.items()}, 'targets': {}}
    try:
        native.WORK = WORK/'native'
        for target in TARGETS.values():
            compiler = native.prepare_native(target)
            rows = report['targets'][target.name] = {}
            for name, (source, expected, labels) in inputs.items():
                out, built = native.build_native(compiler, target, source, [])
                values, stats = native_values(out, built, target, compiler, source.stem,
                                             len(expected), MARKER, include_stats=True)
                compare(values, expected, labels, (target.name, name, 'native'))
                row = rows[name] = {'nativeValues': values, 'nativeExecution': stats,
                    'nativeInputs': built['inputHashes'], 'nativeBinSha256': built['sha256'],
                    'nativeFlashBytes': built['flashBinBytes'],
                    'nativeStaticRamBytes': built['staticRamBytes'], 'profiles': {}}
                for profile in ['debug', 'release']:
                    out = WORK/target.name/name/profile
                    built = apc.build(source, [], out, profile, target=target.name)
                    actual, stats = observe(out, source.stem, len(expected), MARKER, target)
                    compare(actual, expected, labels, (target.name, name, profile))
                    assert not stats['unalignedRamAccesses']
                    spare = target.ram_bytes-built['staticRamBytes']-stats['observedStackBytes']
                    assert spare >= 1024, (target.name, name, profile, spare)
                    row['profiles'][profile] = {'values': actual, 'execution': stats,
                        'binSha256': built['sha256'], 'flashBytes': built['flashBytes'],
                        'staticRamBytes': built['staticRamBytes'], 'remainingRamBytes': spare}
                print(target.name, name, len(expected), 'byte/state observations passed', flush=True)
        report['status'] = 'passed'
    except Exception as exc:
        report['status'] = 'failed'; report['error'] = str(exc)
        raise
    finally:
        (ROOT/'reports/usb-queue-tests.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()

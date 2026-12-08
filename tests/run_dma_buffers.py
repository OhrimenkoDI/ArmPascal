"""Exercise guarded F401 DMA buffers and the GozStend build entry point."""
from datetime import datetime, timezone
import json
from pathlib import Path
import struct
from unittest.mock import patch

import apc
from compat.frontend import CompatibilityError
from compat.targets import TARGETS
from emulator_version import engine_info
import run_dma_config as config
import run_record_layout as layout
import run_serial_reads as serial
from run_systick_legacy import sha
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ


ROOT = apc.ROOT
WORK = ROOT/'build/dma-buffers'
LIBRARY = 'dma-buffers-f401'
LIBRARIES = [config.LIBRARY, LIBRARY, serial.LIBRARY]
NAME = 'DMABuffersProbe'
RCC = config.alias(config.RCC, 22)
CR5, CR7 = config.CR5, config.CR7
MARKER = 0x600D0071

SOURCE = '''program DMABuffersProbe;
const Capacity=128;
var InBuffer, OutBuffer:array[Capacity+1] of Char;
    RawSource:array[0..130] of Byte;
    ReadyCount, RxCount, Mode:DWord;
    Results:array[0..2] of DWord;
procedure LoadSeed(var Value:DWord);
begin Inc(Value); end;
procedure Send(Source:^Byte; Count:DWord);
begin
  memcpy(@OutBuffer,Source,Count);
  DMA2_S7M0AR:=@OutBuffer;
  DMA2_S7NDTR:=Count;
end;
begin
  LoadSeed(ReadyCount); LoadSeed(RxCount); LoadSeed(Mode);
  RCC_AHB1ENR.DMA2EN:=1;
  DMA2_S5M0AR:=@InBuffer;
  DMA2_S5NDTR:=RxCount;
  if Mode=1 then Send(nil,ReadyCount)
  else if Mode=2 then Send(@OutBuffer,ReadyCount)
  else Send(@RawSource,ReadyCount);
  Results[0]:=SizeOf(InBuffer); Results[1]:=SizeOf(OutBuffer);
  Results[2]:=$600D0071; while true do;
end.
'''
DATA = bytes((i+17) % 256 for i in range(131))


def observe(out, target, rx_count, tx_count, mode, *, active=0, stop_at=None):
    symbols = {p[2]: int(p[0], 16) for line in (out/(NAME+'.symbols.txt')).read_text().splitlines() if len(p:=line.split()) == 3}

    def address(name):
        return next(v for k, v in symbols.items() if k.endswith('_$$_'+name.upper()))

    buffers = [address(name) for name in ('InBuffer', 'OutBuffer')]
    assert all(target.ram_base <= p and p+130 <= target.ram_base+target.ram_bytes for p in buffers)
    expected = [('write', RCC, 4, 1)]
    if stop_at != 'rx-range':
        expected.append(('read', CR5, 4, int(active == 5)))
        if active != 5:
            expected += [('write', CR5+12, 4, buffers[0]), ('write', CR5+4, 4, rx_count)]
    if stop_at in ('tx-active', None):
        expected.append(('read', CR7, 4, int(active == 7)))
    if stop_at is None:
        expected += [('read', CR7, 4, 0), ('write', CR7+12, 4, buffers[1]), ('write', CR7+4, 4, tx_count)]

    trace, halted, used = [], [], []
    original = layout.Uc

    def factory(*args):
        cpu = original(*args)

        def peripheral(uc, access, addr, width, value, user):
            event = ('read' if access == UC_MEM_READ else 'write', addr, width, value)
            index = len(trace)
            assert index < len(expected), (event, expected)
            if access == UC_MEM_READ:
                value = expected[index][3]
                uc.mem_write(addr, struct.pack('<I', value))
                event = (*event[:3], value)
            assert event == expected[index], (event, expected[index])
            trace.append(event)

        def executed(uc, pc, width, user):
            if pc == symbols['PASCALMAIN']:
                for name, value in [('RxCount', rx_count), ('ReadyCount', tx_count), ('Mode', mode)]:
                    uc.mem_write(address(name), struct.pack('<I', (value-1) & 0xFFFFFFFF))
                uc.mem_write(address('RawSource'), DATA)
                uc.mem_write(buffers[1], bytes([0xA5])*130)
            if pc == symbols['_haltproc']:
                assert stop_at is not None, trace
                halted.append(True)
                uc.emu_stop()

        def copy_write(uc, access, addr, width, value, user):
            if not (buffers[1] <= addr < buffers[1]+130) or not trace:
                return  # Ignore runtime initialization before the probe.
            used.append((addr-buffers[1], width, value))

        run = cpu.emu_start

        def start(*args, **kwargs):
            cpu.mem_map(0x42000000, 0x1000000)
            cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, peripheral, begin=0x40000000, end=0x5FFFFFFF)
            cpu.hook_add(UC_HOOK_MEM_WRITE, copy_write)
            cpu.hook_add(UC_HOOK_CODE, executed)
            return run(*args, **kwargs)

        cpu.emu_start = start
        return cpu

    with patch.object(layout, 'Uc', factory):
        try:
            values, stats = layout.observe(out, NAME, 2, MARKER, target)
        except AssertionError as exc:
            if not halted or not exc.args or exc.args[0][-1] != 'did not finish':
                raise
            values, stats = None, None
    assert trace == expected and bool(halted) == (stop_at is not None)
    if stop_at is None:
        assert values == [130, 130], values
        copied = bytearray()
        for offset, width, value in used:
            assert offset == len(copied) and width in (1, 4), (offset, width)
            copied.extend(value.to_bytes(width, 'little'))
        assert copied == DATA[:tx_count], used
    else:
        assert not used, used
    return {'trace': trace, 'copiedBytes': sum(width for _, width, _ in used), 'values': values, 'execution': stats}


def positive(report):
    path = config.write(WORK/'inputs'/(NAME+'.mpas'), SOURCE)
    report['inputHashes'][path.relative_to(ROOT).as_posix()] = sha(path)
    scenarios = [
        ('normal', 128, 2, 0, 0, None), ('at-capacity', 130, 130, 0, 0, None),
        ('rx-too-large', 131, 2, 0, 0, 'rx-range'), ('rx-active', 128, 2, 0, 5, 'rx-active'),
        ('tx-too-large', 128, 131, 0, 0, 'tx-range'), ('tx-word-wrap', 128, 0x10001, 0, 0, 'tx-range'),
        ('tx-zero', 128, 0, 0, 0, 'tx-range'), ('tx-nil', 128, 2, 1, 0, 'tx-range'),
        ('tx-overlap', 128, 2, 2, 0, 'tx-range'), ('tx-active', 128, 2, 0, 7, 'tx-active'),
    ]
    for name in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
        for profile in ('debug', 'release'):
            out = WORK/name/profile
            built = apc.build(path, [], out, profile, target=name, libraries=LIBRARIES)
            assert sha(out/(NAME+'.bin')) == built['sha256']
            results = [{'case': case, **observe(out, TARGETS[name], rx, tx, mode, active=active, stop_at=failure)}
                       for case, rx, tx, mode, active, failure in scenarios]
            report['images'].append({'target': name, 'profile': profile, 'imageSha256': built['sha256'],
                                     'flashBytes': built['flashBytes'], 'staticRamBytes': built['staticRamBytes'],
                                     'scenarios': results})


def negative(report):
    variants = [
        ('missing-address', '', 'DMA2_S5NDTR:=1;', 'adjacent M0AR'),
        ('wrong-stream', 'var B:array[16] of Char;', 'DMA2_S5M0AR:=@B;DMA2_S7NDTR:=1;', 'consecutive whole-buffer'),
        ('scalar-buffer', 'var B:DWord;', 'DMA2_S5M0AR:=@B;DMA2_S5NDTR:=1;', 'module-level Char buffer'),
        ('local-buffer', 'procedure BadLocal;var B:array[16] of Char;begin DMA2_S5M0AR:=@B;DMA2_S5NDTR:=1;end;',
         'BadLocal();', 'module-level Char buffer'),
        ('oversize-constant', 'var B:array[16] of Char;', 'DMA2_S5M0AR:=@B;DMA2_S5NDTR:=18;', 'outside the static buffer capacity'),
        ('unstable-tx-count', 'var B:array[16] of Char; N:DWord;', 'DMA2_S7M0AR:=@B;DMA2_S7NDTR:=N;', 'by-value DWord'),
        ('no-copy', 'var B:array[16] of Char;', 'DMA2_S7M0AR:=@B;DMA2_S7NDTR:=1;', 'adjacent memcpy'),
        ('direct-helper', '', 'APCProgramDMA2Buffer(5,nil,4,1);', 'reserved'),
        ('direct-copy-helper', '', 'APCCopyDMA2Buffer(nil,nil,4,1);', 'reserved'),
    ]
    for case, decls, body, diagnostic in variants:
        source = config.write(WORK/'negatives'/f'{case}.mpas', f'program Negative; {decls}\nbegin {body} end.\n')
        out = WORK/'negative-output'/case
        try:
            apc.build(source, [], out, 'debug', target='STM32F401CC', libraries=LIBRARIES)
        except CompatibilityError as exc:
            assert exc.code == 'MP031' and diagnostic in exc.message, str(exc)
            assert not (out/'build-result.json').exists()
            report['negative'].append({'case': case, 'diagnostic': str(exc)})
        else:
            raise AssertionError(case)


def regressions(report):
    baseline = ROOT/'reports/dma-config-validation.json'
    old = json.loads(baseline.read_bytes())
    current = {'images': [], 'inputHashes': {}}
    with patch.object(config, 'WORK', WORK/'config-regressions'):
        config.positive(current)
    assert old['images'] == json.loads(json.dumps(current['images']))
    report['configRegression'] = {'baselineSha256': sha(baseline), 'unchangedImages': len(current['images'])}
    with patch.object(serial, 'WORK', WORK/'project-attempt'):
        serial.project_attempt(report, extra_libraries=[config.LIBRARY, LIBRARY],
                               expected=(None, 108, 'Identifier not found "UART1_Init_Advanced"'))


def main():
    tracked = [Path(__file__), ROOT/'tests/run_record_layout.py', ROOT/'tests/run_dma_config.py',
               ROOT/'tests/run_serial_reads.py', ROOT/'apc.py', ROOT/'libraries/stm32/MikroDMABuffersF401.pas',
               ROOT/'libraries/stm32/MikroDMAConfigF401.pas', *(ROOT/'compat').glob('*.py')]
    report = {'status': 'running', 'createdUtc': datetime.now(timezone.utc).isoformat(), 'hardwareAccessed': False,
              'compilerSha256': sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'), 'emulator': engine_info(), 'inputHashes': {},
              'sourceHashes': {p.relative_to(ROOT).as_posix(): sha(p) for p in tracked}, 'images': [], 'negative': []}
    try:
        positive(report)
        negative(report)
        regressions(report)
        assert all(sha(ROOT/p) == h for p, h in report['inputHashes'].items())
        report['status'] = 'passed'
    except Exception as exc:
        report.update(status='failed', failure=str(exc))
        raise
    finally:
        (ROOT/'reports/dma-buffers-validation.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print(len(report['images']), 'images passed', len(report['negative']), 'frontend rejections')


if __name__ == '__main__':
    main()

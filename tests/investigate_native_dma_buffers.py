"""Compile an isolated mPARM probe and compare its ARM stores with the saved F401 listing."""
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
from unittest.mock import patch

import apc
import compare_targets as native
from compat.targets import TARGETS
from emulator_version import engine_info
import run_record_strings as execution
from unicorn import UC_HOOK_MEM_WRITE


ROOT = apc.ROOT
WORK = ROOT/'build/native-dma-buffers'
SNAPSHOTS = ROOT/'legacy-snapshots/listings-20261207'
LISTING = SNAPSHOTS/'GozStend/F401.lst'
ORACLE = ROOT/'reports/f401-serial-requirements.json'
TARGET = TARGETS['STM32F401RC']
MARKER = 0x600D0071
sha = native.sizes.sha

SOURCE = '''program NativeDmaBufferProbe;
const Capacity=128;
var RxFixture,TxFixture:array[Capacity+1] of Char;
    InputBytes:array[0..3] of Byte;
    Results:array[0..9] of DWord;
procedure RecordTx(Source:^Byte; Count:DWord);
begin
  memcpy(@TxFixture,Source,Count);
  DMA2_S7M0AR:=@TxFixture;
  DMA2_S7NDTR:=Count;
end;
begin
  Results[0]:=SizeOf(RxFixture);
  Results[1]:=SizeOf(TxFixture);
  Results[2]:=DWord(@RxFixture);
  Results[3]:=DWord(@TxFixture);
  RxFixture[129]:=90;
  Results[4]:=Byte(RxFixture[129]);
  DMA2_S5M0AR:=@RxFixture;
  DMA2_S5NDTR:=128;
  InputBytes[0]:=17;InputBytes[1]:=29;
  TxFixture[0]:=0;TxFixture[1]:=0;
  RecordTx(@InputBytes,0);
  Results[5]:=Byte(TxFixture[0]);
  RecordTx(@InputBytes,$10001);
  Results[6]:=Byte(TxFixture[0]);
  Results[7]:=Byte(TxFixture[1]);
  RecordTx(@InputBytes,2);
  Results[8]:=Byte(TxFixture[1]);
  Results[9]:=$600D0071;while true do;
end.
'''


def listing_evidence():
    inventory = json.loads((SNAPSHOTS/'manifest.json').read_bytes())
    row = next(item for item in inventory['files'] if ROOT/item['snapshot'].replace('\\', '/') == LISTING)
    assert sha(LISTING) == row['sha256']
    text = LISTING.read_text(encoding='cp1251')
    findings = {}
    for symbol in ('UART1ResiveBuf', 'UART1SendBufSend'):
        match = re.search(rf'^0x([0-9A-Fa-f]+)\s+\[(\d+)\]\s+_{symbol}\s*$', text, re.M)
        assert match and int(match[2]) == 130
        findings[symbol] = {'line': text.count('\n', 0, match.start())+1, 'bytes': int(match[2])}
    for key, pattern in {
        'txMemcpyNarrowing': r'^0x[0-9A-Fa-f]+\s+0xB2A2\s+UXTH\s+R2, R4',
        'txWordCountStore': r'^0x1F8C\s+0x6014\s+STR\s+R4, \[R2, #0\]',
        'rxFixedCountStore': r'^0x2CD4\s+0x6001\s+STR\s+R1, \[R0, #0\]',
        'uartWrapper': r'^_UART1_Init_Advanced:',
        'uartClockQuery': r'^0x05C0\s+0x[0-9A-Fa-f]+\s+BL\s+_RCC_GetClocksFrequency\+0'
    }.items():
        match = re.search(pattern, text, re.M)
        assert match, key
        findings[key] = {'line': text.count('\n', 0, match.start())+1}
    return {'sha256': sha(LISTING), 'findings': findings}


def run_native(source, report):
    config = json.loads(ORACLE.read_bytes())['targets'][TARGET.name]
    addresses = {row['name']: row['address'] for row in config['registers']}
    backend = apc.backend()
    gnu = Path(backend.tools({'root': ROOT})['armGnuBin'])
    for name, options in [('default', []), ('o5-ssa', ['-O11111115', '-SSA'])]:
        native.WORK = WORK/name
        compiler = native.prepare_native(TARGET)
        out, built = native.build_native(compiler, TARGET, source, [], options=options, libraries=['__Lib_String.emcl'])
        trace = []
        original = execution.Uc

        def factory(*args):
            cpu = original(*args)
            run = cpu.emu_start

            def mmio(uc, access, addr, width, value, user):
                trace.append((addr, width, value))

            def start(*args, **kwargs):
                cpu.hook_add(UC_HOOK_MEM_WRITE, mmio, begin=0x40000000, end=0x5FFFFFFF)
                return run(*args, **kwargs)

            cpu.emu_start = start
            return cpu

        with patch.object(execution, 'Uc', factory):
            values, stats = execution.native_values(out, built, TARGET, compiler, source.stem, 9, MARKER, include_stats=True)
        assert values[:2] == [130, 130] and values[4:] == [90, 0, 17, 0, 29], values
        rx, tx = values[2:4]
        symbols = {row['name']: (row['address'], row['bytes']) for row in built['symbols']}
        assert symbols['_RxFixture'] == (rx, 130) and symbols['_TxFixture'] == (tx, 130)
        expected = [(addresses['DMA2_S5M0AR'], 4, rx), (addresses['DMA2_S5NDTR'], 4, 128)]
        for count in (0, 0x10001, 2):
            expected += [(addresses['DMA2_S7M0AR'], 4, tx), (addresses['DMA2_S7NDTR'], 4, count)]
        assert trace == expected, (name, trace, expected)
        binary = out/(source.stem+'.bin')
        argv = [str(gnu/'arm-none-eabi-objdump.exe'), '-D', '-b', 'binary', '-marm', '-Mforce-thumb',
                '--adjust-vma=0x08000000', str(binary)]
        disasm = subprocess.check_output(argv, cwd=out)
        assert b'uxth' in disasm
        dump = out/(source.stem+'.disasm.txt')
        dump.write_bytes(disasm)
        report['variants'][name] = {'toolInputHashes': built['inputHashes'], 'command': built['command'], 'disassembler': argv,
                                    'binSha256': sha(binary), 'disasmSha256': sha(dump),
                                    'listingSha256': sha(out/(source.stem+'.lst')), 'logSha256': sha(out/'compiler.log'),
                                    'values': values, 'mmioWrites': trace, 'execution': stats}
        print(name, values, trace, flush=True)


def main():
    source = WORK/'inputs/NativeDmaBufferProbe.mpas'
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(SOURCE.replace('\n', '\r\n').encode('ascii'))
    report = {'status': 'running', 'createdUtc': datetime.now(timezone.utc).isoformat(), 'hardwareAccessed': False,
              'target': TARGET.name, 'emulator': engine_info(), 'inputSha256': sha(source), 'addressAuditSha256': sha(ORACLE),
              'sourceHashes': {str(p.relative_to(ROOT)): sha(p) for p in (Path(__file__), ROOT/'tests/compare_targets.py',
                                                                       ROOT/'tests/run_record_strings.py')}, 'variants': {}}
    try:
        report['savedListing'] = listing_evidence()
        run_native(source, report)
        report['status'] = 'observed native behavior in a synthetic ARM probe'
    except Exception as exc:
        report.update(status='failed', failure=str(exc))
        raise
    finally:
        (ROOT/'reports/native-dma-buffers.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())


if __name__ == '__main__':
    main()

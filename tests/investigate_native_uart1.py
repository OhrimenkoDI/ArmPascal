"""Measure copied native UART1 initialization against seeded F401 registers."""
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
from unittest.mock import patch

import apc
import compare_targets as native
from compat.targets import TARGETS
from emulator_version import engine_info
import run_record_strings as execution
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ


ROOT = apc.ROOT
WORK = ROOT/'build/native-uart1'
TARGET = TARGETS['STM32F401RC']
RCC_CFGR, RCC_AHB1ENR, RCC_APB2ENR = 0x40023808, 0x40023830, 0x40023844
GPIOB, UART = 0x40020400, 0x40011000
OBSERVED = (RCC_AHB1ENR, RCC_APB2ENR, GPIOB, GPIOB+4, GPIOB+8, GPIOB+12, GPIOB+0x20,
            UART+8, UART+12, UART+16, UART+20)
MARKER = 0x600D0071
sha = native.sizes.sha

SOURCE = '''program NativeUartProbe;
var Results:array[0..3] of DWord;
begin
  UART1_Init_Advanced(250000,_UART_8_BIT_DATA,_UART_NOPARITY,_UART_ONE_STOPBIT,@_GPIO_MODULE_UART1_PB67);
  Results[0]:=_UART_8_BIT_DATA;
  Results[1]:=_UART_NOPARITY;
  Results[2]:=_UART_ONE_STOPBIT;
  Results[3]:=$600D0071;while true do;
end.
'''


def trace_uart(run, runner, registers, clock_seed=None, *, barrier=None):
    trace, state, clock_values = [], {}, []
    original = runner.Uc

    def factory(*args):
        cpu = original(*args)

        def peripheral(uc, access, addr, width, value, user):
            is_read = access == UC_MEM_READ
            if 0x42000000 <= addr < 0x43000000:
                assert width == 4 and addr % 4 == 0
                offset, bit = divmod((addr-0x42000000)//4, 8)
                byte_address = 0x40000000+offset
                previous = uc.mem_read(byte_address, 1)[0]
                if is_read:
                    value = (previous >> bit) & 1
                    uc.mem_write(addr, value.to_bytes(4, 'little'))
                else:
                    assert value in (0, 1)
                    uc.mem_write(byte_address, bytes([(previous & ~(1 << bit)) | (value << bit)]))
            elif is_read:
                value = int.from_bytes(uc.mem_read(addr, width), 'little')
            trace.append(['read' if is_read else 'write', addr, width, value])

        emu_start = cpu.emu_start

        def start(*args, **kwargs):
            cpu.mem_map(0x42000000, 0x1000000)
            for address, val in registers.items():
                cpu.mem_write(address, val.to_bytes(4, 'little'))
            cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, peripheral, begin=0x40000000, end=0x42FFFFFF)
            if barrier is not None:
                def verify_barrier(uc, pc, width, user):
                    assert width == 4 and bytes(uc.mem_read(pc, width)) == b'\xbf\xf3\x4f\x8f'
                    trace.append(['dsb'])

                cpu.hook_add(UC_HOOK_CODE, verify_barrier, begin=barrier, end=barrier)
            if clock_seed is not None:
                pc, address, new_value = clock_seed

                def clock(uc, pc, width, user):
                    clock_values.append(int.from_bytes(uc.mem_read(address, 4), 'little'))
                    if new_value is not None:
                        uc.mem_write(address, new_value.to_bytes(4, 'little'))

                cpu.hook_add(UC_HOOK_CODE, clock, begin=pc, end=pc)
            result = emu_start(*args, **kwargs)
            for address in OBSERVED:
                state[f'{address:08X}'] = int.from_bytes(cpu.mem_read(address, 4), 'little')
            return result

        cpu.emu_start = start
        return cpu

    with patch.object(runner, 'Uc', factory):
        result = run()
    return result, trace, state, clock_values


def rounding_probe(compiler, report):
    source = WORK/'inputs/NativeUartRound.mpas'
    source.write_bytes(SOURCE.replace('NativeUartProbe', source.stem).replace('250000', '251000').replace('\n', '\r\n').encode('ascii'))
    out, firmware = native.build_native(compiler, TARGET, source, [], libraries=['__Lib_UART_126.emcl'])
    symbols = {row['name']: row['address'] for row in firmware['symbols']}

    def run():
        return execution.native_values(out, firmware, TARGET, compiler, source.stem, 3, MARKER)

    _, trace, state, before = trace_uart(run, execution, {RCC_CFGR: 0, GPIOB: 0x280},
                                        (symbols['_Get_Fosc_kHz'], symbols['___System_CLOCK_IN_KHZ'], 16000))
    actual = state[f'{UART+8:08X}']
    correct = (16000000+251000//2)//251000
    assert before == [0] and actual == 48 and correct == 64, (before, actual, correct)
    report['roundingCarry'] = {'baud': 251000, 'pclk2Hz': 16000000, 'nativeBrr': actual, 'modelBrr': correct,
                               'sourceSha256': sha(source), 'binSha256': firmware['sha256'],
                               'listingSha256': sha(out/(source.stem+'.lst')), 'trace': trace, 'command': firmware['command']}
    print('rounding carry', actual, 'model', correct, flush=True)


def main():
    source = WORK/'inputs/NativeUartProbe.mpas'
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(SOURCE.replace('\n', '\r\n').encode('ascii'))
    native.WORK = WORK
    compiler = native.prepare_native(TARGET)
    report = {'status': 'running', 'createdUtc': datetime.now(timezone.utc).isoformat(), 'hardwareAccessed': False,
              'compilerSha256': sha(compiler/'mPARM.exe'), 'inputSha256': sha(source), 'emulator': engine_info(),
              'sourceHashes': {p.relative_to(ROOT).as_posix(): sha(p) for p in
                               (Path(__file__), ROOT/'tests/compare_targets.py', ROOT/'tests/run_record_strings.py')},
              'scenarios': []}
    try:
        out, firmware = native.build_native(compiler, TARGET, source, [], libraries=['__Lib_UART_126.emcl'])
        binary = out/(source.stem+'.bin')
        gnu = Path(apc.backend().tools({'root': ROOT})['armGnuBin'])
        flash_base = native.machine(TARGET, compiler)['flashBase']
        argv = [str(gnu/'arm-none-eabi-objdump.exe'), '-D', '-b', 'binary', '-marm', '-Mforce-thumb',
                f'--adjust-vma={flash_base:#x}', str(binary)]
        disasm = out/(source.stem+'.disasm.txt')
        disasm.write_bytes(subprocess.check_output(argv, cwd=out))
        report['firmware'] = {'command': firmware['command'], 'toolInputHashes': firmware['inputHashes'],
                              'disassembler': argv, 'binSha256': sha(binary), 'disasmSha256': sha(disasm),
                              'listingSha256': sha(out/(source.stem+'.lst')), 'logSha256': sha(out/'compiler.log')}
        symbols = {row['name']: row['address'] for row in firmware['symbols']}
        clock_entry = symbols['_Get_Fosc_kHz']
        clock_address = symbols['___System_CLOCK_IN_KHZ']
        for case, cfgr, bus_hz, seed_khz, observed_brr in (
                ('no-clock-cfg', 0x0, 16000000, None, 0), ('hsi', 0x0, 16000000, 16000, 64),
                ('apb2-div2', 0x8000, 8000000, 16000, 32), ('ahb-div2', 0x80, 8000000, 16000, 64),
                ('both-div2', 0x8080, 4000000, 16000, 32)):
            def run():
                return execution.native_values(out, firmware, TARGET, compiler, source.stem, 3, MARKER, include_stats=True)

            (values, stats), trace, state, clock_values = trace_uart(run, execution, {RCC_CFGR: cfgr, GPIOB: 0x280},
                                                                   (clock_entry, clock_address, seed_khz))
            assert values == [0, 0, 0], values
            assert clock_values == [0], clock_values
            assert state[f'{UART+8:08X}'] == observed_brr, (case, state, trace)
            assert state[f'{GPIOB+0x20:08X}'] & 0xFF000000 == 0x77000000, state
            assert state[f'{GPIOB:08X}'] & 0xF000 == 0xA000 and state[f'{UART+12:08X}'] & 0x340C == 0x200C, state
            report['scenarios'].append({'case': case, 'seedCfgr': cfgr, 'physicalClockModelHz': bus_hz,
                                        'legacyClockKHzBeforeSeed': clock_values[0], 'seededLegacyClockKHz': seed_khz,
                                        'modelBrr': bus_hz//250000, 'registers': state, 'trace': trace,
                                        'nativeConstants': values, 'execution': stats})
            print(case, 'BRR', state[f'{UART+8:08X}'], 'model', bus_hz//250000, state, flush=True)
        rounding_probe(compiler, report)
        report['status'] = 'observed native behavior; AHB prescaler and BRR rounding discrepancies'
    except Exception as exc:
        report.update(status='failed', failure=str(exc))
        raise
    finally:
        (ROOT/'reports/native-uart1.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())


if __name__ == '__main__':
    main()

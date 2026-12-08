"""Check hardware integer conversions and preserved soft/64-bit fallbacks."""

import json
from pathlib import Path
import re
import struct
from unittest.mock import patch

import apc
from compat.targets import TARGETS
import run_dma_config as config
import run_goz_f401_adxl_init as adxl
import run_goz_f401_tim3 as tim3
from run_systick_legacy import sha
from unicorn.arm_const import UC_ARM_REG_FPSCR, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP


ROOT = apc.ROOT
WORK = ROOT/'build/fpu-int-to-real'
MODES = {'nearest': 0, 'up': 0x00400000, 'down': 0x00800000, 'zero': 0x00C00000}
INPUTS = {
    'S8': ('short', 'b', (-128, -1, 0, 1, 127)),
    'U8': ('byte', 'B', (0, 1, 127, 128, 255)),
    'S16': ('integer', 'h', (-32768, -1, 0, 1, 32767)),
    'U16': ('word', 'H', (0, 1, 32767, 32768, 65535)),
    'S32': ('longint', 'i', (0, 1, -1, -2**31, 2**31-1, 2**24+1, 2**24+3, -2**24-1, -2**24-3)),
    'U32': ('dword', 'I', (0, 1, 2**24+1, 2**24+3, 2**31-1, 2**31, 2**31+1, 0xFFFFFF00, 0xFFFFFFFF)),
    'S64': ('int64', 'q', (0, 1, -1, 2**40+3, -2**40-3)),
    'U64': ('uint64', 'Q', (0, 1, 2**32-1, 2**40+3, 2**63+2048)),
}
PROGRAM = 'FpuInteger'


def input_source():
    declarations = '\n'.join(f'  In{name}: {typ};' for name,(typ,_,_) in INPUTS.items())
    outputs = '\n'.join(f'  Out{name}: Real;' for name in INPUTS)
    assignments = '\n'.join(f'  Out{name} := Real(In{name});' for name in INPUTS)
    return config.write(WORK/'inputs'/(PROGRAM+'.mpas'), f'''program {PROGRAM};
var
{declarations}
{outputs}
  Wide: Extended;
procedure ConvertValues;
begin
{assignments}
  Wide := Extended(InU32);
end;
begin
  ConvertValues;
  while true do;
end.
''')


def single_bits(value, mode):
    packed = struct.pack('<f', value)
    bits, = struct.unpack('<I', packed)
    rounded, = struct.unpack('<f', packed)
    if mode == 'up' and rounded < value:
        return bits + (1 if value > 0 else -1)
    if mode == 'down' and rounded > value:
        return bits + (1 if value < 0 else -1)
    if mode == 'zero' and abs(rounded) > abs(value):
        return bits-1
    return bits


def execute(out, target, *, software):
    symbols = tim3.full.symbols_at(out/(PROGRAM+'.symbols.txt'))
    main = symbols['PASCALMAIN']
    convert = symbols['P$'+PROGRAM.upper()+'_$$_CONVERTVALUES']
    data = (out/(PROGRAM+'.bin')).read_bytes()
    cpu,_ = adxl.prepare_image(data, target, flash_base=target.flash_base, stop_before=main)
    expected_sp = cpu.reg_read(UC_ARM_REG_SP)
    stub = 0x30000000
    if not software:
        cpu.mem_map(stub, 0x1000)
        cpu.mem_write(stub, bytes.fromhex('e1ee100a7047'))  # vmsr FPSCR,r0; bx lr

    def invoke(address):
        cpu.reg_write(UC_ARM_REG_LR, main | 1)
        cpu.emu_start(address | 1, 0, count=20000)
        assert cpu.reg_read(UC_ARM_REG_PC) == main and cpu.reg_read(UC_ARM_REG_SP) == expected_sp

    def address(name):
        return symbols['U_$P$'+PROGRAM.upper()+'_$$_'+name]

    checked = 0
    rounding = {'nearest': 0} if software else MODES
    for mode,fpscr in rounding.items():
        if not software:
            cpu.reg_write(UC_ARM_REG_R0, fpscr)
            invoke(stub)
            assert cpu.reg_read(UC_ARM_REG_FPSCR) & 0x00C00000 == fpscr
        for index in range(max(len(values) for _,_,values in INPUTS.values())):
            inputs = {name: values[index%len(values)] for name,(_,_,values) in INPUTS.items()}
            for name,value in inputs.items():
                cpu.mem_write(address('IN'+name), struct.pack('<'+INPUTS[name][1], value))
            invoke(convert)
            for name,value in inputs.items():
                actual, = struct.unpack('<I', cpu.mem_read(address('OUT'+name), 4))
                expected = single_bits(value, 'nearest' if name.endswith('64') else mode)
                assert actual == expected, (mode, name, value, hex(actual), hex(expected))
                checked += 1
            expected_wide = struct.pack('<d', inputs['U32'])
            assert cpu.mem_read(address('WIDE'), 8) == expected_wide
            checked += 1
    return checked


def main():
    source = input_source()
    images = []
    for name in ('STM32F401CC','STM32F401RC','STM32F401RE'):
        for profile in ('release','debug'):
            for fpu in (('auto','soft') if name == 'STM32F401RC' else ('auto',)):
                target = TARGETS[name]
                out = WORK/name/profile/fpu
                build = apc.build(source, [], out, profile, target=name, fpu=fpu)
                asm = (out/(PROGRAM+'.disasm.txt')).read_text(encoding='ascii')
                conversions = re.findall(r'\bvcvt\.f32\.[su]32\b', asm)
                if fpu == 'auto':
                    assert {'vcvt.f32.s32','vcvt.f32.u32'} <= set(conversions)
                else:
                    assert not conversions
                assert all('<'+name+'>:' in asm for name in ('int64_to_float32','qword_to_float32','int64_to_float64'))
                count = execute(out, target, software=fpu=='soft')
                images.append({'target':name, 'profile':profile, 'fpu':build['fpu'], 'valuesChecked':count,
                               'sha256':build['sha256'], 'hardwareConversions':len(conversions)})
    native = json.loads((ROOT/'reports/goz-f401-native-debug.json').read_bytes())
    with patch.object(tim3,'WORK',WORK/'gozstend'):
        project = ROOT/native['runPath']/'inputs/F401.mppar'
        goz = tim3.compare_images(tim3.BASELINE, project)
    for row in goz:
        out = WORK/'gozstend'/row['profile']
        symbols = tim3.full.symbols_at(out/'MyProject.symbols.txt')
        assert {'int32_to_float32','int64_to_float32'}.isdisjoint(symbols)
        asm = (out/'MyProject.disasm.txt').read_text(encoding='ascii')
        assert asm.count('vcvt.f32.u32') >= 2 and 'vcvt.f32.s32' in asm
    report = {'status':'passed', 'hardwareAccessed':False, 'roundingModes':MODES,
              'compilerSha256':sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
              'probeImages':images, 'gozStend':goz}
    (ROOT/'reports/fpu-int-to-real.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())


if __name__ == '__main__':
    main()

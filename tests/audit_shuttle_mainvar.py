"""Verify the complete GOZ-Shuttle MainVar layout and archived startup clear."""

import argparse
import json
from pathlib import Path
import re
from unittest.mock import patch

import apc
from arm_emulator import execute_target
from audit_aero15t_dtcm_startup import machine_bytes
import compare_targets as native
from compat.absolute_ram import bind_absolute_ram
from compat.capacities import CapacityConstants
from compat.corpus import sha, verify_snapshot
from compat.frontend import tokenize
from compat.records import field_spans, record_definitions
from compat.targets import get_target
from run_record_strings import native_values
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7


ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / 'legacy-snapshots/autonomy-20261206/GOZ-Shuttle'
SOURCE = PROJECT / 'VarConst/uMainVar.mpas'
LISTING = ROOT / 'legacy-snapshots/listings-20261207/GOZ-Shuttle/G3D.lst'
LISTING_SHA = 'f348792668873c36c0fb8c563ed520692d968c4fc2a73ec1c070aefb57b811e6'
WORK = ROOT / 'build/f767-goz-shuttle-mainvar'
TARGET = get_target('STM32F767ZI')
MARKER = 0x600D00AC
BASE, END = 0x2000F000, 0x2000F424
WIDTHS = {'byte': 1, 'word': 2, 'integer': 2, 'dword': 4, 'longint': 4, 'real': 4}
BOUNDARY_WRITES = [(BASE - 1, 1, 0x7E), (END, 1, 0xC2),
                   (BASE + 24, 4, 0x11223344), (BASE + 24, 4, 0x55667788),
                   (END - 4, 4, 0x3F800000)]


def align(offset, width):
    return (offset + width - 1) // width * width


def declarations_and_layout():
    raw = SOURCE.read_bytes().decode('cp1251')
    first = raw.index('const\r\n')
    last = raw.index('\r\nvar\r\n', raw.index('  tMainVar = record'))
    declaration = '\n'.join(line.partition('//')[0].rstrip() for line in raw[first:last].splitlines())
    tokens = [t for t in tokenize(declaration) if t.kind not in ('comment', 'space')]
    keys = [t.text.lower() for t in tokens]
    records = {row['name']: row for row in record_definitions(tokens, {})}
    constants = CapacityConstants(tokens)
    types = {name: (width, width, {}) for name, width in WIDTHS.items()}

    def layout(name):
        if name in types:
            return types[name]
        if name in records:
            record = records[name]
            assert not record['packed'], name
            members = {}
            end_offset = 0
            alignment = 1
            for names, start, stop in field_spans(tokens, record['start'], record['end']):
                field_shape = shape(start, stop)
                size, natural, _ = field_shape
                alignment = max(alignment, natural)
                for index in names:
                    field_offset = align(end_offset, natural)
                    members['.' + tokens[index].text] = (field_offset, field_shape)
                    end_offset = field_offset + size
            result = (align(end_offset, alignment), alignment, members)
        else:
            index, = (i for i in range(len(keys) - 5) if keys[i:i+4] == [name, '=', 'array', '['])
            end = keys.index(';', index + 4)
            result = shape(index + 2, end)
        types[name] = result
        return result

    def shape(start, end):
        if end == start + 1:
            return layout(keys[start])
        assert keys[start:start+2] == ['array', '['], keys[start:end]
        separator = keys.index('..', start + 2, end)
        bracket = keys.index(']', separator + 1, end)
        assert keys[bracket + 1] == 'of'
        low = (-constants.expression(start + 3, separator) if keys[start + 2] == '-'
               else constants.expression(start + 2, separator))
        high = constants.expression(separator + 1, bracket)
        element = shape(bracket + 2, end)
        size, width, _ = element
        members = {f'[{index}]': ((index - low) * size, element) for index in range(low, high + 1)}
        return (high - low + 1) * size, width, members

    main_size, main_align, fields = layout('tmainvar')
    assert (main_size, main_align) == (END - BASE, 4), (main_size, main_align)
    assert fields['.OutProg'][0] == 24
    assert fields['.ArStar'][0] + fields['.ArStar'][1][0] == main_size
    return declaration, layout('tmainvar')


def flatten(fields, name='', offset=0):
    for suffix, (relative, (size, _, members)) in fields.items():
        field = name + suffix
        position = offset + relative
        yield field, position, size
        yield from flatten(members, field, position)


def fixture(declaration, main_shape):
    size, _, fields = main_shape
    checks = {'SizeOf(Layout)': size}
    for name, offset, field_size in flatten(fields):
        checks[f'DWord(@Layout{name}) - DWord(@Layout)'] = offset
        checks[f'SizeOf(Layout{name})'] = field_size
    statements = [f'  Results[{index}] := {expression};' for index, expression in enumerate(checks)]
    operations = [
        (f'Raw := PByteValue(${BASE-1:08X}); Raw^ := $7E', None, None),
        (f'Raw := PByteValue(${END:08X}); Raw^ := $C2', None, None),
        (f'Overlay := PMainValue(${BASE:08X}); Words := PDWordValue(${BASE+24:08X})', None, None),
        ('Overlay^.OutProg := $11223344', 'Words^', 0x11223344),
        ('Words^ := $55667788', 'Overlay^.OutProg', 0x55667788),
        ('Overlay^.ArStar[49].Mass := 1.0', None, None),
        (f'Words := PDWordValue(${END-4:08X})', 'Words^', 0x3F800000),
        (f'Raw := PByteValue(${BASE-1:08X})', 'Raw^', 0x7E),
        (f'Raw := PByteValue(${END:08X})', 'Raw^', 0xC2),
    ]
    for statement, expression, expected in operations:
        statements.append(f'  {statement};')
        if expression is not None:
            statements.append(f'  Results[{len(checks)}] := {expression};')
            checks[f'{expression} after {statement}'] = expected
    path = WORK / 'inputs/ShuttleMainVarProbe.mpas'
    text = '\n'.join(['program ShuttleMainVarProbe;', declaration,
                       '  PByteValue = ^Byte;', '  PDWordValue = ^DWord;', '  PMainValue = ^tMainVar;',
                       'var Layout: tMainVar;', '    Overlay: PMainValue;', '    Raw: PByteValue;',
                       '    Words: PDWordValue;', f'    Results: array[0..{len(checks)}] of DWord;', 'begin',
                       *statements, f'  Results[{len(checks)}] := ${MARKER:08X};', '  while true do;', 'end.', ''])
    path.parent.mkdir(parents=True, exist_ok=True)
    data = text.replace('\n', '\r\n').encode('ascii')
    if path.exists():
        assert path.read_bytes() == data
    else:
        path.write_bytes(data)
    return path, checks


def check_overlays(main_shape, listing):
    owner = PROJECT / 'uPerf.mpas'
    tokens = [t for t in tokenize(owner.read_bytes().decode('cp1251')) if t.kind not in ('comment', 'space')]
    actual, _, _, record = bind_absolute_ram(tokens, str(owner), TARGET.name)
    expected = {name[1:].upper(): (BASE + offset, shape[0] * 8)
                for name, (offset, shape) in main_shape[2].items() if offset < 60}
    expected['SSAFETYFAILURE'] = (BASE + 3, 8)
    symbols = {name.upper(): (int(address, 16), int(size) * 8) for address, size, name in
               re.findall(r'^(0x[0-9A-Fa-f]+)\s+\[(\d+)\]\s+_(\w+)$', listing, re.M)}
    assert not record and len(expected) == 18
    assert actual == expected, (actual, expected)
    assert {name: symbols[name] for name in expected} == expected
    assert symbols['MAINVAR'] == (BASE, (END - BASE) * 8)
    return expected


def archived_startup(source):
    parsed = re.findall(r'^0x([0-9A-Fa-f]+)\s+0x([0-9A-Fa-f]+)[ \t]+(\S[^\r\n]*)', source, re.M)
    rows = {int(address, 16): (opcode, operand) for address, opcode, operand in parsed}
    wrapper, clear, resume = 0x0801AF8C, 0x08018414, 0x080197C6
    first, last = 0x20000000, 0x2004461C
    initial_sp = 0x2007FFFC
    assert int(rows[0x08000000][1]) == initial_sp
    assert int(rows[0x08000004][1]) == 0x080197B9
    assert rows[0x080197C2][1].split() == ['BL', str(wrapper)]
    assert rows[0x0801AF96][1].split() == ['BL', str(clear)]
    assert rows[0x0801AFA0][1] == f'#{first}' and rows[0x0801AFA4][1] == f'#{last}'
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(0x08018000, 0x4000)
    cpu.mem_map(first, 0x80000)
    cpu.mem_write(clear, machine_bytes(rows, clear, clear + 58))
    cpu.mem_write(wrapper, machine_bytes(rows, wrapper, 0x0801AFA8))
    cpu.mem_write(first, b'\xA5' * 0x80000)
    cpu.reg_write(UC_ARM_REG_SP, initial_sp)
    cpu.reg_write(UC_ARM_REG_LR, resume | 1)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    next_address = first

    def store(_cpu, _access, address, width, value, _user):
        nonlocal next_address
        if address == initial_sp - 4:  # Wrapper saves the synthetic return address.
            assert (width, value) == (4, resume | 1)
            return
        assert (address, width, value) == (next_address, 4, 0), (address, width, value, next_address)
        next_address += width

    cpu.hook_add(UC_HOOK_MEM_WRITE, store)
    cpu.emu_start(wrapper | 1, resume, count=300_000)
    assert cpu.reg_read(UC_ARM_REG_SP) == initial_sp and next_address == last
    assert cpu.mem_read(first, last - first) == bytes(last - first)
    assert cpu.mem_read(last, 16) == b'\xA5' * 16
    return {'listingSha256': LISTING_SHA, 'wrapper': hex(wrapper), 'routine': hex(clear),
            'firstStore': hex(first), 'firstUntouched': hex(last), 'wordStores': (last - first) // 4,
            'dtcmStores': (TARGET.ram_base - first) // 4, 'sramStores': (last - TARGET.ram_base) // 4,
            'mainVarBytes': END - BASE}


def compare(actual, checks, label):
    errors = [(expr, expected, value) for (expr, expected), value in zip(checks.items(), actual, strict=True)
              if value != expected]
    assert not errors, (label, errors)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native-only', action='store_true')
    args = parser.parse_args()
    snapshot = verify_snapshot(PROJECT)
    declaration, layout = declarations_and_layout()
    source, checks = fixture(declaration, layout)
    source_hash = sha(source)
    assert sha(LISTING) == LISTING_SHA
    listing = LISTING.read_text(encoding='cp1251')
    overlays = check_overlays(layout, listing)
    start = archived_startup(listing)
    with patch.object(native, 'WORK', WORK / 'native'):
        compiler = native.prepare_native(TARGET)
        out, result = native.build_native(compiler, TARGET, source, [])
        values = native_values(out, result, TARGET, compiler, source.stem, len(checks), MARKER)
    compare(values, checks, 'mPARM')
    report = {'sourceSha256': sha(SOURCE), 'probeSha256': source_hash, 'checks': checks,
              'scalarOverlays': overlays, 'hardwareTested': False, 'archivedStartup': start,
              'mPARM': {'binSha256': result['sha256'], 'listingSha256': sha(out / (source.stem + '.lst'))},
              'armPascal': {}}
    if not args.native_only:
        for profile in ('debug', 'release'):
            out = WORK / profile
            result = apc.build(source, [], out, profile, target=TARGET.name)
            with patch('compat.absolute_ram.WINDOW_START', BASE), patch('compat.absolute_ram.WINDOW_END', END):
                values, trace = execute_target(out, source.stem, len(checks), MARKER, TARGET, inspect_dtcm=True)
            compare(values, checks, profile)
            assert trace['dtcmWrites'] == BOUNDARY_WRITES, (profile, trace['dtcmWrites'])
            memory = bytes.fromhex(trace['dtcmWithGuards'])
            expected = bytearray(b'\xA5' * (END - BASE + 8))
            for address, width, value in BOUNDARY_WRITES:
                offset = address - BASE + 4
                expected[offset:offset+width] = value.to_bytes(width, 'little')
            assert memory == expected
            report['armPascal'][profile] = {'binSha256': result['sha256'],
                'disasmSha256': sha(out / (source.stem + '.disasm.txt')), 'dtcmWrites': trace['dtcmWrites']}
    assert verify_snapshot(PROJECT) == snapshot and sha(LISTING) == LISTING_SHA and sha(source) == source_hash
    (WORK / 'results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(len(checks), 'layout and alias checks;', start['wordStores'], 'archived startup word stores')


if __name__ == '__main__':
    main()

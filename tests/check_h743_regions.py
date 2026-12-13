"""Audit linked H743 Flash ELF files without building, executing or consulting sidecars."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import struct
import sys
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from compat.armbuild import validate_image
from compat.ram_sections import placements
from compat.targets import get_target

TARGET = get_target('STM32H743VI')
REGIONS = ('axi', 'd2', 'd3')
# Independent expected banks for this specific board profile.
WINDOWS = {'axi': (0x24000000, 0x24080000), 'd2': (0x30000000, 0x30048000),
           'd3': (0x38000000, 0x38010000)}
HEADER = struct.Struct('<16sHHIIIIIHHHHHH')
SECTION = struct.Struct('<10I')
PROGRAM = struct.Struct('<8I')
SYMBOL = struct.Struct('<IIIBBH')


def require(ok, message):
    if not ok:
        raise ValueError(message)


class Section(NamedTuple):
    name: str
    index: int
    start: int
    size: int
    kind: int
    flags: int
    alignment: int
    offset: int
    payload: int


class Symbol(NamedTuple):
    name: str
    index: int
    start: int
    size: int
    offset: int


def read_elf(data):
    require(len(data) >= HEADER.size, 'Truncated ELF header')
    ident, kind, machine, _, entry, ph, sh, _, _, ps, pc, ss, sc, strings = HEADER.unpack_from(data)
    require(ident[:7] == b'\x7fELF\x01\x01\x01' and (kind, machine) == (2, 40),
            'Expected an ARM ELF32 little-endian executable')
    require(ps == PROGRAM.size and ss == SECTION.size and 0 < strings < sc and
            sh + ss*sc <= len(data) and ph + ps*pc <= len(data), 'Invalid ELF tables')
    headers = [SECTION.unpack_from(data, sh+i*ss) for i in range(sc)]

    def string(index, start):
        require(index < sc and headers[index][1] == 3, 'Invalid string table')
        offset, length = headers[index][4:6]
        end = offset + length
        require(offset+start < end <= len(data), 'Invalid string offset')
        return data[offset+start:data.index(b'\0', offset+start, end)].decode('utf-8')

    sections, symbols = [], []
    for i, (name, kind, flags, base, off, size, link, _, align, stride) in enumerate(headers):
        if flags & 2 and size:  # SHF_ALLOC
            sections.append(Section(string(strings, name), i, base, size, kind, flags, align, sh+i*ss, off))
        if kind == 2:  # SHT_SYMTAB. Large st_size values are binary uint32, never decimal text.
            require(stride == SYMBOL.size and size % stride == 0 and off+size <= len(data),
                    'Invalid symbol table')
            for pos in range(off, off+size, stride):
                key, value, length, _, _, section = SYMBOL.unpack_from(data, pos)
                if key and section:
                    symbols.append(Symbol(string(link, key), section, value, length, pos))
    segments = [PROGRAM.unpack_from(data, ph+i*ps) for i in range(pc)]
    return entry, sections, symbols, [s for s in segments if s[0] == 1 and s[5]]


def disjoint(ranges, description):
    previous = 0
    for start, end in sorted(ranges):
        require(previous <= start < end, f'Overlapping {description} at {start:#x}')
        previous = end


def check(data, expected):
    """Expected maps each required bank to the exact multiset of nonzero object sizes."""
    entry, sections, symbols, loads = read_elf(data)
    index = {s.name: s for s in sections}
    require(len(index) == len(sections), 'Repeated allocated section')
    disjoint(((s.start, s.start+s.size) for s in sections), 'sections')
    disjoint(((v, v+m) for _, _, v, _, _, m, _, _ in loads), 'load segments')
    named = {'.apc.sram_'+key: key for key in expected}
    require({s for s in index if s.startswith('.apc.sram_')} == set(named), 'Unexpected SRAM sections')
    flash = TARGET.flash_base
    image = bytearray()
    occupied = []
    for _, offset, vma, lma, filesz, memsz, _, _ in loads:
        require(filesz <= memsz and offset+filesz <= len(data), 'Invalid load segment')
        if filesz:
            start = lma-flash
            end = start+filesz
            require(0 <= start < end <= TARGET.flash_bytes, 'Invalid Flash load address')
            occupied.append((start, end))
            if len(image) < end:
                image.extend(bytes(end-len(image)))
            image[start:end] = data[offset:offset+filesz]
        require(any(lo <= vma < vma+memsz <= hi for lo, hi in
                    [*WINDOWS.values(), (flash, flash+TARGET.flash_bytes)]), 'Segment outside memory')
    disjoint(occupied, 'Flash payloads')

    boundaries = {'.data': ('_data', '_edata'), '.bss': ('_bss_start', '_bss_end')}
    boundaries.update({name: (f'__apc_{key}_start', f'__apc_{key}_end') for name, key in named.items()})
    required = {'g_vectors', '_START', '_stack_top'} | {k for pair in boundaries.values() for k in pair}
    anchors = {s.name: s for s in symbols if s.name in required}
    require(set(anchors) == required and sum(s.name in required for s in symbols) == len(required),
            'Missing or duplicate linker symbols')
    values = {k: v.start for k, v in anchors.items()}
    require(values['_stack_top'] == WINDOWS['axi'][1] and entry == (values['_START'] | 1),
            'Invalid stack or entry')
    validate_image(TARGET, image, values)
    placements(sorted(expected), values, TARGET.name)
    require(set(boundaries) <= set(index), 'Missing RAM section')
    for _, _, vma, _, _, memsz, _, _ in loads:
        if WINDOWS['axi'][0] <= vma < WINDOWS['axi'][1]:
            require(vma+memsz <= values['_bss_end'], 'Load segment beyond end of static RAM')
        for bank in ('d2', 'd3'):
            if WINDOWS[bank][0] <= vma < WINDOWS[bank][1]:
                require(bank in expected and vma+memsz <= values[f'__apc_{bank}_end'],
                        'Load segment beyond '+bank)
    segment_flags = {}
    for section in sections:
        start, end = section.start, section.start+section.size
        owners = [p for p in loads if p[2] <= start and end <= p[2]+p[5]]
        require(len(owners) == 1, 'No unique segment for '+section.name)
        _, file_offset, vma, lma, filesz, _, flags, _ = owners[0]
        if section.name in boundaries and section.name != '.data':
            require(section.kind == 8 and vma+filesz <= start, 'Expected NOLOAD '+section.name)
        else:
            require(section.kind != 8, 'Missing payload '+section.name)
            require(section.payload == file_offset+start-vma and end <= vma+filesz,
                    'Payload mismatch '+section.name)
        if section.name not in boundaries:
            require(vma == lma, 'Relocated Flash section '+section.name)
            require(flash <= start < end <= flash+TARGET.flash_bytes, 'Unaccounted RAM section')
            continue
        a, b = boundaries[section.name]
        require((values[a], values[b]) == (start, end) and
                anchors[a].index == anchors[b].index == section.index, 'Boundary mismatch '+section.name)
        lo, hi = WINDOWS[named.get(section.name, 'axi')]
        require(lo <= start < end <= hi, 'Wrong memory bank')
        if section.name in ('.data', '.bss'):
            for symbol in symbols:
                if symbol.index == section.index and symbol.size:
                    require(start <= symbol.start < symbol.start+symbol.size <= end,
                            'Ordinary object outside '+section.name)
        segment_flags[section.name] = flags
        if section.name == '.data':
            require(section.kind == 1, 'Missing data payload')

    result = {}
    for name, bank in named.items():
        section = index[name]
        require(not (section.flags & 4 or segment_flags[name] & 1), 'Executable SRAM buffer '+bank)
        require(section.alignment >= 32 and section.start % 32 == section.size % 32 == 0,
                'Invalid section alignment '+bank)
        objects = [s for s in symbols if s.index == section.index and s.size]
        require(Counter(s.size for s in objects) == Counter(expected[bank]), 'Buffer sizes '+bank)
        disjoint(((s.start, s.start+s.size) for s in objects), bank+' buffers')
        cursor = section.start
        for s in sorted(objects, key=lambda x: x.start):
            require(section.start <= s.start < s.start+s.size <= section.start+section.size,
                    'Buffer outside '+bank)
            if bank == 'axi':
                require(s.start % 32 == 0, 'Unaligned AXI object')
                cursor = (cursor+31) & ~31
            require(s.start == cursor, 'Unexpected buffer gap '+bank)
            cursor += s.size
        require(((cursor+31) & ~31) == section.start+section.size, 'Unexpected section tail '+bank)
        result[bank] = dict(start=section.start, bytes=section.size, flags=section.flags,
                            segmentFlags=segment_flags[name],
                            objects=[dict(name=s.name, address=s.start, size=s.size) for s in objects])
    return dict(sha256=hashlib.sha256(data).hexdigest(), regions=result,
                staticAXI=values['_bss_end']-TARGET.ram_base,
                gapToMSP=TARGET.stack_top-values['_bss_end'])


def negative_cases(data, expected):
    """Corrupt only local bytearrays. Keep totals fixed for alias and alignment cases."""
    _, sections, symbols, _ = read_elf(data)
    index = {s.name: s for s in sections}
    axi, d2, d3 = (index['.apc.sram_'+key] for key in REGIONS)
    small, sector, ring = sorted((s for s in symbols if s.index == axi.index and s.size),
                                 key=lambda s: s.size)
    buf, = [s for s in symbols if s.index == d2.index and s.size]
    stack, = [s for s in symbols if s.name == '_stack_top']
    boundary, = [s for s in symbols if s.name == '__apc_d2_end']
    header = HEADER.unpack_from(data)
    segments = {header[5]+i*PROGRAM.size for i in range(header[10])}
    segment, = [pos for pos in segments if PROGRAM.unpack_from(data, pos)[2] == d3.start]
    ordinary = next(s for s in symbols if s.index == index['.bss'].index and s.size)
    cases = [
        (sector.offset+4, ring.start, 'Overlapping axi buffers'),
        (small.offset+4, small.start+1, 'Unaligned AXI'),
        (buf.offset+4, buf.start+32, 'Buffer outside d2'),
        (ring.offset+8, 0, 'Buffer sizes axi'),
        (d3.offset+12, d2.start, 'Overlapping sections'),
        (d3.offset+4, 1, 'Expected NOLOAD'),
        (ordinary.offset+4, sector.start, 'Ordinary object outside .bss'),
        (index['.data'].offset+16, 0, 'Payload mismatch .data'),
        (segment+24, 5, 'Executable SRAM buffer d3'),
        (segment+20, d3.size+32, 'Load segment beyond d3'),
        (segment+16, 1, 'Invalid Flash load address'),
        (segment+8, d2.start, 'Overlapping load segments'),
        (d2.offset+8, 0, 'Unexpected SRAM sections'),
        (boundary.offset+4, boundary.start+32, 'Boundary mismatch'),
        (stack.offset+4, stack.start-8, 'Invalid stack'),
    ]
    for offset, value, reason in cases:
        damaged = bytearray(data)
        struct.pack_into('<I', damaged, offset, value)
        try:
            check(damaged, expected)
        except ValueError as exc:
            require(str(exc).startswith(reason), f'Expected {reason}, got {exc}')
        else:
            raise AssertionError(f'Bad layout accepted: {reason}')
    return len(cases)


def fixtures():
    results = {}
    for mode in ('debug', 'release'):
        combined = ROOT/'build/h743-sram'/mode/'NamedMemoryProbe.elf'
        expected = dict(axi=[17, 512, 140800], d2=[40], d3=[37])
        data = combined.read_bytes()
        record = check(data, expected)
        record['rejections'] = negative_cases(data, expected)
        results['combined-'+mode] = record
        for width in (35200, 51200):
            ring = ROOT/'build/edf-1521'/str(width)/mode/'RingMemory.elf'
            results[f'rows-{width}-{mode}'] = check(ring.read_bytes(), dict(axi=[512, 4*width]))
    return results


def sizes(arg):
    result = []
    for group in arg.split(','):
        repeat, _, width = group.rpartition('x')
        count = int(repeat) if 'x' in group else 1
        if not (1 <= count <= 4096 and 1 <= int(width) <= TARGET.ram_bytes):
            raise argparse.ArgumentTypeError('Expected positive sizes, e.g. 512,204800 or 2x2048')
        result.extend([int(width)]*count)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--elf', type=Path, help='Unstripped, linked H743 Flash executable')
    for region in REGIONS:
        parser.add_argument('--'+region, type=sizes, help='Required object sizes, e.g. 512,204800 or 2x2048')
    args = parser.parse_args()
    expected = {key: getattr(args, key) for key in REGIONS if getattr(args, key)}
    if args.elf is None and not expected:
        result = fixtures()
    elif args.elf is not None and len(expected) == len(REGIONS):
        result = check(args.elf.read_bytes(), expected)
    else:
        parser.error('Supply --elf with --axi, --d2 and --d3, or no arguments to test neutral fixtures')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()

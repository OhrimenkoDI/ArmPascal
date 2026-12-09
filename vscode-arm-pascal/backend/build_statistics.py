"""Extract linked image statistics from GNU Arm tools, independently of DWARF availability."""
from bisect import bisect_right
from pathlib import Path
import re


SECTION = re.compile(r'^\s*\d+\s+(\S+)\s+([0-9a-f]+)\s+([0-9a-f]+)\s+([0-9a-f]+)\s+[0-9a-f]+\s+2\*\*\d+\n\s+(.+)$', re.M)
SYMBOL = re.compile(r'^\s*\d+:\s+([0-9a-f]+)\s+(\d+)\s+(\S+)\s+\S+\s+\S+\s+(\d+)\s+(\S+)$', re.M)
INSN = re.compile(r'^\s*([0-9a-f]+):\t([0-9a-f ]+)\t\s*(\S+)(?:\s+(.*))?$')
SOURCE = re.compile(r'^((?:[A-Za-z]:)?[^:\n<>]+\.(?:pas|pp|mpas|inc|s)):(\d+)(?:\s+.*)?$', re.I)
CALL = re.compile(r'^([0-9a-f]+)\s+<')
DIE = re.compile(r'^\s*<(\d+)><([0-9a-f]+)>: Abbrev Number: (\d+)(?: \((DW_TAG_\w+)\))?$', re.M)
ATTRIBUTE = re.compile(r'^\s*<[0-9a-f]+>\s+DW_AT_(\w+)\s*:\s*(.*)$', re.M)


def linked_sections(text):
    sections = []
    for name, size, address, load_address, flags in SECTION.findall(text):
        flags = flags.split(', ')
        sections.append({'name':name, 'bytes':int(size,16), 'address':int(address,16),
                         'loadAddress':int(load_address,16), 'allocated':'ALLOC' in flags,
                         'loaded':'LOAD' in flags})
    return sections


def linked_symbols(text, sections, layout):
    functions, variables, constants = {}, [], []
    ram_ranges = [(layout['ramBase'], layout['ramCapacity'])]
    ram_ranges.extend((region['address'], region['bytes']) for region in layout.get('additionalRam', ()))
    for value, size, kind, section_index, name in SYMBOL.findall(text):
        address, size = int(value,16), int(size)
        section = int(section_index)-1
        if not size or not 0 <= section < len(sections) or not sections[section]['allocated']:
            continue
        entry = {'name':name, 'address':address, 'bytes':size, 'section':sections[section]['name']}
        if kind == 'FUNC':
            address &= ~1
            current = functions.get(address)
            if current is None:
                functions[address] = {**entry, 'address':address, 'instructionBytes':0, 'aliases':[], 'calls':[]}
            else:
                current['aliases'].append(name)
                current['bytes'] = max(current['bytes'],size)
        elif any(start <= address < start + length for start, length in ram_ranges):
            variables.append(entry)
        elif sections[section]['loaded'] and name.startswith(('TC_$','_$','RESSTR')):
            constants.append(entry)
    return functions, sorted(variables,key=lambda row:row['address']), sorted(constants,key=lambda row:row['address'])


def add_code_details(disassembly, functions, flash_base, flash_used, source_location):
    starts = sorted(functions)
    code = 0
    location = None
    for line in disassembly.splitlines():
        if re.match(r'^\s*[0-9a-f]+ <.+>:$', line):
            location = None
        if match := SOURCE.match(line):
            location = {'path':match[1], 'line':int(match[2])}
        match = INSN.match(line)
        if not match or match[3].startswith('.'):
            continue
        addr = int(match[1],16)
        if not flash_base <= addr < flash_base+flash_used:
            continue
        width = len(match[2].replace(' ',''))//2
        code += width
        index = bisect_right(starts,addr)-1
        if index < 0:
            continue
        func = functions[starts[index]]
        if addr >= func['address']+func['bytes']:
            continue
        func['instructionBytes'] += width
        previous = func.get('source')
        if location and (previous is None or
                         (previous['path'] == location['path'] and location['line'] < previous['line'])):
            func['source'] = location
        mnemonic = match[3]
        if mnemonic not in ('bl','bl.w','blx','blx.w','b','b.w'):
            continue
        operand = match[4] or ''
        direct = CALL.match(operand)
        destination = int(direct[1],16)&~1 if direct else None
        if mnemonic in ('b','b.w') and (destination == func['address'] or destination not in functions):
            continue
        kind = 'direct' if direct else 'indirect'
        func['calls'].append({'at':addr, 'target':destination, 'kind':kind})
    if source_location:
        for func in functions.values():
            if 'source' in func:
                func['source'] = source_location(func['source'])
    return code


def local_variables(debug_info, functions):
    entries, parents = {}, []
    dies = list(DIE.finditer(debug_info))
    for index, die in enumerate(dies):
        depth, offset, abbreviation = int(die[1]), int(die[2],16), int(die[3])
        del parents[depth:]
        if not abbreviation:
            continue
        stop = dies[index+1].start() if index+1<len(dies) else len(debug_info)
        attributes = dict(ATTRIBUTE.findall(debug_info[die.end():stop]))
        entries[offset] = (die[4],attributes,parents[-1] if parents else None)
        parents.append(offset)

    def value(attributes, key):
        return re.sub(r'^\([^)]+\)\s*','',attributes.get(key,''),count=1)

    def type_size(attributes):
        visited = set()
        while ref := re.search(r'<0x([0-9a-f]+)>',attributes.get('type','')):
            offset = int(ref[1],16)
            if offset in visited or offset not in entries:
                break
            visited.add(offset)
            tag, attributes, _ = entries[offset]
            size = value(attributes,'byte_size')
            if size:
                return int(size.split()[0],0)
            if tag in ('DW_TAG_pointer_type','DW_TAG_reference_type'):
                return 4
        return None

    locals_ = []
    for tag, attributes, parent in entries.values():
        if tag not in ('DW_TAG_variable','DW_TAG_formal_parameter'):
            continue
        name = value(attributes,'name')
        while parent is not None and entries[parent][0] != 'DW_TAG_subprogram':
            parent = entries[parent][2]
        if not name or parent is None:
            continue
        pc = value(entries[parent][1],'low_pc')
        function = functions.get(int(pc,16)&~1) if pc.startswith('0x') else None
        if function is None:
            continue
        location = value(attributes,'location')
        if '\t' in location:
            location = location.rsplit('\t',1)[1]
        if not location and 'const_value' in attributes:
            location = 'constant '+value(attributes,'const_value')
        locals_.append({'name':name,'scope':function['name'],
                        'kind':'parameter' if tag=='DW_TAG_formal_parameter' else 'local',
                        'bytes':type_size(attributes),'location':location or 'unavailable'})
    return locals_


def fixed_ram_reservations(report):
    regions = []
    if 'fixedDTCMStorage' in report:
        regions.append(('fixedDTCMStorage', 'Fixed DTCM storage'))
    else:
        regions.append(('fixedDTCMRecord', 'Fixed DTCM record'))
    regions.extend((('fixedUART2RxDMABuffer', 'UART2 RX DMA buffer'),
                    ('fixedUART5RxDMABuffer', 'UART5 RX DMA buffer')))
    return sorted(({'name':name, 'address':report[key]['address'], 'bytes':report[key]['bytes']}
                   for key,name in regions if key in report), key=lambda region:region['address'])


def extract(report, run, *, sfr=(), source_location=None):
    name = Path(report['elf']).stem
    layout = report.get('targetProfile',{})
    memory = {'flashBase':layout.get('flash_base',0x08000000), 'flashCapacity':layout.get('flash_bytes',32768),
              'ramBase':layout.get('ram_base',0x20000000), 'ramCapacity':layout.get('ram_bytes',8192),
              'flashUsed':report['flashBytes'], 'ramStatic':report['staticRamBytes']}
    memory['ramAvailable'] = memory['ramCapacity']-memory['ramStatic']
    for key in ('fixedDTCMRecord', 'fixedDTCMStorage'):
        if key in report:
            memory[key] = report[key]
    if 'additionalRam' in report:
        memory['additionalRam'] = report['additionalRam']
    reservations = fixed_ram_reservations(report)
    reserved, end = 0, 0
    for region in reservations:
        start, stop = region['address'], region['address']+region['bytes']
        reserved += max(0, stop-max(start,end))
        end = max(end,stop)
    memory['fixedRamReservations'] = reservations
    memory['fixedRamReserved'] = reserved
    elf = name+'.elf'
    sections = linked_sections(run('objdump','-h',elf))
    if not sections or not any(section['loaded'] for section in sections):
        raise ValueError('ELF loadable sections are unavailable')
    functions, variables, constants = linked_symbols(run('readelf','-sW',elf),sections,memory)
    memory['instructions'] = add_code_details(run('objdump','-dzl',elf),functions,
                                               memory['flashBase'],memory['flashUsed'],source_location)
    memory['flashDataAndPadding'] = memory['flashUsed']-memory['instructions']
    if memory['flashDataAndPadding'] < 0:
        raise ValueError('Disassembly exceeds the linked image size')
    return {'version':1, 'name':name, 'profile':report['profile'], 'target':report.get('target','STM32G030F6'),
            'fpu':report.get('fpu','SOFT'), 'optimizationFlags':report.get('optimizationFlags',[]),
            'sha256':report['sha256'], 'memory':memory,
            'sections':[row for row in sections if row['allocated']],
            'functions':sorted(functions.values(),key=lambda row:row['address']),
            'variables':variables, 'locals':local_variables(run('readelf','--debug-dump=info','-W',elf),functions),
            'constants':constants, 'registers':list(sfr)}


def markdown(data):
    memory = data['memory']
    lines = [f"# {data['name']} — build statistics", '',
             f"{data['target']} · {data['profile']} · {data['fpu']}", '']
    if data.get('optimizationFlags'):
        optimizer = ' '.join(data['optimizationFlags'])
        lines += [f"FPC optimization flags `{optimizer}`", '']
    lines += ['| Memory | Used | Capacity | Used % |',
              '| --- | ---: | ---: | ---: |']
    for label, used, capacity in (
            ('Flash image',memory['flashUsed'],memory['flashCapacity']),
            ('Static RAM',memory['ramStatic'],memory['ramCapacity']),
            *((region['name'], region['bytes'], region['capacityBytes'])
              for region in memory.get('additionalRam', ()))):
        lines.append(f'| {label} | {used:,} | {capacity:,} | {used/capacity:.1%} |')
    lines += ['', f"Thumb instructions occupy **{memory['instructions']:,} bytes**.",
              f"Data and padding in the BIN occupy **{memory['flashDataAndPadding']:,} bytes**.",
              f"RAM available for stack and heap is **{memory['ramAvailable']:,} bytes**.", '']
    reservations = memory.get('fixedRamReservations', [])
    if reservations:
        lines.append(f"Fixed RAM reservations occupy **{memory['fixedRamReserved']:,} bytes**.")
        lines.append('')
        for region in reservations:
            lines.append(f"- {region['name']} occupies **{region['bytes']:,} bytes at 0x{region['address']:08X}**.")
        lines.append('')
    fixed = memory.get('fixedDTCMRecord')
    if fixed and (not reservations or 'fixedDTCMStorage' in memory):
        lines += [f"Fixed DTCM record occupies **{fixed['bytes']:,} bytes at 0x{fixed['address']:08X}**.", '']
    lines += ['## Sections', '', '| Section | Address | Size | Load address |',
              '| --- | ---: | ---: | ---: |']
    for section in data['sections']:
        load = f"0x{section['loadAddress']:08X}" if section['loaded'] else '—'
        lines.append(f"| `{section['name']}` | 0x{section['address']:08X} | {section['bytes']:,} | {load} |")
    for label, key in (('Functions','functions'),('RAM variables','variables'),
                       ('Flash constants','constants'),('SFR','registers')):
        fields = data[key]
        if key == 'functions':
            fields = sorted(fields,key=lambda row:(-row['bytes'],row['address']))
        subtitle = ' | Instructions' if key == 'functions' else ''
        lines += ['', f'## {label}', '', f'| Name | Address | Size{subtitle} |',
                  '| --- | ---: | ---: |' + (' ---: |' if subtitle else '')]
        for row in fields:
            extra = f" {row['instructionBytes']:,} |" if subtitle else ''
            lines.append(f"| `{row['name']}` | 0x{row['address']:08X} | {row['bytes']:,} |{extra}")
        if not fields:
            lines[-2:] = ['No entries available.']
    if data['locals']:
        lines += ['', '## Local variables and parameters', '',
                  '| Function | Name | Location | Size |', '| --- | --- | --- | ---: |']
        for row in data['locals']:
            size = row['bytes'] if row['bytes'] is not None else '—'
            lines.append(f"| `{row['scope']}` | `{row['name']}` | `{row['location']}` | {size} |")
    lines += ['', '## Direct call graph', '']
    functions = {row['address']:row['name'] for row in data['functions']}
    for row in data['functions']:
        calls = dict.fromkeys(functions.get(call['target'],f"0x{call['target']:08X}") if call['target'] is not None
                              else 'indirect call' for call in row['calls'])
        if calls:
            lines += [f"- `{row['name']}`", *[f"  - `{name}`" for name in calls]]
    return '\n'.join(lines)+'\n'

"""Linker-owned uninitialized storage in the selected SRAM bank."""

REGIONS = {
    'axi': ('STM32H743VI', 0x24000000, 0x80000),
    'd2': ('STM32H743VI', 0x30000000, 0x48000),
    'd3': ('STM32H743VI', 0x38000000, 0x10000),
    'dtcm': ('STM32F767ZI', 0x20000000, 0x20000),
}
BSS_REGIONS = frozenset(('axi', 'd2', 'd3'))
SECTIONS = {f'.apc.sram_{region}': region for region in REGIONS}
D2_CLOCK_REGISTER = 0x580244DC
D2_CLOCK_ENABLE = 0xE0000000


def section_literals(tokens, path, target):
    from .callback_project import Module
    from .frontend import CompatibilityError
    from .ram_scopes import ScalarScopes

    scopes = None
    keys = [token.text.casefold() for token in tokens]
    approved, edits = {}, []
    for i, key in enumerate(keys[:-1]):
        if key != 'section' or tokens[i+1].kind != 'literal':
            continue
        region = SECTIONS.get(tokens[i+1].text[1:-1])
        if region is None:
            continue
        required_target = REGIONS[region][0]
        if target != required_target:
            raise CompatibilityError(path, tokens[i], 'RAM001',
                                     f'{region.upper()} storage requires {required_target}')
        start = i - 2
        while start >= 0 and keys[start] not in (';', 'var', 'threadvar', 'const'):
            start -= 1
        declaration = keys[start+1:i-1]
        if (start < 0 or keys[i-1:i] != [';'] or ':' not in declaration or
                '=' in declaration or 'absolute' in declaration or
                keys[start] in ('const', 'threadvar')):
            raise CompatibilityError(path, tokens[i], 'RAM001',
                                     'Named RAM sections require an uninitialized global VAR declaration')
        if scopes is None:
            def fail(index, reason):
                raise CompatibilityError(path, tokens[index], 'RAM001', reason)
            scopes = ScalarScopes(Module(tokens, path), {}, fail)
        colon = start + 1 + declaration.index(':')
        variable = colon - 1
        if not any(binding.declaration == variable and binding.storage == 'module'
                   for binding in scopes.names.get(keys[variable], ())):
            raise CompatibilityError(path, tokens[i], 'RAM001',
                                     'Named RAM sections require an uninitialized global VAR declaration')
        literal = tokens[i+1]
        approved[literal.start] = region
        if region in BSS_REGIONS:
            if declaration.index(':') != 1:
                fail(i, f'{region.upper()} storage requires one object per VAR declaration')
            section = f'.bss.apc.sram_{region}.{scopes.module.name}.{keys[variable]}'
            edits.append((literal.start, literal.end, f"'{section}'"))
    return approved, edits


def memory_window(region, target, occupied_dtcm=()):
    required_target, origin, capacity = REGIONS[region]
    if target != required_target:
        raise ValueError(f'RAM001: {region.upper()} storage requires {required_target}')
    if region == 'dtcm' and occupied_dtcm:
        # Keep linker-managed objects below all reserved legacy DTCM windows.
        first_reserved = min(occupied_dtcm)
        capacity = min(capacity, (first_reserved - origin) & ~31)
        if capacity <= 0:
            raise ValueError('RAM001: No DTCM space precedes the reserved storage')
    return origin, capacity


def linker_script(regions, target, occupied_dtcm=()):
    memory = []
    sections = []
    for region in regions:
        origin, capacity = memory_window(region, target, occupied_dtcm)
        section = f'.apc.sram_{region}'
        destination = f'apc_ram_{region}'
        align_inputs = ''
        # FPC marks .bss.* inputs as writable, allocated zero-fill storage.
        # An explicit reservation must survive --gc-sections without a code reference.
        inputs = f'KEEP(*(.bss{section}.*))' if region in BSS_REGIONS else f'*({section})'
        if region == 'axi':
            destination = 'ram'
            align_inputs = ' SUBALIGN(32)'
        else:
            memory.append(f'  {destination} (rw) : ORIGIN = {origin:#010x}, LENGTH = {capacity:#x}')
        sections.append(f'''  {section} (NOLOAD) : ALIGN(32){align_inputs} {{
    __apc_{region}_start = .;
    {inputs}
    . = ALIGN(32);
    __apc_{region}_end = .;
  }} > {destination}''')
    # Claim named .bss.* inputs before the default wildcard, even without AXI.
    before_bss = any(region in BSS_REGIONS for region in regions)
    insertion = 'INSERT BEFORE .bss;' if before_bss else 'INSERT AFTER .bss;'
    declaration = ['MEMORY {', *memory, '}'] if memory else []
    return '\n'.join([*declaration, 'SECTIONS {', *sections, '}', insertion, ''])


def startup(regions):
    result = []
    for region in regions:
        if region == 'axi':
            continue  # The H743 startup clears the entire AXI bank for ECC.
        clock = ''
        if region == 'd2':
            clock = f'''  ldr r2, ={D2_CLOCK_REGISTER:#010x}
  ldr r3, [r2]
  orr r3, r3, #{D2_CLOCK_ENABLE:#010x}
  str r3, [r2]
  ldr r3, [r2]
  dsb
'''
        result.append(f'''  ldr r0, =__apc_{region}_start
  ldr r1, =__apc_{region}_end
  cmp r0, r1
  beq .L{region}_ready
{clock}  movs r2, #0
.Lclear_{region}_sram:
  str r2, [r0], #4
  cmp r0, r1
  bcc .Lclear_{region}_sram
  dsb
.L{region}_ready:
''')
    return ''.join(result)


def placements(regions, symbols, target, occupied_dtcm=()):
    result = []
    for region in regions:
        origin, capacity = memory_window(region, target, occupied_dtcm)
        begin = symbols[f'__apc_{region}_start']
        end = symbols[f'__apc_{region}_end']
        if region == 'axi':
            if not (origin <= symbols['_edata'] <= begin <= end <= symbols['_bss_start'] <= origin + capacity
                    and begin % 32 == end % 32 == 0):
                raise ValueError('RAM002: Invalid linked AXI SRAM section')
            continue  # Static RAM already accounts for this section.
        if begin != origin or not begin <= end <= origin + capacity or end % 32:
            raise ValueError(f'RAM002: Invalid linked {region.upper()} SRAM section')
        name = 'DTCM RAM' if region == 'dtcm' else region.upper()+' SRAM'
        result.append({'name': name, 'address': begin,
                       'bytes': end - begin, 'capacityBytes': capacity})
    return result

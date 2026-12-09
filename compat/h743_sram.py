"""Linker-owned uninitialized buffers in STM32H743VI D2 and D3 SRAM."""

TARGET = 'STM32H743VI'
REGIONS = {
    'd2': (0x30000000, 0x48000),
    'd3': (0x38000000, 0x10000),
}
SECTIONS = {f'.apc.sram_{region}': region for region in REGIONS}
D2_CLOCK_REGISTER = 0x580244DC
D2_CLOCK_ENABLE = 0xE0000000


def section_literals(tokens, path, target):
    from .frontend import CompatibilityError

    keys = [token.text.casefold() for token in tokens]
    approved = {}
    for i, key in enumerate(keys[:-1]):
        if key != 'section' or tokens[i+1].kind != 'literal':
            continue
        region = SECTIONS.get(tokens[i+1].text[1:-1])
        if region is None:
            continue
        if target != TARGET:
            raise CompatibilityError(path, tokens[i], 'RAM001', 'D2/D3 SRAM sections require STM32H743VI')
        start = i - 2
        while start >= 0 and keys[start] not in (';', 'var', 'threadvar', 'const'):
            start -= 1
        declaration = keys[start+1:i-1]
        if (start < 0 or keys[i-1:i] != [';'] or ':' not in declaration or
                '=' in declaration or 'absolute' in declaration or
                keys[start] in ('const', 'threadvar')):
            raise CompatibilityError(path, tokens[i], 'RAM001',
                                     'D2/D3 SRAM sections require an uninitialized global VAR declaration')
        approved[tokens[i+1].start] = region
    return approved


def linker_script(regions):
    memory = []
    sections = []
    for region in regions:
        origin, capacity = REGIONS[region]
        section = f'.apc.sram_{region}'
        memory.append(f'  apc_ram_{region} (rw) : ORIGIN = {origin:#010x}, LENGTH = {capacity:#x}')
        sections.append(f'''  {section} (NOLOAD) : ALIGN(32) {{
    __apc_{region}_start = .;
    *({section})
    . = ALIGN(32);
    __apc_{region}_end = .;
  }} > apc_ram_{region}''')
    return '\n'.join(['MEMORY {', *memory, '}', 'SECTIONS {', *sections, '}', 'INSERT AFTER .bss;', ''])


def startup(regions):
    result = []
    for region in regions:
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


def placements(regions, symbols):
    result = []
    for region in regions:
        origin, capacity = REGIONS[region]
        begin = symbols[f'__apc_{region}_start']
        end = symbols[f'__apc_{region}_end']
        if begin != origin or not begin <= end <= origin + capacity or end % 32:
            raise ValueError(f'RAM002: Invalid linked {region.upper()} SRAM section')
        result.append({'name': region.upper()+' SRAM', 'address': begin,
                       'bytes': end - begin, 'capacityBytes': capacity})
    return result

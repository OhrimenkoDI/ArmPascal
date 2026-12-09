"""Translate declared fixed-address F401 registers to volatile FPC references."""


WIDTHS = {'byte': (1, 'Byte'), 'word': (2, 'Word'), 'dword': (4, 'LongWord')}
TARGETS = {'STM32F401CC', 'STM32F401RC', 'STM32F401RE'}
MMIO_START = 0x40000000
MMIO_END = 0x40030000


def lower_absolute_sfr(tokens, path, target, handled=()):
    from .frontend import CompatibilityError

    keys = [token.text.lower() for token in tokens]
    edits, covered = [], set()
    for index, key in enumerate(keys):
        if key != 'absolute' or tokens[index].start in handled or index < 4 or index+6 >= len(tokens):
            continue
        if keys[index+2:index+7:2] != [';', ';', ';'] or set(keys[index+3:index+6:2]) != {'volatile', 'sfr'}:
            continue
        name, tp, address = tokens[index-4], tokens[index-2], tokens[index+1]
        if (name.kind != 'id' or keys[index-3] != ':' or keys[index-1] != ';'
                or keys[index-5:index-4] not in (['var'], [';'])):
            raise CompatibilityError(path, name, 'MP005', 'Expected a single VAR register with a scalar type')
        if target is None or target.upper() not in TARGETS:
            raise CompatibilityError(path, address, 'MP005', 'Declared SFR placement requires an STM32F401 target')
        if tp.text.lower() not in WIDTHS:
            raise CompatibilityError(path, tp, 'MP005', 'Declared SFRs require Byte, Word or DWord')
        width, pascal_type = WIDTHS[tp.text.lower()]
        try:
            text = address.text.lower()
            value = int(text[1:], 16) if text.startswith('$') else int(text, 16 if text.startswith('0x') else 10)
        except ValueError:
            raise CompatibilityError(path, address, 'MP005', 'Declared SFRs require a literal MMIO address') from None
        ahb1_apb = MMIO_START <= value <= MMIO_END - width
        otg_fs = 0x50000000 <= value <= 0x50040000 - width
        if value % width or not (ahb1_apb or otg_fs):
            raise CompatibilityError(path, address, 'MP005', 'SFR address is misaligned or outside the supported F401 peripheral range')
        if otg_fs and width != 4:
            raise CompatibilityError(path, address, 'MP005', 'OTG FS registers require DWord accesses')
        # FPC 3.2.2 uses [vol_read, vol_write] when lowering a numeric absolute address.
        end = tokens[index+6]
        edits.append((tp.start, end.end, f'System.{pascal_type} absolute ${value:08X};'))
        covered.update(token.start for token in tokens[index:index+7])
    return edits, covered

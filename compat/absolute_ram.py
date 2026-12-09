"""Bounded absolute storage in the F767 application DTCM window."""

from .callback_project import Module
from .scoped_aliases import declared_names


TARGET = 'STM32F767ZI'
WINDOW_START = 0x2000F000
WINDOW_END = 0x2000F0F0
SCALARS = {
    'byte': (1, 'Byte'),
    'word': (2, 'Word'),
    'dword': (4, 'LongWord'),
    'longword': (4, 'LongWord'),
    'integer': (2, 'SmallInt'),
    'longint': (4, 'LongInt'),
    'real': (4, 'Single'),
}


def record_window(layout=None):
    if layout is None:
        return WINDOW_START, WINDOW_END
    from .aero15t_dtcm import PROFILE as AERO_PROFILE, RECORD_START, RECORD_END
    if layout==AERO_PROFILE:
        return RECORD_START, RECORD_END
    from .goz_g2t_dtcm import PROFILE as G2T_PROFILE, RECORD_END as G2T_END
    if layout==G2T_PROFILE:
        return WINDOW_START, G2T_END
    from .goz_shuttle_dtcm import PROFILE, WINDOW_END as SHUTTLE_END
    if layout != PROFILE:
        raise ValueError(f'DTCM001: Unknown fixed DTCM layout {layout}')
    return WINDOW_START, SHUTTLE_END


def storage_window(layout=None):
    if layout is not None:
        from .aero15t_dtcm import PROFILE, STORAGE_START, STORAGE_END
        if layout==PROFILE:
            return STORAGE_START, STORAGE_END
    return record_window(layout)


def bind_absolute_ram(tokens, path, target, *, dtcm_layout=None):
    from .frontend import CompatibilityError

    if target is None or target.upper() != TARGET:
        return {}, [], set(), False
    module = Module(tokens, path)
    keys = module.keys
    bindings, edits, covered = {}, [], set()
    clear_record = False
    if dtcm_layout is not None:
        from .aero15t_dtcm import PROFILE, view_edits
        if dtcm_layout==PROFILE:
            edits, covered = view_edits(module)

    def fail(i, message):
        raise CompatibilityError(path, tokens[i], 'MP006', message)

    declarations = declared_names(module)
    for i, key in enumerate(keys):
        if (key != 'absolute' or i < 5 or keys[i-3] != ':' or keys[i-1] != ';'
                or keys[i-5] not in ('var', ';') or tokens[i-2].kind != 'id'):
            continue
        end = i+2
        terms = (i+1,)
        if keys[i-2] in SCALARS and keys[end:end+1] == ['+']:
            end = i+4
            terms = (i+1,i+3)
        if keys[end:end+1] != [';'] or any(tokens[term].kind not in ('number', 'hex') for term in terms):
            continue
        if keys[end+1:end+2] in (['volatile'], ['sfr'], ['far']):
            continue  # These qualifiers belong to the separate peripheral path.
        address = 0
        try:
            for term in terms:
                value = keys[term]
                if value.startswith('$'):
                    address += int(value[1:], 16)
                else:
                    address += int(value, 16 if value.startswith('0x') else 10)
        except ValueError:
            fail(i+1, 'Fixed DTCM storage requires a literal byte address or two added literals')
        if not WINDOW_START <= address < WINDOW_END:
            continue
        start = i - 4
        if tokens[start].kind != 'id' or start not in declarations:
            fail(i, 'Fixed DTCM storage requires one VAR declaration')
        boundary = module.boundary if not module.public(start) else 0
        section = next((token for token in reversed(keys[boundary:start])
                        if token in ('var', 'const', 'type', 'begin', 'end')), None)
        if section != 'var' or (not module.public(start) and
                any(k in ('procedure', 'function', 'operator', 'begin') for k in keys[boundary:start])):
            fail(i, 'Fixed DTCM storage requires module-level VAR storage')
        if keys[i-2] not in SCALARS:
            if address != WINDOW_START:
                fail(i+1, 'A fixed DTCM record must begin at the application window base')
            type_declarations = [j for j in declarations if keys[j] == keys[i-2]]
            if (len(type_declarations) != 1
                    or not 0 < type_declarations[0] < start
                    or keys[type_declarations[0]+1:type_declarations[0]+3] != ['=', 'record']):
                fail(i, 'Fixed DTCM aggregate storage requires a local named record type')
            record_name = tokens[i-2].text
            start_address, end_address = record_window(dtcm_layout)
            record_bytes = end_address - start_address
            guard = (f'{{$if SizeOf({record_name}) <> {record_bytes}}}'
                     f'{{$error MP006: Fixed DTCM record must fill the {record_bytes}-byte application window}}'
                     '{$endif} ')
            edits.append((tokens[start].start, tokens[start].start, guard))
            edits.append((tokens[i-1].start, tokens[end].end, f' absolute ${address:08X};'))
            covered.add(tokens[i].start)
            clear_record = True
            continue
        width, pascal_type = SCALARS[keys[i-2]]
        if address % width or address + width > WINDOW_END:
            fail(i+1, 'Fixed DTCM address is misaligned or exceeds the application window')
        if any(keys[n] in (keys[i-2], 'system') for n in declarations):
            fail(i, 'Fixed DTCM scalar type or System namespace is shadowed')
        name = keys[start].upper()
        if name in bindings:
            fail(start, 'Duplicate fixed DTCM scalar name')
        bindings[name] = (address, 0 if keys[i-2] == 'real' else width * 8)
        edits.append((tokens[i-2].start, tokens[end].end, f'System.{pascal_type} absolute ${address:08X};'))
        covered.add(tokens[i].start)
    return bindings, edits, covered, clear_record

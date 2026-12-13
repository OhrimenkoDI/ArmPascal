"""F401 I2C1_CR1 whole-word accesses in the explicit i2c1-f401 profile."""
from .f401_i2c_bits import LIBRARY

REGISTER = 'i2c1_cr1'
HELPER = '__APCF401WriteCR1'
OWNED = {REGISTER, HELPER.lower()}
ADDRESS = 0x40005400
WORD = f'@System.PLongWord(${ADDRESS:08X})^'
READ = f'MikroCompat.__APCVolatileLoad32({WORD})'
# RM0368 section 18.6.1. Support plain I2C configuration only.
DEFINED = 0xBFFB
CONFIG = 0x04C1  # ACK, NOSTRETCH, ENGC, PE
PENDING = 0x1300  # PEC, STOP, START
FIRST = {'begin','repeat',';','then','else','do',':'}
END = {'end','until',';','else'}


def write_helper():
    # A value parameter snapshots ordinary scalar storage once, even if an IRQ
    # changes it between the range check and the volatile store.
    return (f'procedure {HELPER}(V:System.LongWord); begin '
            f'if ((V and ${0xFFFFFFFF ^ CONFIG:08X}) <> 0) or ((V and $401) = $400) then System.Halt(218); '
            f'if ({READ} and ${PENDING:X}) <> 0 then System.Halt(219); '
            f'MikroCompat.__APCVolatileStore32({WORD}, V) end; ')


def lower(tokens, path, libraries, project):
    if LIBRARY not in libraries:
        return []
    from .callback_project import Module
    from .const_pointers import enum_declarations
    from .frontend import CompatibilityError
    from .ram_scopes import ScalarScopes
    from .record_members import has_storage_modifier
    from .sbit_bindings import public_names
    from .scoped_aliases import declared_names

    uses = [i for i,t in enumerate(tokens) if t.kind=='id' and t.text.lower() in OWNED]
    if not uses:
        return []
    module = Module(tokens, path)
    keys = module.keys

    def fail(i, msg):
        raise CompatibilityError(path, tokens[i], 'MP024', msg)

    types = {'dword':'dword', 'longword':'longword'}
    protected = set(types) | {'system','mikrocompat'}
    if protected & {keys[j] for j in declared_names(module) | enum_declarations(module)}:
        fail(uses[0], 'I2C1_CR1 requires unshadowed system types')
    for dep, _ in module.imports:
        matches = [m for m in getattr(project,'modules',()) if m.is_unit and m.name==dep]
        if len(matches)!=1 or public_names(matches[0]) & (protected | OWNED):
            fail(uses[0], 'Cannot verify I2C1_CR1 names in USES')
    scopes = ScalarScopes(module, types, fail)

    def scalar(j):
        try:
            binding = scopes.resolve(j)
        except CompatibilityError:
            fail(j, 'I2C1_CR1 requires an unambiguous directly declared DWord variable')
        if (binding.storage not in ('module','local','value-parameter')
                or binding.kind not in types or has_storage_modifier(module,binding.declaration)):
            fail(j, 'I2C1_CR1 requires ordinary DWord storage')

    edits = []
    anchor = None
    for i in uses:
        if keys[i] != REGISTER:
            fail(i, 'The generated I2C1_CR1 helper is private')
        if (i>=3 and keys[i-3] in FIRST and keys[i-1]==':='
                and tokens[i-2].kind=='id' and i+1<len(keys) and keys[i+1] in END):
            scalar(i-2)
            edits.append((tokens[i].start,tokens[i].end,READ))
            continue
        if (i<1 or i+3>=len(keys) or keys[i-1] not in FIRST or keys[i+1]!=':=' or keys[i+3] not in END):
            fail(i, 'I2C1_CR1 requires a direct whole-register assignment')
        rhs = tokens[i+2]
        if rhs.kind=='id':
            scalar(i+2)
            value = rhs.text
        elif rhs.kind in ('number','hex'):
            literal = keys[i+2]
            try:
                raw = int(literal[1:],16) if literal.startswith('$') else int(literal,16 if rhs.kind=='hex' else 10)
            except ValueError:
                fail(i+2, 'I2C1_CR1 requires an unsigned integer literal')
            if raw & ~DEFINED:
                fail(i+2, 'I2C1_CR1 literal sets reserved bits')
            if raw & ~CONFIG or (raw & 0x401) == 0x400:
                fail(i+2, 'I2C1_CR1 accepts PE, ENGC and NOSTRETCH. ACK requires PE')
            value = f'${raw:X}'
        else:
            fail(i+2, 'I2C1_CR1 requires an unsigned literal or DWord')
        if anchor is None:
            owner = scopes.owners[i]
            if owner in scopes.bodies:
                anchor = tokens[owner-1].start
            elif not owner and not module.is_unit:
                anchor = next((t.start for j,t in enumerate(tokens[:i]) if keys[j]=='begin' and not scopes.owners[j]),None)
            if anchor is None:
                fail(i, 'Cannot place I2C1_CR1 helper outside an executable routine')
            edits.append((anchor,anchor,write_helper()))
        edits.append((tokens[i].start,tokens[i].end,HELPER+'('))
        edits.append((tokens[i+1].start,tokens[i+1].end,''))
        edits.append((rhs.start,rhs.end,value+')'))
    return edits

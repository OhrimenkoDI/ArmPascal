"""Validate the measured Aero15t record, storage window and absolute views."""

import hashlib

from .capacities import CapacityConstants
from .records import field_spans, record_definitions
from .scoped_aliases import declared_names


PROFILE = 'aero15t'
TARGET = 'STM32F767ZI'
STORAGE_START, STORAGE_END = 0x2000EFFC, 0x2000F5D8
RECORD_START, RECORD_END = 0x2000F000, 0x2000F508
MAINVAR_SHA256 = 'b9d1c7c38f13572c8a4c6f8c723684979ccee45ccdb873215784d425c94adaea'
TYPES_SHA256 = '8a65198fd23105912422b3589d098bb503bd6ec3e57ca8bfe6c4c9c72015efac'
TYPE_OWNERS = ('umainvar', 'umodeldata', 'udrivedcpc')
PRIMITIVES = {'byte', 'char', 'word', 'integer', 'real', 'longint', 'dword', 'boolean'}
VIEWS = {'headmainvar': ('byte', '1500'), 'headmainvar32': ('dword', '375')}
OVERLAYS = {name:(index*4,'dword') for index,name in
            enumerate('mainstatus inpphys inpprog inpmask inpuser outphys outprog outmask outuser'.split())}
OVERLAYS.update({name:(index,'byte') for index,name in
                 enumerate('sregstatus smanstatus sonlinefailure0 ssafetyfailure'.split())})


def fail(reason):
    raise ValueError(f'DTCM001: --dtcm-layout {PROFILE} {reason}')


def type_declarations(modules):
    declarations = {}
    for module in modules.values():
        for record in record_definitions(module.tokens, {}):
            key = (module.name, record['name'])
            assert key not in declarations
            declarations[key] = ('record', record)
        keys = module.keys
        for index in range(1, len(keys) - 4):
            if keys[index - 1] not in ('type', ';') or keys[index + 1:index + 4] != ['=', 'array', '[']:
                continue
            end = keys.index(']', index + 4) + 3
            assert keys[end - 2] == 'of' and module.tokens[end - 1].kind == 'id'
            key = (module.name, keys[index])
            assert key not in declarations
            declarations[key] = ('array', (index + 2, end))
    emitted = {}

    def emit(owner, name):
        if name in PRIMITIVES:
            return name
        if (owner, name) not in declarations:
            candidates = {dep for dep, _ in modules[owner].imports if (dep, name) in declarations}
            assert len(candidates) == 1, (owner, name, candidates)
            owner, = candidates
        identifier = 'Probe_' + name
        if identifier in emitted:
            assert emitted[identifier][0] == owner
            return identifier
        module = modules[owner]
        key = (owner, name)
        kind, data = declarations[key]
        if kind == 'array':
            body = shape(module, *data)
        else:
            assert data['fields'] is not None, key
            lines = ['packed record' if data['packed'] else 'record']
            for names, start, stop in field_spans(module.tokens, data['start'], data['end']):
                field = ', '.join(module.keys[index] for index in names)
                lines.append(f'  {field}: {shape(module, start, stop)};')
            body = '\n'.join([*lines, 'end'])
        emitted[identifier] = (owner, f'{identifier} = {body};')
        return identifier

    def shape(module, first, last):
        keys = module.keys
        if last == first + 1:
            return emit(module.name, keys[first])
        assert keys[first:first + 2] == ['array', '['], keys[first:last]
        dots = keys.index('..', first + 2, last)
        close = keys.index(']', dots + 1, last)
        assert keys[close + 1] == 'of'
        bounds = CapacityConstants(module.tokens)
        lower, upper = bounds.expression(first + 2, dots), bounds.expression(dots + 1, close)
        return f'array[{lower}..{upper}] of {shape(module, close + 2, last)}'

    assert emit('umainvar', 'tmainvar') == 'Probe_tmainvar'
    return emitted


def type_graph(modules):
    declarations = type_declarations(modules)
    return '\n'.join(text for _,text in declarations.values()),list(declarations)


def overlays(module):
    for name in OVERLAYS:
        public_declaration(module,name)
    from .absolute_ram import SCALARS, bind_absolute_ram

    bindings,_,covered,record = bind_absolute_ram(module.tokens,module.path,TARGET)
    expected = {name.upper():(RECORD_START+offset,8*SCALARS[kind][0])
                for name,(offset,kind) in OVERLAYS.items()}
    if bindings!=expected or len(covered)!=len(expected) or record:
        fail('requires the nine DWord and four Byte uPerf overlays')
    return covered


def public_declaration(module,name):
    matches = [index for index in declared_names(module) if module.keys[index]==name]
    if len(matches)!=1 or not module.public(matches[0]):
        fail(f'requires exactly one public {module.name}.{name} declaration')
    return matches[0]


def array_views(module):
    for name,(kind,count) in VIEWS.items():
        index = public_declaration(module,name)
        signature = [name,':','array','[','0','..',count,'-','1',']','of',kind,';',
                     'absolute','0x2000f000','-','4',';']
        if module.keys[index:index+len(signature)]!=signature:
            fail(f'requires the measured {name} view of the Aero15t window')
        yield index+12,index+17


def view_edits(module):
    edits,covered = [],set()
    for first,last in array_views(module):
        edits.append((module.tokens[first].start,module.tokens[last].end,f' absolute ${STORAGE_START:08X};'))
        covered.add(module.tokens[first+1].start)
    return edits,covered


def address_literal(text):
    value = text.casefold()
    return int(value[1:],16) if value.startswith('$') else int(value,16 if value.startswith('0x') else 10)


def dctm_declarations(module):
    # The extended profile accepts only the 16 known numeric physical declarations.
    for index,key in enumerate(module.keys[:-1]):
        token = module.tokens[index+1]
        if key!='absolute' or token.kind not in ('hex','number'):
            continue
        address = address_literal(token.text)
        operation = module.keys[index+2:index+3]
        if operation in (['+'],['-']) and index+3<len(module.tokens) and module.tokens[index+3].kind in ('hex','number'):
            offset = address_literal(module.tokens[index+3].text)
            address += offset if operation[0]=='+' else -offset
        if 0x20000000<=address<0x20020000:
            yield module.tokens[index].start


def verify_project(target,modules):
    if target!=TARGET:
        fail(f'requires {TARGET}')
    owners = {}
    for name in (*TYPE_OWNERS,'uperf'):
        matches = [module for module in modules if module.name==name and module.is_unit]
        if len(matches)!=1:
            fail(f'requires exactly one {name} owner')
        owners[name] = matches[0]
    owner = owners['umainvar']
    record = public_declaration(owner,'mainvar')
    if owner.keys[record:record+7]!=['mainvar',':','tmainvar',';','absolute','0x2000f000',';']:
        fail('requires the measured MainVar record declaration')
    try:
        graph,_ = type_graph({unit.name:unit for unit in modules if unit.is_unit})
    except (AssertionError, KeyError, ValueError, IndexError):
        fail('requires the measured tMainVar graph of 16 dependent types')
    if hashlib.sha256(graph.encode('utf-8')).hexdigest()!=TYPES_SHA256:
        fail('requires the measured tMainVar graph of 16 dependent types')
    _,views = view_edits(owner)
    accepted = {owner.path:views | {owner.tokens[record+4].start},
                owners['uperf'].path:overlays(owners['uperf'])}
    for module in modules:
        if set(dctm_declarations(module))!=accepted.get(module.path,set()):
            fail(f'found an extra or displaced DTCM declaration in {module.name}')
    return owner.path


def normalize_separator(source):
    """Use one archived indentation space for the legacy missing delimiter."""
    declaration = 'tArBlockDATA = array [1..4] of tBlockDATA'
    if source.count(declaration)!=1:
        fail('requires the archived tArBlockDATA declaration')
    first = source.index(declaration)+len(declaration)
    comment = source.index('//',first)
    gap = source[first:comment]
    if not gap.isspace() or not gap.endswith(' '):
        fail('requires the archived tArBlockDATA delimiter gap')
    return source[:comment-1]+';'+source[comment:]

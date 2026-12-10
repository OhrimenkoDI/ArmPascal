"""Keep fixed-string functions in the ARM backend's result storage."""

from dataclasses import dataclass, replace

from .callback_project import Module
from .capacities import CapacityConstants
from .ram_scopes import ScalarScopes


VALUE_TYPES = {'byte', 'word', 'dword', 'short', 'integer', 'longint', 'real', 'extended'}


@dataclass(frozen=True)
class ResultHeader:
    declaration: int
    result_type: int
    closing: int
    capacity: int
    parameters: tuple[str, ...]


def value_parameters(tokens, keys, opening):
    parameters = []
    position = opening+1
    while position+3 < len(keys) and tokens[position].kind == 'id':
        count = 1
        while keys[position+1:position+2] == [',']:
            position += 2
            if position >= len(keys) or tokens[position].kind != 'id':
                return (), None
            count += 1
        if (position+3 >= len(keys) or keys[position+1] != ':'
                or keys[position+2] not in VALUE_TYPES):
            break
        parameters.extend([keys[position+2]]*count)
        position += 3
        if keys[position] == ')':
            return tuple(parameters), position
        if keys[position] != ';':
            break
        position += 1
    return (), None


def result_headers(tokens, keys):
    if 'string' not in keys:
        return {}
    constants = None
    groups = {}
    for i, key in enumerate(keys[:-3]):
        if key != 'function' or tokens[i+1].kind != 'id' or keys[i+2] != '(':
            continue
        parameters, closing = value_parameters(tokens, keys, i+2)
        if closing is None or keys[closing+1:closing+4] != [':', 'string', '[']:
            continue
        if constants is None:
            constants = CapacityConstants(tokens)
        result_type = closing+2
        try:
            capacity, end = constants.string_capacity(result_type)
        except ValueError:
            continue
        if capacity <= 255 and keys[end+1:end+2] == [';']:
            groups.setdefault(keys[i+1], []).append(ResultHeader(i+1, result_type, end, capacity, parameters))
    return groups


def fixed_result_call(keys, call, stop, calls):
    from .sbit_calls import argument_spans

    header = calls.get(keys[call])
    if header is None or keys[call+1:call+2] != ['('] or keys[stop-1] != ')':
        return None
    spans = argument_spans(keys,call+1)
    if len(spans) == len(header.parameters) and spans[-1][1] == stop-1:
        return header
    return None


def visible_imported_calls(module, project, scopes):
    from .sbit_bindings import public_names

    seen = set(module.keys)
    owners_by_name, exports = {}, {}
    for dep, _ in module.imports:
        matches = [owner for owner in getattr(project, 'modules', ()) if owner.is_unit and owner.name == dep]
        if len(matches) != 1:
            continue
        owner, = matches
        names = public_names(owner) & seen
        for name in names:
            owners_by_name.setdefault(name, set()).add(owner.path)
        if 'overload' in owner.keys:
            continue
        for name, headers in result_headers(owner.tokens, owner.keys).items():
            if name not in names:
                continue
            public = [header for header in headers if owner.public(header.declaration)]
            if len(public) != 1:
                continue
            header, = public
            declarations = {i for i in owner.declarations if owner.public(i) and owner.keys[i] == name}
            if declarations == {header.declaration}:
                exports[name] = header
    return {name: header for name,header in exports.items()
            if len(owners_by_name[name]) == 1 and name not in scopes.names}


def prepare_fixed_results(tokens, path, project=None):
    keys = [token.text.casefold() for token in tokens]
    headers = result_headers(tokens, keys)
    empty = (tokens, {}, {}, set(), [], [])
    if not headers and (project is None or 'string' not in keys or 'uses' not in keys):
        return empty

    def unsupported(_index, _message):
        raise ValueError

    module = Module(tokens, path)
    try:
        scopes = ScalarScopes(module, {}, unsupported)
    except ValueError:
        return empty

    protected, aliases = set(), {}
    calls = visible_imported_calls(module, project, scopes)
    edited = list(tokens)
    edits, renames = [], []
    for name, variants in headers.items():
        declared = {header.declaration for header in variants}
        if declared != {binding.declaration for binding in scopes.names.get(name, ())}:
            continue
        bodies = [header for header in variants if header.declaration in scopes.bodies]
        if len(bodies) != 1 or len(variants) > 2:
            continue
        body, = bodies
        scope, capacity = body.declaration, body.capacity
        if any(header.capacity != capacity or header.parameters != body.parameters
               or (header != body and not module.public(header.declaration)) for header in variants):
            continue
        if any(binding.scope in (0, scope) for binding in scopes.names.get('result', ())):
            continue
        first, last = scopes.bodies[scope]
        if {'with', 'goto', 'label'}.intersection(keys[first:last]):
            continue
        uses = [j for j in range(first+1, last) if keys[j] == 'result' and keys[j-1] != '.']
        if not uses:
            continue
        alias = f'__APCStringResult{scope}'
        aliases[alias.casefold()] = capacity
        calls[name] = body
        generated_type = f'__APCString{capacity}'
        for header in variants:
            first_type = tokens[header.result_type].start
            protected.add(first_type)
            edits.append((first_type, tokens[header.closing].end, generated_type))
        edits.append((tokens[first].start, tokens[first].start,
                      f'var {alias}: {generated_type} absolute Result;\n'))
        for j in uses:
            renames.append((tokens[j].start, tokens[j].end, alias))
            edited[j] = replace(tokens[j], text=alias)
    return edited, aliases, calls, protected, edits, renames


class ResultSnapshots:
    """Allocate one local snapshot per routine and capacity, including main."""

    def __init__(self,module,approved_with):
        from .sbit_bindings import named_with_scopes

        self.module=module
        self.ranges=named_with_scopes(module,approved_with)
        self.scopes=None
        self.names={}
        self.reserved=set(module.keys)

    def allocate(self,destination,capacity):
        module=self.module
        if not module.keys[destination].isidentifier() or capacity>255 or self.ranges is None:
            return None
        if any(start<=destination<=end for start,end in self.ranges):
            return None
        if self.scopes is None:
            def unsupported(_index,_message):
                raise ValueError
            try:
                self.scopes=ScalarScopes(module,{},unsupported)
            except ValueError:
                return None
        scope=self.scopes.owners[destination]
        if scope:
            first,last=self.scopes.bodies.get(scope,(0,0))
            if not first<destination<last:
                return None
        elif not module.is_unit:
            first=next((i for i,key in enumerate(module.keys)
                        if key=='begin' and self.scopes.owners[i]==0),len(module.keys))
            if first>=destination:
                return None
        else:
            return None
        identity=first,capacity
        if identity in self.names:
            return self.names[identity],None
        suffix=len(self.names)
        while f'__apcconcatsnapshot{suffix}' in self.reserved:
            suffix+=1
        name=f'__APCConcatSnapshot{suffix}'
        self.reserved.add(name.casefold())
        self.names[identity]=name
        position=module.tokens[first].start
        return name,(position,position,f'var {name}: array[0..{capacity}] of System.Byte;\n')


def concat_fixed_result(tokens, keys, capacity, start, stop, calls, resolve_name, snapshots):
    from .concat import encode_literal
    from .literals import constant_string

    if capacity is None or stop-start<6:
        return None
    depth, separators=0,[start-1]
    for i in range(start,stop):
        key=keys[i]
        if key in ('(','['):
            depth+=1
        elif key in (')',']'):
            depth-=1
        elif not depth and key=='+':
            separators.append(i)
    if len(separators)==1:
        return None
    results=[]
    for first,end in zip(separators,[*separators[1:],stop]):
        call=first+1
        header = fixed_result_call(keys,call,end,calls)
        if header is not None:
            results.append((call,end,header))
    if len(results)!=1:
        return None
    (call,end,header),=results
    destination=start-2
    preserve=keys[start]==keys[destination] and keys[start+1:start+2]==['+']
    prefix_start=start+2 if preserve else start
    try:
        prefix=constant_string(tokens[prefix_start:call-1],allow_single_code=True,resolve_name=resolve_name) if call>prefix_start else ''
        suffix=constant_string(tokens[end+1:stop],allow_single_code=True,resolve_name=resolve_name) if end<stop else ''
    except ValueError:
        return None
    if len(prefix)+header.capacity+len(suffix)>capacity:
        raise ValueError('Fixed string result and literal fragments exceed destination capacity')

    before='MikroStrings.__APCConcatResult('
    prefix_arguments=f',{encode_literal(prefix)},'
    after=f',{encode_literal(suffix)})'
    edits=[]
    if preserve:
        allocation=snapshots().allocate(destination,capacity)
        if allocation is None:
            return None
        name,declaration=allocation
        if declaration is not None:
            edits.append(declaration)
        before=(f'begin MikroStrings.MikroStringCopy({name},{tokens[destination].text}); '
                'MikroStrings.__APCAppendResult(')
        prefix_arguments=f',{name},{encode_literal(prefix)},'
        after+=' end'
    edits.extend(((tokens[destination].start,tokens[destination].start,before),
                  (tokens[destination+1].start,tokens[destination+1].end,prefix_arguments),
                  (tokens[end-1].end,tokens[end-1].end,after)))
    consumed=[*tokens[start:call],*tokens[end:stop]]
    edits.extend((token.start,token.end,'') for token in consumed)
    allowed={token.start for token in consumed if token.kind=='literal' or token.text=='#'}
    return edits,allowed

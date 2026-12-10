"""Preserve local two-byte Char writes into a verified string element range."""

from .const_pointers import enum_declarations
from .ram_scopes import ScalarScopes
from .scoped_aliases import declared_names
from .sbit_bindings import named_with_scopes, public_names
from .sbit_calls import argument_spans
from .string_var_literals import matches_header


HEADER = ('procedure', None, '(', 'var', None, ':', 'char', ';', None, ':', 'byte', ')', ';')


def lower_char_digit_pairs(module, strings, constants, project, fail):
    keys,tokens = module.keys,module.tokens
    candidates = [i+1 for i,key in enumerate(keys[:-1])
                  if key=='procedure' and matches_header(module,i+1,HEADER)]
    if not candidates:
        return [],set(),set()

    protected = {'byte','char','system','inc'}
    if module.name in protected or any(
            keys[i] in protected for i in declared_names(module) | enum_declarations(module)):
        return [],set(),set()
    for dependency,_ in module.imports:
        owners = [owner for owner in getattr(project,'modules',())
                  if owner.is_unit and owner.name==dependency]
        if len(owners)!=1 or protected & public_names(owners[0]):
            return [],set(),set()

    ranges = named_with_scopes(module)
    if ranges is None:
        return [],set(),set()

    def unsupported(*_):
        raise ValueError

    try:
        scopes = ScalarScopes(module,{},unsupported)
    except ValueError:
        return [],set(),set()
    edits, literals, elements = [],set(),set()
    for i in candidates:
        name,destination,value = keys[i],keys[i+3],keys[i+7]
        body,end = scopes.bodies.get(i,(0,0))
        if (not body or module.public(i) or body!=i+18
                or {binding.declaration for binding in scopes.names.get(name,())}!={i}):
            continue
        pointer = keys[i+13]
        if keys[i+12:body]!=['var',pointer,':','^','char',';']:
            continue
        setup = [pointer,':=','@',destination,';']
        tens = [pointer,'^',':=',"'0'",'+',value,'div','10',';']
        increment = ['inc','(',pointer,')',';']
        ones = [pointer,'^',':=',"'0'",'+',value,'mod','10',';']
        if keys[body+1:end]!=setup+tens+increment+ones:
            continue
        for operator in (body+len(setup)+7,body+len(setup)+len(tens)+len(increment)+7):
            literal = tokens[operator-3]
            edits.extend(((literal.start,literal.end,'System.AnsiChar(System.Byte(48'),
                          (tokens[operator+1].end,tokens[operator+1].end,'))')))
            literals.add(literal.start)

        for call in range(1,len(keys)):
            if keys[call]!=name or call==i:
                continue
            if (call<i or keys[call-1] in ('.','@') or keys[call+1:call+2]!=['(']
                    or any(start<=call<=stop for start,stop in ranges)):
                fail(call,'A two-byte Char write must call the local procedure directly')
            spans = argument_spans(keys,call+1)
            if len(spans)!=2:
                fail(call,'A two-byte Char write requires a destination and one Byte value')
            start,stop = spans[0]
            storage = strings.get(keys[start])
            if (stop-start!=4 or keys[start+1]!='[' or keys[stop-1]!=']'
                    or storage is None or storage.capacity is None or storage.readonly):
                fail(start,'A two-byte Char write requires a fixed writable string or Char array element')
            try:
                offset = constants.expression(start+2,start+3)
            except ValueError:
                fail(start+2,'A two-byte Char write requires a constant element index')
            if not storage.lower_bound<=offset<storage.lower_bound+storage.capacity:
                fail(start+2,'A two-byte Char write exceeds the destination buffer')
            edits.extend(((tokens[start].start,tokens[start].start,'System.PAnsiChar(@'),
                          (tokens[stop-1].end,tokens[stop-1].end,')^')))
            elements.add(start)
    return edits,literals,elements

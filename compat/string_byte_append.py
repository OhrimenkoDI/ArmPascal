"""Append a single ordinal from a Char variable or a string element."""

from .capacities import CapacityConstants
from .ram_scopes import ScalarScopes
from .sbit_bindings import named_with_scopes


def lower_byte_appends(module, variables, approved_with=None):
    keys,tokens=module.keys,module.tokens
    candidates=[i for i in range(len(keys)-5)
                if keys[i] in variables and not variables[keys[i]].readonly
                and not variables[keys[i]].character_array and variables[keys[i]].capacity is not None
                and keys[i+1:i+4]==[':=',keys[i],'+']]
    if not candidates:
        return [],set(),set()
    ranges=named_with_scopes(module,approved_with)
    if ranges is None:
        return [],set(),set()

    def unsupported(_index,_message):
        raise ValueError

    widths={kind:kind for kind in ('byte','word','dword','longword','integer','longint','char')}
    try:
        scopes=ScalarScopes(module,widths,unsupported)
    except ValueError:
        return [],set(),set()
    if widths.keys() & scopes.names.keys():
        return [],set(),set()
    constants=CapacityConstants(tokens)

    def index_is_valid(token_index, variable):
        if tokens[token_index].kind in ('number','hex'):
            return variable.capacity is None or constants.expression(token_index,token_index+1)<=variable.capacity
        return scopes.resolve(token_index).kind!='char'

    edits,used,char_reads=[],set(),set()
    for i in candidates:
        if any(start<=i<=end for start,end in ranges):
            continue
        first=i+4
        stop=next((j for j in range(first,len(keys)) if keys[j] in (';','end','else')),len(keys))
        source=keys[first]
        if source in variables and variables[source].character_array:
            continue
        try:
            if (stop==first+4 and source in variables and keys[first+1]=='['
                    and keys[first+3]==']' and index_is_valid(first+2,variables[source])):
                used.add(first)
            elif stop==first+1 and scopes.resolve(first).kind=='char':
                char_reads.add(first)
            else:
                continue
        except ValueError:
            continue
        used.update((i,i+2))
        edits.extend(((tokens[i].start,tokens[i].start,'MikroStrings.MikroStringAppendChar('),
                      (tokens[i+1].start,tokens[i+1].end,','),
                      (tokens[i+2].start,tokens[i+2].end,''),
                      (tokens[i+3].start,tokens[i+3].end,'System.Byte('),
                      (tokens[stop-1].end,tokens[stop-1].end,'))')))
    return edits,used,char_reads

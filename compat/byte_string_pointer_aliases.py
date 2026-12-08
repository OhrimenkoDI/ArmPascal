"""Local legacy ^string[1] used as a raw alias of an existing Byte pointer."""

from .callback_project import Module
from .ram_scopes import ScalarScopes
from .records import parameter_regions
from .sbit_calls import argument_spans


def byte_value_positions(module, routine):
    keys, tokens = module.keys, module.tokens
    if keys[routine-1]!='procedure' or keys[routine+1]!='(':
        return None
    regions = {a:b for a,b,_ in parameter_regions(tokens)}
    first, count = routine+2, 0
    valid = set()
    modes = ('var','const','out','constref')
    while first in regions:
        end = regions[first]
        start = first+1 if keys[first] in modes else first
        colon = next((j for j in range(start,end) if keys[j]==':'),end)
        names = list(range(start,colon,2))
        if (not names or colon==end or (colon-start)%2!=1 or any(tokens[j].kind!='id' for j in names)
                or any(keys[j]!=',' for j in range(start+1,colon,2))):
            return None
        if start==first and keys[colon+1:end]==['^','byte']:
            valid.update(range(count,count+len(names)))
        count += len(names)
        if keys[end]==')':
            return count,valid
        first = end+1
    return None


def forwarded_arguments(module, project, scopes, aliases):
    from .sbit_bindings import public_names

    owners = {}
    for dependency,position in module.imports:
        matches = [owner for owner in getattr(project,'modules',()) if owner.is_unit and owner.name==dependency]
        if len(matches)!=1:
            return set()
        owner = matches[0]
        available = module.boundary if module.is_unit and not module.public(position) else 0
        owners[dependency] = owner,min(available,owners.get(dependency,(None,available))[1]),public_names(owner)

    keys = module.keys
    valid = set()
    for i in range(1,len(keys)-1):
        name = keys[i]
        if name in scopes.names or keys[i+1]!='(' or keys[i-1] not in ('begin',';','then','else','do'):
            continue
        spans = argument_spans(keys,i+1)
        present = {argument:first for argument,(first,end) in enumerate(spans) if end==first+1 and keys[first] in aliases}
        if not present:
            continue
        visible = [owner for owner,start,names in owners.values() if start<=i and name in names]
        if len(visible)!=1:
            continue
        owner = visible[0]
        declarations = {n for n in owner.declarations if owner.public(n) and owner.keys[n]==name}
        if len(declarations)!=1:
            continue
        shape = byte_value_positions(owner,next(iter(declarations)))
        if shape is None:
            continue
        count, positions = shape
        if len(spans)==count:
            valid.update(present[argument] for argument in present.keys() & positions)
    return valid


def lower_byte_string_pointer_aliases(tokens, path, project):
    keys = [token.text.lower() for token in tokens]
    declarations = [i for i in range(2,len(keys)-5) if keys[i-1:i+6]==[':','^','string','[','1',']',';']]
    if not declarations:
        return [],set()

    from .frontend import CompatibilityError

    def fail(i,reason):
        raise CompatibilityError(path,tokens[i],'MP018',reason)

    module = Module(tokens,path)
    scopes = ScalarScopes(module,{},fail)
    forwarded = forwarded_arguments(module,project,scopes,{keys[i-2] for i in declarations})
    edits, covered = [], set()
    for pointer in declarations:
        declaration = pointer-2
        alias = keys[declaration]
        scope = scopes.owners[declaration]
        local = [binding for binding in scopes.names.get(alias,()) if binding.scope==scope]
        if (keys[declaration-1]==',' or len(local)!=1 or local[0].storage!='local' or scope not in scopes.bodies):
            fail(pointer,'Raw ^string[1] aliases require one directly declared local variable')
        first,last = scopes.bodies[scope]
        if ({'with','goto','label','absolute'}.intersection(keys[scope:first])
                or {'with','goto','label'}.intersection(keys[first:last])
                or alias in keys[pointer+6:first] or keys[first+1:first+3]!=[alias,':='] or keys[first+4]!=';'):
            fail(pointer,'Initialize the raw string-pointer alias from a Byte pointer as the first statement')
        source = [binding for binding in scopes.names.get(keys[first+3],()) if binding.scope==scope]
        if len(source)!=1 or source[0].storage!='value-parameter' or keys[source[0].declaration+1:source[0].declaration+4]!=[':','^','byte']:
            fail(first+3,'Raw string-pointer alias source requires a directly declared Byte pointer by value')
        for i in range(first+5,last):
            if keys[i]==alias and i not in forwarded:
                fail(i,'Raw string-pointer alias may only be forwarded to a directly imported Byte pointer parameter by value')
        edits.append((tokens[pointer].start,tokens[pointer].end,'System.PByte'))
        edits.extend((token.start,token.end,'') for token in tokens[pointer+1:pointer+5])
        covered.add(tokens[pointer+1].start)
    return edits,covered

"""Bounded named record fields and typed, side-effect-free dotted accesses.

No WITH, pointers, record arrays, anonymous records or value parameters
are inferred. Unresolved string field names stay guarded by the string adapter.
"""
from .capacities import CapacityConstants


def parameter_regions(tokens):
    keys=[t.text.lower() for t in tokens]
    regions=[]
    for i,key in enumerate(keys):
        if key not in ('procedure','function','operator') or i+2>=len(keys) or keys[i+2]!='(': continue
        depth,first=1,i+3
        for j in range(first,len(keys)):
            if keys[j]=='(': depth+=1
            if keys[j]==')': depth-=1
            if depth==0 or (depth==1 and keys[j]==';'):
                regions.append((first,j,keys[first]=='var'))
                first=j+1
            if depth==0: break
    return regions


def field_spans(tokens,start,end):
    """Field/type spans in a named record, including bounded variant branches.

    The compiler validates selector types, labels and ABI. This parser only
    resolves unique field names; it never chooses an active variant at runtime.
    """
    keys=[t.text.lower() for t in tokens]
    spans=[]
    def fields(j,terminator,depth=0):
        if depth>16:raise ValueError('Record variant nesting exceeds adapter bound')
        while j<end and keys[j]!=terminator:
            if keys[j]=='case':return variants(j,terminator,depth)
            names=[]
            while j<end and tokens[j].kind=='id':
                names.append(j);j+=1
                if j>=end or keys[j]!=',':break
                j+=1
            if not names or j>=end or keys[j]!=':':raise ValueError('Field declaration expected')
            first=j+1;j=first;parens=brackets=0
            while j<end:
                key=keys[j]
                if not parens and not brackets and key in (';',terminator):break
                if key=='(':parens+=1
                if key==')':parens-=1
                if key=='[':brackets+=1
                if key==']':brackets-=1
                if parens<0 or brackets<0:raise ValueError('Unbalanced field type')
                j+=1
            if first==j or parens or brackets:raise ValueError('Incomplete field type')
            spans.append((names,first,j))
            if j<end and keys[j]==';':j+=1
        return j
    def variants(j,terminator,depth):
        j+=1
        if j>=end or tokens[j].kind!='id':raise ValueError('Variant selector expected')
        selector=j;j+=1
        if j<end and keys[j]==':':
            first=j+1
            if first+1>=end or tokens[first].kind!='id' or keys[first+1]!='of':raise ValueError('Named selector type expected')
            spans.append(([selector],first,first+1));j=first+1
        if j>=end or keys[j]!='of':raise ValueError('Variant OF expected')
        j+=1;branches=0
        while j<end and keys[j]!=terminator:
            label=j
            while j<end and keys[j]!=':':
                if keys[j] in ('(',')',';','end','case'):raise ValueError('Invalid variant label')
                j+=1
            if j==label or j+1>=end or keys[j+1]!='(':raise ValueError('Variant fields expected')
            j=fields(j+2,')',depth+1)
            if j>=end or keys[j]!=')':raise ValueError('Unclosed variant')
            j+=1;branches+=1
            if j<end and keys[j]==';':j+=1
            elif j<end and keys[j]!=terminator:raise ValueError('Variant separator expected')
        if not branches:raise ValueError('Empty variant part')
        return j
    if fields(start+1,'end')!=end:raise ValueError('Unexpected record terminator')
    return spans


def record_definitions(tokens, aliases, char_aliases=()):
    from .chararrays import char_arrays
    keys=[t.text.lower() for t in tokens]
    constants=CapacityConstants(tokens)
    char_positions=char_arrays(tokens)
    result=[]
    for start,key in enumerate(keys):
        if key!='record' or start<2:continue
        packed=keys[start-1]=='packed'
        equals=start-2 if packed else start-1
        if equals<1 or keys[equals]!='=' or tokens[equals-1].kind!='id':continue
        depth,end=1,start+1
        while end<len(keys):
            if keys[end]=='record': depth+=1
            if keys[end]=='end': depth-=1
            if depth==0: break
            end+=1
        fields,edits={},[]
        valid=end<len(keys)
        try:spans=field_spans(tokens,start,end) if valid else []
        except ValueError:valid=False;spans=[]
        for indices,first,stop in spans:
            names=[keys[i] for i in indices]
            type_keys=keys[first:stop]
            if not type_keys: valid=False;break
            descriptor=None
            if type_keys[0]=='string':
                try: capacity,close=constants.string_capacity(first)
                except ValueError: valid=False;break
                if close!=stop-1: valid=False;break
                descriptor=('string',capacity)
                edits.append((tokens[first].start,tokens[close].end,f'array[0..{capacity}] of System.Byte'))
            elif first in char_positions:
                capacity,close,lower=char_positions[first]
                if capacity is None or close!=stop-1:valid=False;break
                descriptor=('char_array',capacity,lower)
                edits.append((tokens[first].start,tokens[close].end,f'array[{lower}..{lower+capacity}] of System.Byte'))
            elif any(first<c<stop for c in char_positions):
                valid=False;break
            elif len(type_keys)==1 and type_keys[0] in char_aliases:
                spec=char_aliases[type_keys[0]]
                if spec is None:valid=False;break
                descriptor=('char_array',*spec)
            elif len(type_keys)==1 and type_keys[0] in aliases:
                capacity=aliases[type_keys[0]]
                if capacity is None or not 1<=capacity<=65534: valid=False;break
                descriptor=('string',capacity)
            elif any(k in ('record','case','procedure','function','string') or k in aliases for k in type_keys):
                valid=False;break
            elif len(type_keys)==1 and tokens[first].kind=='id':
                descriptor=('named',type_keys[0])
            else: descriptor=('other',tuple(type_keys))
            for name in names:
                if name in fields: valid=False;break
                fields[name]=descriptor
        # Empty string cannot be a Pascal field name. Preserve declaration
        # structure so equal field maps with different packing/overlays/order
        # cannot accidentally unify across modules.
        if valid:fields['']=('layout',packed,tuple(keys[start+1:end]))
        result.append({'name':keys[equals-1],'start':start,'end':end,
                       'packed':packed,
                       'fields':fields if valid else None,'edits':edits if valid else [],
                       'references':set(keys[start+1:end]),
                       'directString':any(k=='string' or k in aliases or k in char_aliases for k in keys[start+1:end]) or any(start<c<end for c in char_positions)})
    return result


def collect_records(token_sets, aliases, initial=(), char_aliases=()):
    definitions=[d for tokens in token_sets for d in record_definitions(tokens,aliases,char_aliases)]
    active=set(dict(initial)) | {d['name'] for d in definitions if d['directString'] or d['packed']}
    while True:
        expanded=active | {d['name'] for d in definitions if d['references'] & active}
        if expanded==active: break
        active=expanded
    records=dict(initial)
    for d in definitions:
        name=d['name']
        if name not in active: continue
        if name in records and records[name]!=d['fields']: records[name]=None
        else: records[name]=d['fields']
    return records


def prepare_records(tokens,path,aliases,external_records=(),char_aliases=(),*,constant_names=()):
    from .frontend import CompatibilityError,Token
    from .strings import declaration_names
    def fail(i,message): raise CompatibilityError(path,tokens[i],'MP016',message)
    records=collect_records([tokens],aliases,external_records,char_aliases)
    if not records: return tokens,[],set(),{},set()
    field_names={name for table in records.values() if table for name,kind in table.items() if kind[0] in ('string','char_array')}
    keys=[t.text.lower() for t in tokens]
    if 'with' in keys: fail(keys.index('with'),'WITH needs scoped record-field resolution and is not supported')
    ignored,edits=set(),[]
    for d in record_definitions(tokens,aliases,char_aliases):
        if d['name'] not in records: continue
        if records[d['name']] is None: fail(d['start'],'String-bearing record type is ambiguous or has an unsupported field layout')
        ignored.update(t.start for t in tokens[d['start']+1:d['end']])
        edits.extend(d['edits'])
    regions=parameter_regions(tokens)
    bindings,other={},set()
    for i,key in enumerate(keys):
        if key!=':' or tokens[i].start in ignored or i+1>=len(keys): continue
        names=declaration_names(tokens,i)
        if not names: continue
        kind=keys[i+1]
        if kind not in records:
            other.update(keys[n] for n in names)
            continue
        if records[kind] is None: fail(i+1,'String-bearing record type is ambiguous or unsupported')
        if len(names)==1 and tokens[names[0]].start in constant_names and keys[i+2:i+3]==['=']:
            continue  # Validated separately; never bind a read-only constant as mutable string storage.
        if i+2>=len(keys) or keys[i+2] not in (';',')'):
            fail(i+1,'Only direct record variable and var-parameter declarations are supported')
        region=next((r for r in regions if r[0]<=i<r[1]),None)
        if region and not region[2]: fail(i+1,'String-bearing record parameters require var')
        if not region:
            section=next((keys[k] for k in range(names[0]-1,-1,-1)
                          if keys[k] in ('var','const','type','begin','implementation','end','procedure','function')),None)
            if section!='var': fail(i+1,'String-bearing records require direct variable declarations')
        for n in names:
            name=keys[n]
            if name in bindings and bindings[name]!=kind: fail(n,'Record variable name has conflicting types across scopes')
            bindings[name]=kind
    for name in bindings.keys() & other:
        fail(keys.index(name),'Record variable name also declares a different type')
    merged,accesses=[],{}
    i=0
    while i<len(tokens):
        root=keys[i]
        if tokens[i].start in ignored or root not in bindings or (i and keys[i-1] in ('.','^')):
            merged.append(tokens[i]);i+=1;continue
        kind=bindings[root]
        j=i
        path_names=[root]
        string_descriptor=None
        while j+2<len(keys) and keys[j+1]=='.' and tokens[j+2].kind=='id':
            field=keys[j+2]
            table=records.get(kind)
            descriptor=table.get(field) if table else None
            if descriptor is None: break
            path_names.append(field);j+=2
            if descriptor[0] in ('string','char_array'): string_descriptor=descriptor;break
            if descriptor[0]!='named' or descriptor[1] not in records: break
            kind=descriptor[1]
        if string_descriptor is None:
            merged.append(tokens[i]);i+=1;continue
        name='.'.join(path_names)
        accesses[name]=string_descriptor
        first,last=tokens[i],tokens[j]
        merged.append(Token('id',name,first.start,last.end,first.line,first.column))
        i=j+1
    return merged,edits,ignored,accesses,field_names

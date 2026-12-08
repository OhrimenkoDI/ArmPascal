"""Verify raw byte traversal through a local pointer to a fixed String type."""
from .const_pointers import enum_declarations
from .ram_scopes import ScalarScopes
from .sbit_calls import argument_spans
from .scoped_aliases import declared_names
from .with_scopes import structured_with_end


def fixed_string_pointer_types(module, aliases, local_aliases, variables, project):
    keys, tokens = module.keys, module.tokens
    uses = [i for i in range(1,len(keys)) if keys[i-1]=='^' and keys[i] in aliases]
    if not uses:
        return set()

    from .frontend import CompatibilityError

    def fail(i, reason):
        raise CompatibilityError(module.path, tokens[i], 'MP016', reason)

    def unsupported(_index, _reason):
        raise ValueError

    if len(uses)!=1:
        fail(uses[0], 'Raw fixed-string traversal requires one local pointer type')
    index, = uses
    source_type = keys[index]
    pointer = index-3
    if pointer<3 or tokens[pointer].kind!='id' or keys[pointer+1:index]!=['=','^'] or keys[index+1:index+2]!=[';']:
        fail(index, 'Raw fixed-string traversal requires a named pointer type')
    pointer_type = keys[pointer]
    declarations = declared_names(module) | enum_declarations(module)

    def module_type(declaration):
        boundary=max((i for i in range(declaration) if keys[i] in ('program','unit','implementation')),default=0)
        section=next((keys[i] for i in range(declaration-1,boundary,-1) if keys[i] in ('type','const','var')),None)
        return (section=='type' and keys[declaration-1] in ('type',';')
                and not {'procedure','function','operator','begin'}.intersection(keys[boundary:declaration]))

    local = local_aliases.get(source_type, ())
    if len(local)!=1:
        fail(index, 'Pointer target requires one direct local String[N] type')
    declaration, end, parent = local[0]
    if (parent is not None or end>=pointer or not module_type(declaration) or not module_type(pointer)
            or {i for i in declarations if keys[i]==source_type}!={declaration}
            or {i for i in declarations if keys[i]==pointer_type}!={pointer}):
        fail(index, 'Pointer target requires one preceding unshadowed module-level String[N] type')
    if module.public(pointer) and (project is None or any(
        other.path!=module.path and pointer_type in other.keys for other in project.modules
    )):
        fail(index, 'Public fixed-string pointer uses must be confined to their declaring module')

    positions = [i for i,key in enumerate(keys) if key==pointer_type and i!=pointer]
    if len(positions)!=1:
        fail(index, 'Fixed-string pointer type requires exactly one local procedure signature')
    signature, = positions
    try:
        scopes = ScalarScopes(module,{p:p for p in (pointer_type,'byte','word','integer')},unsupported)
    except ValueError:
        fail(index, 'Cannot verify the lexical boundaries of the fixed-string pointer procedure')

    routine = scopes.owners[signature]
    if (routine not in scopes.bodies or module.public(routine) or keys[routine-1]!='procedure'
            or keys[routine+1]!='(' or keys[signature-1:signature+3]!=[':',pointer_type,')',';']):
        fail(signature, 'Fixed-string pointers require a private procedure with direct value parameters')
    formals = list(range(routine+2,signature-1,2))
    if (not formals or (signature-routine)%2!=0
            or any(tokens[i].kind!='id' for i in formals)
            or any(keys[i]!=',' for i in range(routine+3,signature-1,2))):
        fail(signature, 'Fixed-string pointers require one direct parameter group')
    by_name = {keys[i]:i for i in formals}
    for name, declaration in by_name.items():
        candidates = [b for b in scopes.names.get(name, ()) if b.scope==routine]
        if (len(candidates)!=1 or candidates[0].declaration!=declaration or candidates[0].kind!=pointer_type
                or candidates[0].storage!='value-parameter'):
            fail(declaration, 'Fixed-string pointer parameters cannot be shadowed')

    first, last = scopes.bodies[routine]
    if any(keys[i] in by_name and i not in formals for i in range(routine+1,first)):
        fail(routine, 'Fixed-string pointer parameters must be used only in the verified loop')
    if {keys[i] for i in declarations}.intersection(('sizeof','byte','integer','word')):
        fail(routine, 'Fixed-string traversal requires the built-in size and integer types')
    counter = keys[first+2]
    capacity = aliases[source_type]
    expected = ['for',counter,':=','0','to','sizeof','(',source_type,')','-','1','do','begin']
    end = last-2 if keys[last-1]==';' else last-1
    if keys[first+1:first+14]!=expected or keys[end]!='end' or end<=first+14:
        fail(first, 'Fixed-string byte traversal requires one complete 0..SizeOf(StringType)-1 loop')
    def binding_at(i):
        try:
            return scopes.resolve(i)
        except ValueError:
            fail(i, 'Fixed-string traversal requires one unambiguous local declaration')

    counter_binding = binding_at(first+2)
    if (counter_binding.scope!=routine or counter_binding.storage!='local'
            or counter_binding.kind not in ('integer','word')
            or counter_binding.kind=='integer' and capacity>32767):
        fail(first+2, 'Fixed-string traversal requires a local counter covering the entire byte range')
    if {'asm','begin','end','case','for','repeat','while','with','goto','label'}.intersection(keys[first+14:end]):
        fail(first+14, 'Fixed-string traversal body must preserve the verified loop bounds')

    reads, writes, indices = set(), set(), set()
    statement_starts = ('begin',';','then','else')
    terminators = (';','end','else')
    for i in range(first+14,end):
        name = keys[i]
        if name not in by_name:
            continue
        if keys[i+1:i+5]!=['^','[',counter,']']:
            fail(i, 'Fixed-string pointers support direct bounded byte indexing only')
        indices.add(i+3)
        if (keys[i-1]==':=' and keys[i-3] in statement_starts
                and keys[i+5] in terminators and tokens[i-2].kind=='id'):
            reads.add(name)
            byte = i-2
        elif (keys[i-1] in statement_starts and keys[i+5]==':='
              and keys[i+7] in terminators and tokens[i+6].kind=='id'):
            writes.add(name)
            byte = i+6
        else:
            fail(i, 'Fixed-string byte access requires one direct assignment to or from a local Byte')
        binding = binding_at(byte)
        if binding.scope!=routine or binding.kind!='byte' or binding.storage!='local':
            fail(byte, 'Fixed-string byte accesses require a local Byte variable')
    if not reads or not writes or reads | writes!=by_name.keys():
        fail(first, 'Fixed-string traversal requires a verified read and write for its parameters')
    for i in range(first+14,end):
        if keys[i]==counter and i not in indices:
            fail(i, 'Fixed-string traversal counter is reserved for its verified byte indices')

    with_spans = [(i,structured_with_end(tokens,keys,i)) for i,k in enumerate(keys) if k=='with']
    if any(stop is None for _,stop in with_spans):
        fail(index, 'Cannot verify fixed-string call arguments in an unstructured WITH module')
    calls = [i for i,key in enumerate(keys) if key==keys[routine] and i!=routine]
    if not calls or {i for i in declarations if keys[i]==keys[routine]}!={routine}:
        fail(routine, 'Fixed-string pointer procedure requires visible direct call sites')
    for i in calls:
        if (keys[i-1] not in (';','begin','then','else','do') or keys[i+1]!='(' or scopes.owners[i]==routine
                or any(start<i<stop for start,stop in with_spans)):
            fail(i, 'Fixed-string pointer procedure requires a direct local call')
        arguments = argument_spans(keys,i+1)
        if len(arguments)!=len(formals):
            fail(i, 'Fixed-string pointer call must supply its complete verified argument list')
        for formal,(start,stop) in zip(formals,arguments):
            storage = variables.get(keys[start+1]) if stop-start==2 and keys[start]=='@' else None
            if (storage is None or storage.capacity!=capacity or storage.character_array
                    or storage.readonly and keys[formal] in writes):
                fail(start, 'Fixed-string pointer call requires an address of matching fixed string storage')
    return {index}

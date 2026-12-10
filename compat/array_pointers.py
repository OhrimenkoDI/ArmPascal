"""Named byte-array pointers and statically addressed STM32H743 D2 views."""

from .callback_project import Module
from .capacities import CapacityConstants
from .ram_scopes import ScalarScopes
from .ram_sections import REGIONS
from .sbit_bindings import public_names


def lower_array_pointers(tokens, path, target=None, project=None):
    from .frontend import CompatibilityError

    keys=[token.text.casefold() for token in tokens]
    raw_arrays=[i for i in range(3,len(keys)-5)
                if keys[i-2:i+2]==[':','^','array','[']]
    if not raw_arrays:
        return [],{},set()

    def fail(i,message):
        raise CompatibilityError(path,tokens[i],'MP019',message)

    candidates=[]
    for i in raw_arrays:
        end=next((j for j in range(i+2,len(keys)) if keys[j] in (']',';')),None)
        if end is not None and keys[end:end+3]==[']','of','byte']:
            candidates.append((i,end))
    if not candidates:
        return [],{},set()

    module=Module(tokens,path)
    scopes=ScalarScopes(module,{},fail)
    dependencies={name for name,_ in module.imports}
    if 'byte' in scopes.names or any(
        owner.is_unit and owner.name in dependencies and 'byte' in public_names(owner)
        for owner in getattr(project,'modules',())
    ):
        fail(candidates[0][0],'Byte-array pointers require an unshadowed Byte type')
    constants=CapacityConstants(tokens)
    edits, types, consumed, array_bindings=[],{},set(),{}
    for i,end in candidates:
        declaration=i-3
        name=keys[declaration]
        binding=scopes.names.get(name,())
        if (len(binding)!=1 or binding[0].declaration!=declaration or binding[0].storage!='module'
                or keys[declaration-1] not in ('var',';') or keys[end+3:end+4]!=[';']):
            fail(i,'A byte-array pointer needs one directly declared module-level variable')
        try:
            count,_=constants.string_capacity(i)
        except ValueError as exc:
            fail(i,str(exc))
        alias=f'__APCArray_byte_{count}'
        pointer=alias+'_Ptr'
        types[alias]=f'{alias} = array[0..{count-1}] of System.Byte;'
        types[pointer]=f'{pointer} = ^{alias};'
        edits.append((tokens[i-1].start,tokens[i-1].end,pointer))
        edits.extend((tok.start,tok.end,'') for tok in tokens[i:end+3])
        consumed.add(tokens[i].start)
        array_bindings[declaration]=(pointer,count)

    d2_target,start,size=REGIONS['d2']
    if (target or '').upper()!=d2_target:
        return edits,types,consumed

    for i in range(1,len(keys)-3):
        if (keys[i-1] not in ('begin',';','then','else','do','repeat')
                or keys[i+1]!=':=' or keys[i+3] not in (';','end','else')):
            continue
        name=keys[i]
        scope=scopes.owners[i]
        bindings=scopes.names.get(name,())
        local=[entry for entry in bindings if scope and entry.scope==scope]
        visible=local or [entry for entry in bindings if entry.scope==0]
        if len(visible)!=1 or visible[0].declaration>=i:
            continue
        declaration=visible[0].declaration
        binding=array_bindings.get(declaration)
        if binding is None and keys[declaration+1:declaration+5]==[':','^','byte',';']:
            binding=('System.PByte',1)
        if binding is None:
            continue
        try:
            address=constant_address(constants,i+2)
        except ValueError:
            continue
        pointer,count=binding
        if address==0:
            replacement = 'nil'
        elif start<=address and address+count<=start+size:
            replacement = pointer+'($'+format(address,'08X')+')'
        else:
            fail(i+2,'Numeric DMA pointer does not fit the STM32H743 D2 SRAM range')
        value=tokens[i+2]
        edits.append((value.start,value.end,replacement))
    return edits,types,consumed


def constant_address(constants, index, remaining=32):
    if remaining==0:
        raise ValueError('Too many address aliases')
    token=constants.tokens[index]
    if token.kind=='id' and token.text.casefold() not in constants.shadowed:
        definitions=constants.definitions.get(token.text.casefold(),())
        if len(definitions)==1 and definitions[0][0]<index and definitions[0][1] is not None:
            first,end=definitions[0][1]
            if end==first+1:
                return constant_address(constants,first,remaining-1)
    if token.kind not in ('number','hex'):
        raise ValueError('Expected a literal address or alias')
    text=token.text.casefold()
    return int(text[1:],16) if text.startswith('$') else int(text,16 if text.startswith('0x') else 10)

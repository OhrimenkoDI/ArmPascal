"""Bounded scalar array capacities and fixed VAR array parameters."""
from .capacities import CapacityConstants
from .records import parameter_regions

SCALARS={'byte':'System.Byte','word':'System.Word',
         'dword':'System.LongWord','integer':'System.SmallInt'}


def imported_array_count(tokens,path,project,index):
    """Resolve one visible public integer literal used as a scalar array count."""
    if project is None:return None
    from .callback_project import Module
    from .const_pointers import enum_declarations
    from .record_constants import RANGES
    from .scoped_aliases import declared_names

    module=Module(tokens,path)
    name=module.keys[index]
    if any(module.keys[i]==name for i in declared_names(module)|enum_declarations(module)):
        return None
    imports={dependency for dependency,position in module.imports
             if not module.public(index) or module.public(position)}
    visible=[]
    for dependency in sorted(imports):
        owners=[m for m in project.modules if m.is_unit and m.name==dependency]
        if len(owners)!=1:return None
        owner,=owners
        names={i for i in declared_names(owner)|enum_declarations(owner) if owner.public(i)}
        visible.extend((owner,i,names) for i in names if owner.keys[i]==name)
    if len(visible)!=1:return None
    owner,declaration,names=visible[0]
    keys=owner.keys
    constants=CapacityConstants(owner.tokens)
    if (declaration not in constants.constant_names
            or {'procedure','function','operator','begin'}.intersection(keys[:declaration])
            or keys[declaration+1:declaration+2]!=[':']
            or keys[declaration+3:declaration+4]!=['=']
            or keys[declaration+5:declaration+6]!=[';']):
        return None
    kind=keys[declaration+2]
    if kind=='char' or kind not in RANGES or any(keys[i]==kind for i in names):
        return None
    value=owner.tokens[declaration+4]
    if value.kind not in ('number','hex'):return None
    count=constants.expression(declaration+4,declaration+5)
    if not 1<=count<=RANGES[kind][1]:return None
    return count


def lower_arrays(tokens,path,project=None,covered=()):
    from .frontend import CompatibilityError
    keys=[t.text.lower() for t in tokens]
    constants=CapacityConstants(tokens)
    regions=parameter_regions(tokens)
    edits=[];types={}
    def fail(i,message):raise CompatibilityError(path,tokens[i],'MP019',message)
    for i,key in enumerate(keys):
        if key!='array' or i+1>=len(keys) or keys[i+1]!='[' or tokens[i].start in covered:continue
        close=next((j for j in range(i+2,len(keys)) if keys[j] in (']',';')),None)
        if close is None or keys[close]!=']' or keys[close+1:close+2]!=['of']:continue
        if close+2>=len(keys) or keys[close+2] not in SCALARS:continue
        base=keys[close+2]
        region=next((r for r in regions if r[0]<=i<r[1]),None)
        ranged='..' in keys[i+2:close]
        if ranged and region is None:continue
        if i==0 or keys[i-1] not in (':','='):
            fail(i,'Scalar capacity arrays require a direct declaration; nested shorthand arrays are unverified')
        if any(keys[j] in ('function','procedure') and keys[j+1]=='(' for j in range(i)):
            fail(i,'Scalar capacity arrays after procedural type declarations require callback ABI verification')
        if any(keys[j]==base and keys[j+1]=='=' and keys[j-1] in ('type',';') for j in range(1,len(keys)-1)):
            fail(i,'Scalar array element type is shadowed')
        try:
            if ranged:
                dots=keys.index('..',i+2,close)
                if constants.expression(i+2,dots)!=0:raise ValueError('Fixed array parameters require zero lower bound')
                count=constants.expression(dots+1,close)+1
                if count>65534:raise ValueError('Array capacity exceeds 65534')
            else:
                try:
                    count,_=constants.string_capacity(i)
                except ValueError:
                    count=(imported_array_count(tokens,path,project,i+2)
                           if close==i+3 and tokens[i+2].kind=='id' else None)
                    if count is None:raise
        except ValueError as exc:fail(i,str(exc))
        if region:
            if not region[2]:fail(i,'Fixed scalar array parameters require VAR; value/const ABI is unverified')
            if close+3>=len(keys) or keys[close+3] not in (';',')'):
                fail(i,'Fixed array parameter requires a direct scalar element type')
            name=f'__APCArray_{base}_{count}'
            types[name]=f'{name} = array[0..{count-1}] of {SCALARS[base]};'
            edits.append((tokens[i].start,tokens[i].end,name))
            edits.extend((t.start,t.end,'') for t in tokens[i+1:close+3])
        else:
            # Only replace the bound; comments and element spelling are preserved.
            edits.append((tokens[i+2].start,tokens[i+2].end,f'0..{count-1}'))
            edits.extend((t.start,t.end,'') for t in tokens[i+3:close])
    return edits,types

"""Preserve the measured evaluation order of GOZ-G2T Step6Hidro calls."""

from .const_pointers import enum_declarations
from .ram_scopes import ScalarScopes
from .record_members import has_storage_modifier
from .scoped_aliases import declared_names
from .sbit_calls import argument_spans, procedure_header


SIGNATURE = ('(',None,':','dword',';',None,',',None,':','word',';',None,',',None,',',None,':','boolean',')',';')
PREFIX = 'APCStep6'
TEMPS = tuple(PREFIX+suffix for suffix in ('Step','Level','Speed','Front','Back','Dub','Window'))
DUB_WITH_WINDOW = 'bodub or ( fieldwindow . fieldwintype = tpwing2tpos )'.split()
CALLS = ((11,DUB_WITH_WINDOW),(11,['true']),(131,['bodub']),(131,['true']),(329,['true']))


def lower_calls(module, imports, bindings, record_operand, scalar_operand, scoped_reference):
    if module.name!='umaincycle' or not module.is_unit:
        return [], set()
    keys, tokens = module.keys, module.tokens
    header_names = [i for i in declared_names(module) if keys[i]=='step6hidro']
    if (len(header_names)!=2 or sum(module.public(i) for i in header_names)!=1
            or not all(procedure_header(module,i,SIGNATURE) for i in header_names)):
        return [], set()
    reserved = {name.casefold() for name in TEMPS} | {'system','step6hidro'}
    if any(keys[i] in reserved for i in declared_names(module) | enum_declarations(module) if i not in header_names):
        return [], set()
    if any(reserved.intersection(names) for _,_,names in imports.values()):
        return [], set()
    for name,bit in (('bofront',2),('boback',3),('bodub',4)):
        binding=bindings.get(name)
        if (binding is None or binding.public or binding.register!='ALLFLAGS' or binding.bit!=bit
                or binding.ram_width!=32 or binding.ram_symbol is None or binding.ram_symbol.casefold()!='allflags'):
            return [], set()

    def unsupported(_index,_message):
        raise ValueError

    try:
        scopes=ScalarScopes(module, {'word':'word'}, unsupported)
    except ValueError:
        return [], set()
    starts = [i for i,key in enumerate(keys) if key=='step6hidro' and i not in header_names]
    if len(starts)!=len(CALLS):
        return [], set()
    step,level,speed,front,back,dub,window = TEMPS
    edits = []
    covered = set()
    bodies = set()
    for i,(offset,dub_shape) in zip(starts,CALLS,strict=True):
        if keys[i-1] not in ('begin',';','then','else','do',':') or keys[i+1]!='(':
            return [], set()
        spans = argument_spans(keys,i+1)
        if len(spans)!=6:
            return [], set()
        finish = spans[-1][1]
        if keys[finish+1:finish+2]!=[';'] or scoped_reference(range(i,finish+1)):
            return [], set()
        shapes = [keys[first:last] for first,last in spans]
        if shapes!=[['mainvar','.','statelo','-',str(offset)],['vlevel'],['vspeed'],['bofront'],['boback'],dub_shape]:
            return [], set()
        scope = scopes.owners[i]
        if keys[scope-1:scope+1]!=['procedure','maincycle'] or scope not in scopes.bodies:
            return [], set()
        begin,end = scopes.bodies[scope]
        if not begin<i<end or 'var' not in keys[scope:begin]:
            return [], set()
        bodies.add(begin)
        try:
            for index in (spans[1][0],spans[2][0]):
                binding=scopes.resolve(index)
                if (binding.storage!='module' or binding.kind!='word' or module.public(binding.declaration)
                        or has_storage_modifier(module,binding.declaration)):
                    return [], set()
        except ValueError:
            return [], set()
        state=record_operand(spans[0][0],spans[0][0]+3,'dword')
        if state is None:
            return [], set()
        values = [f'{step}:={state}-{offset}',f'{level}:=vLevel',f'{speed}:=vSpeed',
                  f'{front}:=System.LongBool({bindings["bofront"].read_expression()})',
                  f'{back}:=System.LongBool({bindings["boback"].read_expression()})']
        if dub_shape==DUB_WITH_WINDOW:
            position=spans[-1][0]+3
            field=record_operand(position,position+3,'byte',fixed_dtcm=False)
            constant=scalar_operand(position+4)
            if field is None or constant is None or constant.constant!=9:
                return [], set()
            values.append(f'{window}:=System.LongWord(-System.LongInt(System.Ord({field}=9)))')
            values.append(f'{dub}:=System.LongBool({window} or {bindings["bodub"].read_expression()})')
        elif dub_shape==['bodub']:
            values.append(f'{dub}:=System.LongBool({bindings["bodub"].read_expression()})')
        else:
            values.append(f'{dub}:=System.LongBool($FFFFFFFF)')
        values.append(f'Step6Hidro({step},{level},{speed},{front},{back},{dub})')
        edits.append((tokens[i].start,tokens[finish].end,'begin '+'; '.join(values)+'; end'))
        covered.update(range(i,finish+1))
    if len(bodies)!=1:
        return [], set()
    begin, = bodies
    declarations = (f'{step},{window}:System.LongWord; {level},{speed}:System.Word; '
                    f'{front},{back},{dub}:System.LongBool; ')
    edits.append((tokens[begin].start,tokens[begin].start,declarations))
    return edits,covered

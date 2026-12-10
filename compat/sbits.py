"""Bounded sbit expression lowering with an explicit target and local bindings.

Scalar assignments, IF/WHILE/UNTIL comparisons, simple RAM-alias IF predicates
and verified Boolean procedure arguments are lowered. Other uses fail closed, including VAR/addressing/loop counters.
"""
from dataclasses import dataclass, replace
import re
from .sbit_bindings import bind_imported_sbits, bind_local_sbits, named_with_scopes, public_names
from .callback_project import Module
from .scoped_aliases import declared_names
from .strings import declaration_names


@dataclass
class Expr:
    code: str
    kind: str
    bits: bool = False
    constant: int | None = None
    origin: str | None = None
    canonical: bool = False
    ordinary_i16: bool = False


def imported_scalar(owner, name, project, scalar_type, *, fixed_target=None):
    from .const_pointers import enum_declarations
    from .ram_scopes import ScalarScopes
    from .record_members import public_ordinary_storage

    def unsupported(_index, _message):
        raise ValueError

    try:
        scopes = ScalarScopes(owner, {scalar_type:scalar_type}, unsupported)
    except ValueError:
        return None
    candidates = scopes.names.get(name, ())
    if len(candidates)!=1:
        return None
    binding, = candidates
    index = binding.declaration
    if binding.kind!=scalar_type:
        return None
    if not public_ordinary_storage(owner,binding):
        if fixed_target!='STM32F767ZI' or scalar_type!='integer' or binding.scope or not owner.public(index):
            return None
        from .absolute_ram import bind_absolute_ram
        from .frontend import CompatibilityError

        try:
            fixed,_,covered,_=bind_absolute_ram(owner.tokens,owner.path,fixed_target)
        except CompatibilityError:
            return None
        if (owner.keys[index+1:index+5]!=[':','integer',';','absolute']
                or owner.tokens[index+4].start not in covered
                or fixed.get(name.upper(),(None,None))[1]!=16):
            return None
    protected = {name, scalar_type, 'system'}
    if {scalar_type, 'system'} & scopes.names.keys() or protected & {owner.keys[j] for j in enum_declarations(owner)}:
        return None
    for dependency, _ in owner.imports:
        sources = [unit for unit in project.modules if unit.is_unit and unit.name==dependency]
        if len(sources)!=1 or {scalar_type, 'system'} & public_names(sources[0]):
            return None
    return f'{owner.tokens[1].text}.{owner.tokens[index].text}'


def public_integer_literal(owner, name, *, field_selector=False, case_labels=()):
    from .capacities import CapacityConstants
    from .const_pointers import enum_declarations

    declarations = [i for i in declared_names(owner) | enum_declarations(owner)
                    if owner.keys[i] == name and i not in case_labels]
    if len(declarations) != 1 or not owner.public(declarations[0]):
        return None
    index, = declarations
    constants = CapacityConstants(owner.tokens)
    if constants.definitions.get(name) != [(index, (index+2,index+3))]:
        return None
    if name in constants.shadowed:
        # CapacityConstants conservatively records CASE labels and equality
        # operands as declarations. Only callers which proved the shape may
        # exclude those occurrences.
        equalities = [j for j in range(len(owner.keys)-1)
                      if owner.keys[j:j+2]==[name,'='] and j!=index]
        indexed = field_selector and all(j>=4 and owner.keys[j-4:j-2]==[']','.']
                                         and owner.keys[j-1]=='.' for j in equalities)
        labelled = not equalities and any(owner.keys[j]==name for j in case_labels)
        if not (indexed or labelled):
            return None
    token = owner.tokens[index+2]
    if token.kind not in ('number','hex'):
        return None
    text = token.text.casefold()
    try:
        number = int(text.removeprefix('$'),16 if token.kind=='hex' else 10)
    except ValueError:
        return None
    return number if 0<=number<=0xffffffff else None


def lower_sbits(tokens,path,target,project=None,record_members=(),*,absolute_ram_starts=(),direct_adxl_gpio=False,
                shuttle_fixed_sbits=False, approved_with=None, goz_shuttle_track_stop=False, timer_starts=(),
                g2t_ethernet_driver=False, goz_g2t_manual=False, fixed_bit_record=None, peripheral_registers=None,
                implicit_peripheral_bits=None):
    from .frontend import CompatibilityError
    if target is None:return [],set(),False,False,False
    local_bindings=bind_local_sbits(tokens,path,target,project,approved_with=approved_with,
                                  peripheral_registers=peripheral_registers)
    if direct_adxl_gpio:
        from .adxl_gpio_f401 import bind_direct
        local_bindings = bind_direct(local_bindings, target)
    keys=[t.text.lower() for t in tokens];module=Module(tokens,path)
    imported = bind_imported_sbits(module, target, project, local_bindings,
                                  shuttle_fixed_sbits=shuttle_fixed_sbits,approved_with=approved_with,
                                  g2t_ethernet_driver=g2t_ethernet_driver,
                                  peripheral_registers=peripheral_registers)
    from .sbit_bindings import bind_h7_gpio_inputs
    bindings = {name: binding for name, binding in (implicit_peripheral_bits or {}).items() if name in keys}
    bindings.update(local_bindings)
    bindings.update(imported)
    bindings.update(bind_h7_gpio_inputs(module,target,project,bindings,approved_with))
    removed={i for b in local_bindings.values() for i in range(b.declaration_start,b.declaration_end+1)}
    allowed={tokens[i].start for i in removed};covered=set(removed);edits=[]
    def fail(i,message):raise CompatibilityError(path,tokens[i],'MP022',message)
    candidates = []
    from .record_members import public_scalar_array_field
    array_fields = {}
    named_fields = set()
    named_shapes = []

    def array_layout(owner, root_name, field_name):
        key = owner.path, root_name, field_name
        if key not in array_fields:
            array_fields[key] = public_scalar_array_field(owner, root_name, field_name, 'word', project)
        return array_fields[key]

    assembly_end = 0
    for i in range(len(keys)-2):
        if i < assembly_end:
            continue
        if keys[i] == 'asm':
            # Instruction suffixes such as VLDR.32 do not denote Pascal bits.
            assembly_end = next((j+1 for j in range(i+1,len(keys)) if keys[j] == 'end'),len(keys))
            continue
        if (i not in removed and keys[i+1]=='.' and re.fullmatch(r'b?[0-9]+',keys[i+2])
                and tokens[i+2].start not in record_members):
            candidates.append(i)
        if (target == 'STM32F767ZI' and i >= 5 and keys[i-4] == '['
                and tokens[i-5].kind == tokens[i].kind == tokens[i+2].kind == 'id'
                and keys[i-2:i] == [']', '.'] and keys[i+1] == '.'):
            named_shapes.append(i)
    if named_shapes:
        owners = [(module, 0, public_names(module))]
        for dependency, position in module.imports:
            visible = [unit for unit in project.modules if unit.is_unit and unit.name == dependency] if project else []
            if len(visible) != 1:
                continue
            owner, = visible
            available = module.boundary if module.is_unit and not module.public(position) else 0
            owners.append((owner, available, public_names(owner)))
        # A normal nested record field remains outside bit lowering.
        for i in named_shapes:
            root = i - 5
            if any(start <= root and keys[root] in names and array_layout(owner, keys[root], keys[i])
                   for owner, start, names in owners):
                named_fields.add(i)
        candidates = sorted(set(candidates) | named_fields)
    from .device_memory import (F767_TIMER_COUNTER_ENABLE, F767_TIMER_TARGET,
                                timer_counter_enable_read, timer_counter_enable_write, timer_counter_selectors)
    timer_reads={i:timer_counter_enable_read(key) for i,key in enumerate(keys)
                 if target==F767_TIMER_TARGET and key in F767_TIMER_COUNTER_ENABLE and tokens[i].start not in timer_starts}
    timer_selectors=timer_counter_selectors(tokens) if target==F767_TIMER_TARGET else {}
    fixed_condition_sources = [source for source in getattr(project,'modules',())
                               if fixed_bit_record and source.path == fixed_bit_record[0]]
    fixed_names = set().union(*(public_names(source) for source in fixed_condition_sources))
    fixed_condition_possible = any(
        key == 'if' and (keys[i+1] in fixed_names or (keys[i+1] == '(' and keys[i+2] in fixed_names))
        for i,key in enumerate(keys[:-2])
    )
    if not (bindings or candidates or timer_reads or timer_selectors or goz_shuttle_track_stop or fixed_condition_possible):
        return [],set(),False,False,False
    def scoped_reference(positions):
        if any(k in ('class','object','label') for k in keys):
            return True
        if 'with' not in keys:
            return False
        if approved_with is None:
            return True
        scopes = named_with_scopes(module,approved_with)
        return scopes is None or any(start<=i<=end for i in positions for start,end in scopes)

    if candidates and scoped_reference(candidates):
        fail(candidates[0],'RAM bits in WITH/object/class/label scopes require a full scope checker')
    types={'byte':'u8','word':'u16','dword':'u32','longword':'u32','boolean':'bool','integer':'i16','longint':'i32'}
    declarations=declared_names(module);variables={}
    if module.name=='system':fail(1,'System namespace cannot be shadowed in a sbit module')
    for i in declarations:
        if keys[i] in types or keys[i]=='system':fail(i,'Scalar base type or System namespace is shadowed in a sbit expression module')
    for i,key in enumerate(keys[:-2]):
        if key!=':':continue
        names=declaration_names(tokens,i)
        kind=types.get(keys[i+1]) if keys[i+2] in (';',')') else None
        for n in names:variables.setdefault(keys[n],[]).append((n,kind))
    imports={}
    for dep,pos in module.imports:
        owners=[m for m in getattr(project,'modules',[]) if m.is_unit and m.name==dep]
        if len(owners)!=1:fail(pos,'Bit expressions require a unique source for each direct USES unit')
        owner=owners[0]
        if any(owner.public(i) and owner.keys[i] in types for i in declared_names(owner)):
            fail(pos,'Imported scalar type shadows a sbit expression base type')
        available=module.boundary if module.is_unit and not module.public(pos) else 0
        imports[dep]=(owner,min(available,imports.get(dep,(None,available,None))[1]),public_names(owner))
    if timer_selectors:
        from .const_pointers import enum_declarations
        protected={keys[i] for i in timer_selectors} | {'apcdevicememory'}
        first=next(iter(timer_selectors))
        if (module.name in protected or any(keys[i] in protected for i in declarations | enum_declarations(module))
                or any(protected.intersection(names) for _,_,names in imports.values())):
            fail(first,'F767 TIMx_CR1.CEN or its device-memory unit conflicts with a declaration')
        if any(i and keys[i-1] in ('.','@','^') for i in timer_selectors):
            fail(first,'F767 TIMx_CR1.CEN requires a direct unqualified register')
        with_scopes=named_with_scopes(module,approved_with)
        if (with_scopes is None or any(k in ('class','object','label') for k in keys)
                or any(start<=i<=end for i in timer_selectors for start,end in with_scopes)):
            fail(first,'F767 TIMx_CR1.CEN requires a direct scope outside WITH/class/object/label')
        for i,name in timer_selectors.items():
            if keys[i+3:i+4]!=[':=']:
                continue
            if (not i or keys[i-1] not in (';','begin','then','else','do','repeat',':')
                    or keys[i+4:i+5] not in (['0'],['1']) or keys[i+5:i+6] not in ([';'],['end'],['else'])):
                fail(i,'F767 TIMx_CR1.CEN writes require a direct statement with literal 0 or 1')
            code=timer_counter_enable_write(name,keys[i+4])
            edits.append((tokens[i].start,tokens[i+4].end,code))
            covered.update(range(i,i+5))
    if timer_reads:
        from .const_pointers import enum_declarations
        protected=set(F767_TIMER_COUNTER_ENABLE) | {'apcdevicememory'}
        first=next(iter(timer_reads))
        if (module.name in protected or any(keys[i] in protected for i in declarations | enum_declarations(module))
                or any(protected.intersection(names) for _,_,names in imports.values())):
            fail(first,'F767 counter-enable source or device-memory unit conflicts with a declaration')
        if scoped_reference(timer_reads):
            fail(first,'F767 counter-enable reads require a direct sbit assignment scope')
        for i in timer_reads:
            destination=bindings.get(keys[i-2]) if i>=2 else None
            if (destination is None or destination.ram_width!=32 or keys[i-1]!=':='
                    or keys[i+1:i+2] not in ([';'], ['end'], ['else'])):
                fail(i,'F767 counter-enable bits are read-only sources for direct 32-bit RAM sbit assignments')
    from .ram_scopes import ScalarScopes
    scopes=ScalarScopes(module,types,fail) if candidates else None
    def scalar(i):
        if scopes is not None:return scopes.resolve(i).kind
        name=keys[i];items=variables.get(name,[])
        if (not items or any(kind is None for _,kind in items)
                or len({kind for _,kind in items})!=1
                or {n for n,_ in items}!={n for n in declarations if keys[n]==name}
                or i<min(n for n,_ in items)):
            fail(i,'sbit expression requires an unambiguous directly declared scalar with a supported explicit storage type')
        return items[0][1]
    ram={}
    qualified={}
    member_assignments = {}
    nested_assignments = set()
    member_reads = {}
    nested_reads = set()
    bit_constants = {}

    def indexed_word_target(field_index):
        root = field_index - 5
        named = field_index in named_fields
        if (target != 'STM32F767ZI' or root < 1 or module.public(root)
                or tokens[root].kind != 'id' or keys[root + 1] != '['
                or keys[root - 1] in ('.', '@', '^')
                or keys[root + 3:field_index] != [']', '.']
                or not re.fullmatch(r'[0-9]{1,10}', keys[root + 2])
                or (not named and (not re.fullmatch(r'[0-9]{1,10}', keys[field_index + 2])
                                   or keys[field_index + 3:field_index + 4] != [':=']))):
            return None
        name, selector = keys[root], keys[field_index + 2]
        visible = [owner for owner, start, names in imports.values() if start <= root and name in names]
        if named and name in public_names(module):
            visible.append(module)
        if len(visible) != 1:
            return None
        owner, = visible
        from .const_pointers import enum_declarations
        support = {'system', 'word', 'apcrambits', 'apcreadrambit', 'apcwriterambit'}
        protected = support | {name, owner.name}
        if named:
            protected.add(selector)
        local_conflicts = support if owner is module else protected
        imported_conflicts = {owner.name} | ({selector} if named else set())
        if (module.name in local_conflicts or local_conflicts.intersection(scopes.names)
                or any(keys[i] in protected for i in enum_declarations(module))
                or any(support.intersection(names) or (other is not owner
                       and imported_conflicts.intersection(names))
                       for other, start, names in imports.values() if start <= root)):
            return None
        layout = array_layout(owner, name, keys[field_index])
        index = int(keys[root + 2])
        if layout is None or not layout[1] <= index <= layout[2]:
            return None
        if named:
            const_key = owner.path, selector
            if const_key not in bit_constants:
                bit_constants[const_key] = public_integer_literal(owner, selector, field_selector=True)
            bit = bit_constants[const_key]
            if bit is None:
                fail(field_index + 2, 'Named Word bit requires one public integer literal in the array owner')
        else:
            bit = int(selector)
        if bit >= 16:
            fail(field_index + 2, 'RAM bit index exceeds the declared Word field width')
        prefix = '' if owner is module else owner.tokens[1].text + '.'
        value = f'{prefix}{layout[0]}[{index}].{tokens[field_index].text}'
        return root, (value, 16, bit)

    def nested_dword_target(field):
        selector = keys[field + 2]
        if not re.fullmatch(r'b?[0-9]{1,10}', selector):
            return None
        root = field
        while root >= 2 and keys[root - 1] == '.' and tokens[root - 2].kind == 'id':
            root -= 2
        if root == field or not root or keys[root - 1] in ('.', '@', '^') or module.public(root):
            return None
        name = keys[root]
        visible = [owner for owner, start, names in imports.values() if start <= root and name in names]
        from .const_pointers import enum_declarations
        from .record_members import ordinary_record_members, public_record_field

        support = {'system', 'dword', 'apcrambits', 'apcreadrambit', 'apcwriterambit'}
        members = tuple(tokens[i].text for i in range(root + 2, field + 1, 2))
        assignment = keys[field+3:field+4] == [':=']
        if not visible:
            if not assignment or support.intersection(scopes.names):
                return None
            if any(start <= root and support.intersection(names) for _, start, names in imports.values()):
                return None
            if ordinary_record_members(module, root, members, 'dword', local_storage=True) != ('named','dword'):
                return None
            value = '.'.join((tokens[root].text, *members))
        elif len(visible)==1:
            owner, = visible
            protected = support | {name, owner.name}
            if (module.name in protected or protected.intersection(scopes.names)
                    or any(keys[i] in protected for i in enum_declarations(module))
                    or any(support.intersection(names) or (other is not owner and owner.name in names)
                           for other, start, names in imports.values() if start <= root)):
                return None
            layout = fixed_bit_record[1] if fixed_bit_record and owner.path == fixed_bit_record[0] else None
            if not assignment and (target!='STM32F767ZI' or layout is None or selector.startswith('b')):
                return None
            value = public_record_field(owner, name, members, 'dword', project, fixed_dtcm=layout is not None,
                                        dtcm_layout=layout)
            if value is None:
                return None
        else:
            return None
        bit = int(selector.lstrip('b'))
        if bit >= 32:
            fail(field + 2, 'RAM bit index exceeds the declared DWord field width')
        return root, (value, 32, bit)

    for i in candidates:
        if tokens[i].kind!='id':fail(i,'RAM bit storage must be a directly named stored variable')
        name=keys[i]
        if i and keys[i-1] in ('.','@','^'):
            member = indexed_word_target(i)
            if member is None:
                member = nested_dword_target(i)
                if member is None:
                    fail(i,'Qualified/addressed RAM bit access is not supported')
                if keys[i+3:i+4] == [':=']:
                    nested_assignments.add(i)
                else:
                    nested_reads.add(i)
            root, ram[i] = member
            if keys[i+3:i+4] == [':=']:
                member_assignments[i] = root
            else:
                member_reads[root] = i
            allowed.add(tokens[i+2].start)
            continue
        visible=[owner for owner,start,names in imports.values() if start<=i and name in names]
        protected={name, 'system'} | set(types)
        if name in scopes.names or not visible:
            binding=scopes.resolve(i)
            if visible:
                fail(i,'Imported declaration may shadow RAM bit storage')
            placement = binding.declaration + 4
            if keys[placement:placement+1] == ['absolute'] and tokens[placement].start not in absolute_ram_starts:
                fail(i,'A fixed-address SFR bit requires a peripheral register access rule')
            kind=binding.kind
            if kind not in ('u8','u16','u32','i16','i32'):
                fail(i,'RAM bits require Byte, Word, DWord/LongWord, Integer or LongInt storage')
            storage=tokens[i].text
        else:
            if len(visible)!=1:
                fail(i,'Imported RAM bit storage requires exactly one visible owner')
            if (target!='STM32F767ZI' or module.public(i) or not keys[i+2].isascii()
                    or not keys[i+2].isdecimal() or keys[i+3:i+4]!=[':=']):
                fail(i,'Imported RAM bit storage requires a direct numeric bit assignment on STM32F767ZI')
            owner,=visible
            support={'system','apcrambits','apcreadrambit','apcwriterambit'}
            generated=support | {owner.name}
            protected.update(generated)
            if (module.name in generated or generated.intersection(scopes.names)
                    or any(support.intersection(names) or (owner is not other and owner.name in names)
                           for other,start,names in imports.values() if start<=i)):
                fail(i,'Imported RAM bit owner or generated support name is shadowed by a declaration')
            if name not in qualified:
                qualified[name]=imported_scalar(owner,name,project,'byte')
            storage=qualified[name]
            if storage is None:
                fail(i,'Imported RAM bit storage requires a public ordinary Byte')
            kind='u8'
        for j in range(len(keys)-1):
            if keys[j:j+2]==['=','(']:
                end=next((k for k in range(j+2,len(keys)) if keys[k]==')'),len(keys))
                if protected.intersection(keys[j+2:end]):
                    fail(i,'Enum/aggregate names may shadow RAM bit storage or base types')
        width=int(kind[1:]);bit=int(keys[i+2].lstrip('b'))
        if bit>=width:fail(i+2,'RAM bit index exceeds the declared storage width')
        ram[i]=(storage,width,bit)
        allowed.add(tokens[i+2].start)
    def ram_read(i):
        name,width,bit=ram[i]
        return f'APCReadRAMBit(System.LongWord(@{name}), {width}, {bit})'
    def ram_write(i,value):
        name,width,bit=ram[i]
        return f'APCWriteRAMBit(System.LongWord(@{name}), {width}, {bit}, {value})'
    precedence={'=':1,'<>':1,'<':1,'>':1,'<=':1,'>=':1,
                '+':2,'or':2,'xor':2,'and':3,'shl':3}
    def field_condition(first,last):
        if target!='STM32F767ZI' or last-first!=13:
            return None
        root,field,alias=keys[first+1],keys[first+3],keys[first+9]
        expected=['(',root,'.',field,'>','0',')','and','(',alias,'=','1',')']
        if keys[first:last]!=expected or alias not in bindings or not bindings[alias].ram_width:
            return None
        index=first+1
        if tokens[index].kind!='id' or tokens[first+3].kind!='id':
            return None
        from .const_pointers import enum_declarations
        from .record_members import public_dword_member
        visible=[owner for owner,start,names in imports.values() if start<=index and root in names]
        if len(visible)!=1:
            fail(index,'Eager DWord field condition requires one visible record owner')
        owner,=visible
        protected={root,owner.name,'system','apcrambits','apcreadrambit'}
        if (module.name in protected or any(keys[i] in protected for i in declarations | enum_declarations(module))
                or any((protected-{root,owner.name}).intersection(names) or (other is not owner and owner.name in names)
                       for other,start,names in imports.values() if start<=index)):
            fail(index,'Eager DWord field condition conflicts with a visible declaration')
        value=public_dword_member(owner,root,field,project)
        if value is None:
            fail(index,'Eager field condition requires an ordinary public DWord record field')
        return index,value
    from .const_pointers import enum_declarations
    # The conservative declaration scan also includes identifier lists in
    # CASE branches. A colon followed by BEGIN cannot introduce a type.
    branch_labels={index for colon in range(len(keys)-1) if keys[colon:colon+2]==[':', 'begin']
                   for index in declaration_names(tokens,colon)}
    declared = {keys[j] for j in (declarations - branch_labels) | enum_declarations(module)}
    imported_predicates={}
    predicate_exports={}

    def predicate_names(owner,names):
        if owner.path not in predicate_exports:
            from .record_members import definitions

            records=definitions(owner)
            fields=set()
            exports={owner.name} | {owner.keys[j] for j in enum_declarations(owner) if owner.public(j)}
            for declaration in owner.declarations:
                if owner.public(declaration):
                    destination=fields if any(r['start']<declaration<r['end'] for r in records) else exports
                    destination.add(owner.keys[declaration])
            predicate_exports[owner.path]=names-(fields-exports)
        return predicate_exports[owner.path]

    def predicate_scalar(i):
        name=keys[i]
        if name in declared:
            constant=public_integer_literal(module,name,case_labels=branch_labels)
            if constant is not None:
                return Expr('$'+format(constant,'X'),'literal',constant=constant)
            return None
        visible=[owner for owner,start,names in imports.values()
                 if start<=i and name in names and name in predicate_names(owner,names)]
        if len(visible)!=1:
            return None
        owner,=visible
        if (owner.name in declared or owner.name==module.name
                or any(owner is not other and owner.name in names
                       for other,start,names in imports.values() if start<=i)):
            return None
        cache_key=owner.path,name
        if cache_key not in imported_predicates:
            constant=public_integer_literal(owner,name)
            if goz_g2t_manual and constant is None:
                from .goz_g2t_can_drive import verified_manual_constant

                constant=verified_manual_constant(owner,name)
            if constant is not None:
                imported_predicates[cache_key]=Expr('$'+format(constant,'X'),'literal',constant=constant)
            else:
                imported_predicates[cache_key]=None
                for kind in ('word','dword','byte','longint','integer'):
                    operand=imported_scalar(owner,name,project,kind)
                    if operand is not None:
                        imported_predicates[cache_key]=Expr(operand,types[kind],ordinary_i16=kind=='integer')
                        break
                else:
                    operand=imported_scalar(owner,name,project,'integer',fixed_target=target)
                    if operand is not None:
                        imported_predicates[cache_key]=Expr(operand,'i16')
        return imported_predicates[cache_key]

    def predicate_record_owner(first,kind):
        name=keys[first]
        visible=[owner for owner,start,names in imports.values() if start<=first and name in names]
        if len(visible)!=1:
            return None
        owner,=visible
        reserved={'system',kind}
        protected=reserved | {name,owner.name}
        if (module.name in protected or declared.intersection(protected)
                or any(reserved.intersection(names) or (other is not owner and owner.name in names)
                       for other,start,names in imports.values() if start<=first)):
            return None
        return owner

    def predicate_record_field(first,last,kind,*,fixed_dtcm=True,array_index=None):
        from .record_members import public_record_field

        owner=predicate_record_owner(first,kind)
        if owner is None:
            return None
        members=tuple(tokens[index].text for index in range(first+2,last,2))
        layout = fixed_bit_record[1] if fixed_dtcm and fixed_bit_record and owner.path==fixed_bit_record[0] else None
        return public_record_field(owner,keys[first],members,kind,project,fixed_dtcm=fixed_dtcm,
                                   array_index=array_index,dtcm_layout=layout)

    def predicate_indexed_word(first,last):
        if (first+6>last or keys[first+3:first+5]!=[']','.'] or tokens[first+5].kind!='id'
                or not re.fullmatch(r'[0-9]{1,10}',keys[first+2])):
            return None
        owner=predicate_record_owner(first,'word')
        if owner is None:
            return None
        layout=array_layout(owner,keys[first],keys[first+5])
        index=int(keys[first+2])
        if layout is None or not layout[1]<=index<=layout[2]:
            return None
        return f'{owner.tokens[1].text}.{layout[0]}[{index}].{tokens[first+5].text}'

    def fixed_indexed_word_bit(first, bracket, last):
        if (not fixed_bit_record or bracket+7 > last or keys[bracket+2:bracket+4] != [']','.']
                or keys[bracket+5] != '.' or tokens[bracket+4].kind != 'id'
                or tokens[bracket+6].kind != 'id' or not re.fullmatch(r'[0-9]{1,10}', keys[bracket+1])):
            return None
        owner = predicate_record_owner(first,'word')
        owner_path, layout, _ = fixed_bit_record
        if owner is None or owner.path != owner_path:
            return None
        from .record_members import public_record_field

        members = tuple(tokens[i].text for i in range(first+2,bracket,2)) + (tokens[bracket+4].text,)
        index = int(keys[bracket+1])
        address = public_record_field(owner, keys[first], members, 'word', project, fixed_dtcm=True,
                                      dtcm_layout=layout, indexed_member=(len(members)-2,index))
        if address is None:
            return None
        return named_dtcm_bit(address,bracket+6,16)

    def named_dtcm_bit(address, selector_position, width):
        selector = keys[selector_position]
        visible = [source for source,start,names in imports.values()
                   if start<=selector_position and selector in names and selector in predicate_names(source,names)]
        kind = 'Word' if width==16 else 'DWord'
        if len(visible)!=1 or selector in declared or selector==module.name:
            fail(selector_position,f'Named {kind} bit requires one unshadowed public integer literal')
        enum_owner, = visible
        cache_key = enum_owner.path, selector
        if cache_key not in bit_constants:
            bit_constants[cache_key] = public_integer_literal(enum_owner,selector,field_selector=True)
        bit = bit_constants[cache_key]
        if bit is None or bit >= width:
            fail(selector_position,f'Named {kind} bit must be a public integer literal in 0..{width-1}')
        return Expr(f'APCReadRAMBit(System.LongWord(@{address}), {width}, {bit})','bit',True)

    def fixed_named_dword_operand(first,last):
        if not fixed_bit_record or scoped_reference(range(first,last)):
            return None
        if keys[first]=='(' and keys[last-1]==')':
            first+=1
            last-=1
        if last-first<5 or (last-first)%2==0:
            return None
        if any(tokens[i].kind!='id' for i in range(first,last,2)) or any(
                keys[i]!='.' for i in range(first+1,last,2)):
            return None
        owner = predicate_record_owner(first,'dword')
        owner_path,layout,_ = fixed_bit_record
        if owner is None or owner.path!=owner_path:
            return None
        from .record_members import public_record_field

        members = tuple(tokens[i].text for i in range(first+2,last-1,2))
        address = public_record_field(owner,keys[first],members,'dword',project,
                                      fixed_dtcm=True,dtcm_layout=layout)
        if address is None:
            return None
        return named_dtcm_bit(address,last-1,32)

    def contains_named_dword_bit(first,last):
        if not fixed_bit_record:
            return False
        start = first
        while start < last:
            end = start+1
            if (tokens[start].kind=='id' and keys[start-1] not in ('.','@','^')):
                while end+1 < last and keys[end]=='.' and tokens[end+1].kind=='id':
                    end += 2
                if end-start >= 5 and fixed_named_dword_operand(start,end) is not None:
                    return True
            start = end
        return False

    def fixed_named_dword_bit(first,last,connection):
        if connection is None or connection.ram_width!=32 or connection.address is None:
            return None
        return fixed_named_dword_operand(first,last)

    def boolean_cast_literal(first,last):
        if (first+4>last or keys[first:first+2]!=['boolean','('] or keys[first+3]!=')'
                or keys[first+2] not in ('0','1') or 'boolean' in declared or module.name=='boolean'
                or any('boolean' in names for _,start,names in imports.values() if start<=first)):
            return None
        value=int(keys[first+2])
        return Expr(f'${value}','literal',constant=value)

    def parse(first,last,field_operand=None,*,checked_predicate=False):
        cursor=first
        def atom():
            nonlocal cursor
            if cursor>=last:fail(first,'Incomplete sbit expression')
            i=cursor;key=keys[i];cursor+=1
            if checked_predicate and key=='boolean':
                literal=boolean_cast_literal(i,last)
                if literal is not None:
                    cursor=i+4
                    return literal
            if key=='(':
                value=expression(1)
                if cursor>=last or keys[cursor]!=')':fail(i,'Unbalanced sbit expression')
                cursor+=1;return replace(value,code='('+value.code+')')
            if key=='not':
                value=atom()
                if value.kind=='bit':return Expr('('+value.code+' xor 1)','bit',True,origin=value.origin)
                if value.bits and value.kind=='u8':
                    return Expr('((not System.LongWord('+value.code+')) and 255)','u8',True)
                if value.kind=='bool' and (value.bits or (goz_g2t_manual and value.canonical)):
                    return Expr('(not '+value.code+')','bool',value.bits,canonical=value.canonical)
                fail(i,'NOT supports a sbit, a Byte-cast sbit or a Boolean comparison only')
            if field_operand is not None and i==field_operand[0]:
                cursor+=2;return Expr(field_operand[1],'u32')
            if i in member_reads:
                field = member_reads[i]
                cursor = field + 3
                return Expr(ram_read(field), 'bit', True)
            if i in ram:
                cursor+=2;return Expr(ram_read(i),'bit',True)
            if i in timer_selectors:
                cursor+=2
                return Expr(timer_counter_enable_read(timer_selectors[i]),'bit',True)
            if i in timer_reads:
                return Expr(timer_reads[i],'bit',True)
            if key in bindings:
                try:code=bindings[key].read_expression()
                except ValueError as exc:fail(i,str(exc))
                return Expr(code,'bit',True,origin=key if bindings[key].serial else None)
            if tokens[i].kind in ('number','hex'):
                try:number=int(key[1:],16) if key.startswith('$') else int(key,16 if key.startswith('0x') else 10)
                except ValueError:fail(i,'Invalid integer in sbit expression')
                if not 0<=number<=0xffffffff:fail(i,'sbit integer literal is outside DWord range')
                return Expr('$'+format(number,'X'),'literal',False,number)
            if key in ('byte','word','dword','longword') and cursor<last and keys[cursor]=='(':
                cursor+=1;value=expression(1)
                if cursor>=last or keys[cursor]!=')':fail(i,'Malformed scalar cast in sbit expression')
                cursor+=1
                if value.kind in ('bool','i16','i32','shift16','shift32','acc16','acc32'):fail(i,'Cast of signed/shift/Boolean expression requires separate verification')
                cast={'byte':'Byte','word':'Word','dword':'LongWord','longword':'LongWord'}[key]
                mask={'byte':255,'word':65535,'dword':0xffffffff,'longword':0xffffffff}[key]
                constant=None if value.constant is None else value.constant & mask
                return Expr('System.'+cast+'('+value.code+')',types[key],value.bits,constant)
            if tokens[i].kind=='id':
                if checked_predicate and keys[cursor:cursor+1]==['[']:
                    member=predicate_indexed_word(i,last)
                    if member is None:
                        fail(i,'Indexed sbit predicate requires a public ordinary Word field and a literal index in bounds')
                    cursor=i+6
                    return Expr(member,'u16')
                if checked_predicate and keys[cursor:cursor+1]==['.']:
                    end=cursor
                    while end+1<last and keys[end]=='.' and tokens[end+1].kind=='id':
                        end+=2
                    if end>cursor:
                        if keys[end:end+1]==['[']:
                            named_bit = fixed_indexed_word_bit(i,end,last)
                            if named_bit is not None:
                                cursor=end+7
                                return named_bit
                            array_index=keys[end+1] if end+2<last and keys[end+2]==']' else ''
                            if array_index.isascii() and array_index.isdecimal():
                                if goz_g2t_manual:
                                    member=predicate_record_field(i,end,'integer',fixed_dtcm=False,array_index=int(array_index))
                                    if member is not None:
                                        cursor=end+3
                                        return Expr(member,'i16',ordinary_i16=True)
                                member=predicate_record_field(i,end,'longint',array_index=int(array_index))
                                if member is not None:
                                    cursor=end+3
                                    return Expr(member,'i32')
                        else:
                            named_bit = fixed_named_dword_operand(i,end)
                            if named_bit is not None:
                                cursor=end
                                return named_bit
                            for declared_kind,expression_kind in (('word','u16'),('dword','u32'),('real','single')):
                                member=predicate_record_field(i,end,declared_kind)
                                if member is not None:
                                    cursor=end
                                    return Expr(member,expression_kind)
                            if end==i+3:
                                from .record_members import ordinary_record_byte_field

                                member=(predicate_record_field(i,end,'byte') or
                                        predicate_record_field(i,end,'byte',fixed_dtcm=False))
                                if member is None and ordinary_record_byte_field(module,i,keys[i+2]):
                                    member=f'{tokens[i].text}.{tokens[i+2].text}'
                                if member is not None:
                                    cursor=end
                                    return Expr(member,'u8')
                    fail(i,'sbit predicate needs a verified scalar record field or in-range DTCM LongInt array element')
                imported_value=predicate_scalar(i) if checked_predicate else None
                return imported_value or Expr(tokens[i].text,scalar(i),origin=key)
            fail(i,'Unsupported sbit expression operand')
        def expression(minimum):
            nonlocal cursor
            left=atom()
            while cursor<last and precedence.get(keys[cursor],0)>=minimum:
                i=cursor;op=keys[i];cursor+=1;right=expression(precedence[op]+1)
                if op=='shl':
                    if left.kind not in ('i16','i32') or left.origin is None or right.kind!='literal' or right.constant!=1:
                        fail(i,'Only Integer/LongInt self-accumulator shift by literal 1 is verified')
                    raw='System.Word('+left.code+')' if left.kind=='i16' else left.code
                    left=Expr('(System.LongWord('+raw+') shl 1)','shift'+left.kind[1:],origin=left.origin)
                    continue
                if op=='or' and left.kind in ('shift16','shift32') and right.kind=='bit':
                    cast='SmallInt' if left.kind=='shift16' else 'LongInt'
                    left=Expr('System.'+cast+'('+left.code+' or '+right.code+')','acc'+left.kind[5:],True,origin=left.origin)
                    continue
                if (checked_predicate and left.kind=='i16' and right.kind=='literal'
                        and ((op=='<' and right.constant==0)
                             or (left.ordinary_i16 and 0<=right.constant<=0x7fff
                                 and (op in ('<','>') or (goz_g2t_manual and op in ('=','<>')))))):
                    left=Expr(f'({left.code} {op} {right.constant})','bool',left.bits,canonical=True)
                    continue
                if (checked_predicate and left.kind=='i32' and right.kind=='literal'
                        and right.constant<=0x7fffffff and op in ('=','<>')):
                    left=Expr(f'({left.code} {op} {right.constant})','bool',left.bits,canonical=True)
                    continue
                if left.kind in ('i16','i32','shift16','shift32','acc16','acc32') or right.kind in ('i16','i32','shift16','shift32','acc16','acc32'):
                    fail(i,'Signed sbit operations require self := (self shl 1) or bit')
                if left.kind=='bool' or right.kind=='bool':
                    # Restrict to predicates built by this parser. Raw legacy
                    # Boolean storage may contain noncanonical bit patterns.
                    left_known=left.canonical or (checked_predicate and left.kind in ('bit','bitwise'))
                    right_known=right.canonical or (checked_predicate and right.kind in ('bit','bitwise'))
                    if op not in ('and','or','xor') or not (left_known and right_known):
                        fail(i,'Boolean bit conditions require AND/OR/XOR of explicit comparisons; raw Boolean storage is not verified')
                    # Integer operands force eager evaluation without changing
                    # the surrounding FPC Boolean evaluation directive. ARM
                    # probes verify left-to-right MMIO reads in both profiles.
                    left=Expr('((System.LongWord('+left.code+') '+op+' System.LongWord('+right.code+')) <> 0)',
                              'bool',left.bits or right.bits,canonical=True)
                    continue
                if 'single' in (left.kind,right.kind):
                    if (left.kind!='single' or right.kind!='literal' or right.constant>0x1000000
                            or op not in ('=','<>','<','>','<=','>=')):
                        fail(i,'Real field in sbit predicate requires a comparison with an exact nonnegative integer')
                    left=Expr(f'({left.code} {op} System.Single({right.constant}))','bool',
                              canonical=True)
                    continue
                if op in ('=','<>','<','>','<=','>='):kind='bool'
                elif op=='+':
                    # Preserve only the measured bit+bit operation; no inferred
                    # width/wrap rules for general scalar arithmetic.
                    if left.kind!='bit' or right.kind!='bit':fail(i,'Only bit + bit is verified in sbit expressions')
                    kind='u32'
                else:
                    bitwise_kinds = ('bit', 'bitwise')
                    if left.kind not in bitwise_kinds or right.kind not in bitwise_kinds:
                        fail(i,'Only bitwise operations between bits are verified')
                    kind='bitwise'
                left=Expr('('+left.code+' '+op+' '+right.code+')',kind,left.bits or right.bits,canonical=kind=='bool')
            return left
        value=expression(1)
        if cursor!=last:fail(cursor,'Unsupported call, selector or operator in sbit expression')
        return value
    def end_expression(first):
        stack=[]
        for i in range(first,len(keys)):
            key=keys[i]
            if not stack and key in (';','then','do','end','else','until','to','downto'):return i
            if key in ('(','['):stack.append(key)
            elif key in (')',']'):
                if not stack or stack.pop()!=('(' if key==')' else '['):fail(i,'Unbalanced expression delimiters')
        fail(first,'Unterminated sbit expression')
    def has_bits(first,last):
        return any(j in ram or j in timer_selectors or (keys[j] in bindings and j not in removed)
                   for j in range(first,last))
    result_scopes = None

    def function_result_kind(index):
        nonlocal result_scopes
        if keys[index]!='result' or 'result' in declared:
            return None
        if result_scopes is None:
            result_scopes = scopes if scopes is not None else ScalarScopes(module,types,fail)
        owner = result_scopes.owners[index]
        body = result_scopes.bodies.get(owner)
        if body is None or index<=body[0] or keys[owner-1]!='function':
            return None
        after = owner+1
        if keys[after:after+1]==['(']:
            from .sbit_calls import argument_spans
            if keys[after+1:after+2]==[')']:
                after += 2
            else:
                parameters = argument_spans(keys,after)
                if not parameters:
                    return None
                after = parameters[-1][1]+1
        if keys[after:after+1]==[':'] and keys[after+2:after+3]==[';']:
            return keys[after+1]
        return None

    def validate_lhs(assign, *, direct_bit=False):
        # Side-effect-free stored variable or a directly indexed array only.
        j=assign-1
        if keys[j]==']':
            depth=1;j-=1
            while j>=0 and depth:
                if keys[j]==']':depth+=1
                elif keys[j]=='[':depth-=1
                if depth:j-=1
            if j<1:fail(assign,'Unbalanced assignment target')
            for k in range(j+1,assign-1):
                if keys[k] in ('+','-'):continue
                if tokens[k].kind in ('number','hex'):continue
                if tokens[k].kind=='id' and keys[k] not in bindings and scalar(k) in ('u8','u16','u32'):continue
                fail(k,'sbit read assignment requires a side-effect-free array index')
            j-=1
        if tokens[j].kind!='id' or (j and keys[j-1] not in (';','begin','then','else','do','repeat',':')):
            fail(j,'sbit read target must be a direct stored variable or indexed array')
        if keys[j] not in {keys[n] for n in declarations}:
            kind = function_result_kind(j)
            if kind=='boolean':
                return j
            if (kind=='byte' and direct_bit and module.name!='byte' and 'byte' not in declared
                    and not any(start<=j and 'byte' in names for _,start,names in imports.values())):
                return j
            fail(j,'sbit result storage must be declared in this module')
        return j
    def gpio_comparison(first,last,connection):
        if connection is None or not connection.imported_gpio_alias:
            return None
        if last-first==7 and keys[first]=='(' and keys[last-1]==')':
            first+=1
            last-=1
        if (last-first!=5 or keys[first+1]!='.' or keys[first+3]!='='
                or tokens[first].kind!='id' or tokens[first+2].kind!='id'):
            return None
        if connection.gpio_byte_comparison is not None:
            operand, expected = connection.gpio_byte_comparison
            return Expr(f'System.Ord({operand}.{tokens[first+2].text} = {expected})','bit',True)
        constant = keys[first+4]
        if constant not in ('0','1'):
            from .capacities import CapacityConstants
            constants = CapacityConstants(tokens)
            if (tokens[first+4].kind!='id' or any(constant in names for _,_,names in imports.values())):
                return None
            try:
                expected = constants.name_value(constant,(),first+4)
            except ValueError:
                return None
            if expected not in (0,1):
                return None
        root, field = keys[first],keys[first+2]
        if any({root,'system'}.intersection(names) for _,_,names in imports.values()):
            return None
        from .record_members import ordinary_record_byte_field
        if not ordinary_record_byte_field(module,first,field):
            return None
        return Expr(f'System.Ord({tokens[first].text}.{tokens[first+2].text} = {tokens[first+4].text})','bit',True)

    def fixed_ram_word_comparison(first,last,connection):
        if (target!='STM32F767ZI' or connection is None or connection.ram_width!=32
                or connection.address is None):
            return None
        if last-first==5 and keys[first]=='(' and keys[last-1]==')':
            first+=1
            last-=1
        if (last-first!=3 or tokens[first].kind!='id' or keys[first+1] not in ('=','>')
                or keys[first+2]!='0' or scoped_reference(range(first,last))):
            return None
        name=keys[first]
        visible=[owner for owner,start,names in imports.values() if start<=first and name in names]
        if len(visible)!=1:
            return None
        owner,=visible
        from .const_pointers import enum_declarations
        reserved={'system','word'}
        protected=reserved | {name,owner.name}
        if (module.name in protected
                or any(keys[i] in protected for i in declarations | enum_declarations(module))
                or any(reserved.intersection(names) or (other is not owner and owner.name in names)
                       for other,start,names in imports.values() if start<=first)):
            return None
        value=imported_scalar(owner,name,project,'word')
        if value is None:
            return None
        return Expr(f'System.Ord({value} {keys[first+1]} 0)','bit',True)

    def fixed_record_word_comparison(first,last,connection):
        if (target!='STM32F767ZI' or connection is None or connection.ram_width!=32
                or last-first!=5 or scoped_reference(range(first,last))):
            return None
        _, dot, _, operation, limit = keys[first:last]
        if (dot!='.' or operation not in ('=','>') or limit!='0'
                or tokens[first].kind!='id' or tokens[first+2].kind!='id'):
            return None
        value=predicate_record_field(first,first+3,'word')
        if value is None:
            return None
        return Expr(f'System.Ord({value} {operation} 0)','bit',True)

    def fixed_masked_dword_pair(first,last,connection):
        if (not fixed_bit_record or connection is None or connection.ram_width!=32
                or connection.address is None or last-first!=21 or scoped_reference(range(first,last))):
            return None
        root = keys[first+1]
        left = (tokens[first+3].text,tokens[first+5].text)
        right = (tokens[first+13].text,tokens[first+15].text)
        mask = keys[first+17]
        if keys[first:last] != [
                '(',root,'.',left[0].lower(),'.',left[1].lower(),'=','0',')','and',
                '(',root,'.',right[0].lower(),'.',right[1].lower(),'and',mask,'=','0',')']:
            return None
        if any(tokens[first+i].kind!='id' for i in (1,3,5,11,13,15)):
            return None
        if tokens[first+17].kind not in ('number','hex'):
            return None
        number = int(mask[1:],16) if mask.startswith('$') else int(mask,16 if mask.startswith('0x') else 10)
        if not 0 <= number <= 0xFFFFFFFF:
            return None
        owner = predicate_record_owner(first+1,'dword')
        owner_path,layout,_ = fixed_bit_record
        if owner is None or owner.path!=owner_path:
            return None
        from .record_members import public_record_field

        values = [public_record_field(owner,root,members,'dword',project,fixed_dtcm=True,dtcm_layout=layout)
                  for members in (left,right)]
        if any(value is None for value in values):
            return None
        a,b = values
        return Expr(f'APCTwoMaskedWordsZero(System.LongWord(@{a}), System.LongWord(@{b}), ${number:X})',
                    'bit',True)

    def aero_range_comparison(first,last,destination):
        if not fixed_bit_record or destination not in nested_assignments or first+8>=last:
            return None
        index, field = keys[first+5], keys[first+8]
        if index not in ('1','2','3','4'):
            return None
        selector = ['(', 'mainvar', '.', 'arblockdata', '[', index, ']', '.', field]
        real = field=='press_raw'
        if real:
            lower, upper = ['-','1.1'], '50.0'
            wanted_bit = 10+int(index)
        elif field=='ssi_raw_t':
            lower, upper = ['-','1000'], '20000'
            wanted_bit = 13+2*int(index)
        elif field=='ssi_raw_p':
            lower, upper = ['1000'], '31000'
            wanted_bit = 14+2*int(index)
        else:
            return None
        if keys[first:last] != selector+['<']+lower+[')','or']+selector+['>',upper,')']:
            return None
        name, width, bit = ram[destination]
        if width != 32 or bit != wanted_bit or name.casefold().split('.')[-3:] != [
                'mainvar','srl4pack','safstatus1']:
            return None
        kind = 'real' if real else 'longint'
        owner = predicate_record_owner(first+1,kind)
        owner_path, layout, fpu = fixed_bit_record
        if owner is None or owner.path != owner_path or scoped_reference(range(first,last)):
            return None
        if real and fpu != 'VFPV3_D16':
            fail(first,'The verified Real range predicate requires hardware Real32 comparisons')
        from .record_members import public_record_field

        value = public_record_field(owner, 'mainvar', ('ArBlockDATA',tokens[first+8].text), kind, project,
                                    fixed_dtcm=True, dtcm_layout=layout, indexed_member=(0,int(index)))
        if value is None:
            return None
        address = f'System.LongWord(@{value})'
        if real:
            return Expr(f'APCReal32Outside({address}, $BF8CCCCD, $42480000)','bit',True)
        return Expr(f'APCInt32Outside({address}, {"".join(lower)}, {upper})','bit',True)

    def aero_abs_difference_comparison(first,last,destination):
        if not fixed_bit_record or destination not in nested_assignments or first+11>=last:
            return None
        index = keys[first+11]
        if index not in ('1','2','3','4'):
            return None
        source = ['mainvar','.','srl4pack','.','telpackage','[',index,']','.']
        expected = ['(','5.0','<','absr','(']+source+['rotangtarget','-']+source+['rotangactual',')',')']
        if keys[first:last] != expected:
            return None
        name, width, bit = ram[destination]
        if width != 32 or bit != 15+int(index) or name.casefold().split('.')[-3:] != [
                'mainvar','srl4pack','safstatus2']:
            return None
        owner = predicate_record_owner(first+5,'real')
        owner_path, layout, fpu = fixed_bit_record
        if owner is None or owner.path != owner_path or scoped_reference(range(first,last)):
            return None
        abs_units = [unit for unit,start,names in imports.values() if start <= first and 'absr' in names]
        if 'absr' in declared or len(abs_units) != 1 or abs_units[0].name != 'ulibproc':
            return None
        from .goz_g2t_finite_threshold import ABS_BODY
        library, = abs_units
        if sum(library.keys[i:i+len(ABS_BODY)] == ABS_BODY
               for i,key in enumerate(library.keys) if key == 'function') != 1:
            return None
        if fpu != 'VFPV3_D16':
            fail(first,'The verified Real difference predicate requires hardware Real32 comparisons')
        from .record_members import public_record_field

        def address(field):
            return public_record_field(owner,'mainvar',('SRL4Pack','TelPackage',field),'real',project,
                                       fixed_dtcm=True,dtcm_layout=layout,indexed_member=(1,int(index)))
        actual, expected = address('RotAngActual'), address('RotAngTarget')
        if actual is None or expected is None:
            return None
        return Expr(f'APCReal32AbsDifferenceAbove(System.LongWord(@{actual}), '
                    f'System.LongWord(@{expected}), $40A00000)','bit',True)

    def aero_real_threshold_condition(first,last):
        if not fixed_bit_record or last-first != 9:
            return None
        alias, name = keys[first+1], keys[first+5]
        if keys[first:last] != ['(',alias,')','and','(',name,'>','0.01',')']:
            return None
        binding = bindings.get(alias)
        if binding is None or binding.ram_width != 32 or scoped_reference(range(first,last)):
            return None
        owner = predicate_record_owner(first+5,'real')
        owner_path, _, fpu = fixed_bit_record
        if owner is None or owner.path != owner_path:
            return None
        speed = imported_scalar(owner,name,project,'real')
        if speed is None:
            return None
        if fpu != 'VFPV3_D16':
            fail(first,'The verified Real threshold condition requires hardware Real32 comparisons')
        comparison = f'APCReal32Greater(System.LongWord(@{speed}), $3C23D70A)'
        return Expr(f'(({comparison} and {binding.read_expression()}) <> 0)','bool',True,canonical=True)

    def boolean_bit_literal(first,last):
        name=keys[first]
        if last!=first+1 or name not in ('true','false'):
            return None
        from .const_pointers import enum_declarations
        if (module.name==name or any(key in ('with','class','object') for key in keys)
                or any(keys[i]==name for i in declarations | enum_declarations(module))
                or any(name in names for _,start,names in imports.values() if start<=first)):
            return None
        value=int(name=='true')
        return Expr(f'${value}', 'literal', False, value)

    checked_scope = target=='STM32F767ZI' and approved_with is not None
    if checked_scope:
        from .goz_g2t_finite_threshold import verified_thresholds
        finite_thresholds, speed_cast = verified_thresholds(module,imports,predicate_record_field,project)
        if speed_cast is not None:
            edits.append(speed_cast)
    else:
        finite_thresholds = {}
    stop_bounds = None
    if goz_shuttle_track_stop:
        from .goz_shuttle_track_stop import GENERATED_NAMES, PREDICATE, stop_edits

        starts = [i+1 for i,key in enumerate(keys) if key=='if' and keys[i+1:i+1+len(PREDICATE)]==PREDICATE]
        if len(starts)!=1 or not checked_scope:
            fail(0,'TrackFind stop requires one verified condition in a checked unit')
        first, = starts
        last = first+len(PREDICATE)
        if scoped_reference(range(first,last)):
            fail(first,'TrackFind stop requires an unambiguous routine scope')
        if (GENERATED_NAMES & (declared | {module.name}) or any(
                (GENERATED_NAMES | {'system'}).intersection(names) for _,_,names in imports.values())):
            fail(first,'TrackFind stop helpers conflict with a visible declaration')
        flag = bindings.get('olddubflag')
        timer_position = keys.index('timerdubflag', first,last)
        timer = predicate_scalar(timer_position) or Expr(tokens[timer_position].text,scalar(timer_position))
        if flag is None or flag.ram_width!=32 or timer.kind!='u16':
            fail(first,'TrackFind stop requires an ordinary DWord bit and a Word timer')
        edits.extend(stop_edits(module,first,last,flag.read_expression(),timer.code,fail))
        covered.update(range(first,last))
        stop_bounds = first,last
    if checked_scope:
        from .goz_g2t_step6_arguments import lower_calls as lower_g2t_step6_calls
        step6_edits, step6_covered = lower_g2t_step6_calls(module,imports,bindings,predicate_record_field,
                                                            predicate_scalar,scoped_reference)
        edits.extend(step6_edits)
        covered.update(step6_covered)
    from .sbit_calls import boolean_arguments, integer_arguments
    for first,last in boolean_arguments(module,project,bindings):
        value=parse(first,last)
        edits.append((tokens[first].start,tokens[last-1].end,value.code))
        covered.update(range(first,last))
    needs_named_ram = False
    if target=='STM32F767ZI':
        for first,last in integer_arguments(module,project,bindings,allow_named=fixed_bit_record is not None):
            if scoped_reference(range(first,last)):
                continue
            if last==first+1:
                value=parse(first,last)
            else:
                value=fixed_named_dword_operand(first,last)
                if value is None:
                    continue
                needs_named_ram = True
            edits.append((tokens[first].start,tokens[last-1].end,f'System.SmallInt({value.code})'))
            covered.update(range(first,last))
    for i,key in enumerate(keys):
        if i in removed:continue
        if key==':=':
            first=i+1;last=end_expression(first)
            ram_lhs=i-3 if i-3 in ram else None
            write=(i>0 and keys[i-1] in bindings) or ram_lhs is not None
            if not write and not has_bits(first,last):continue
            if write:
                name=ram_lhs if ram_lhs is not None else i-1
                lhs_start=member_assignments.get(name,name)
                if lhs_start==0 or keys[lhs_start-1] not in (';','begin','then','else','do','repeat',':'):
                    fail(name,'sbit cannot be a loop counter or complex assignment target')
            else:
                lhs=validate_lhs(i,direct_bit=last==first+1 and keys[first] in bindings)
            if last<len(keys) and keys[last] in ('to','downto'):fail(i,'sbit cannot be used in a FOR control assignment')
            connection=bindings.get(keys[name]) if write and ram_lhs is None else None
            ram_destination = target=='STM32F767ZI' and connection is not None and connection.ram_width==32
            nested_write = ram_lhs in nested_assignments
            direct_ram = (ram_destination or nested_write) and not scoped_reference(range(name,last))
            checked = ((checked_scope or nested_write) and direct_ram
                       and all(bindings[keys[j]].ram_width==32 for j in range(first,last)
                               if keys[j] in bindings))
            literal=boolean_bit_literal(first,last) if write else None
            # Imported bindings already prove that every use is outside resolved WITH blocks.
            if ram_destination and last==first+4 and (direct_ram or keys[name] in imported):
                literal=literal or boolean_cast_literal(first,last)
            threshold=finite_thresholds.get(first) if checked else None
            if threshold is not None and threshold[0]==keys[name]:
                _, operation, bound=threshold
                literal=Expr(f'System.Ord({tokens[first].text} {operation} System.Single({bound}))','bit',True)
            value=(literal or aero_range_comparison(first,last,ram_lhs)
                   or aero_abs_difference_comparison(first,last,ram_lhs)
                   or gpio_comparison(first,last,connection)
                   or fixed_ram_word_comparison(first,last,connection)
                   or fixed_record_word_comparison(first,last,connection)
                   or fixed_named_dword_bit(first,last,connection)
                   or fixed_masked_dword_pair(first,last,connection)
                   or parse(first,last,checked_predicate=checked))
            if checked and value.kind=='bool' and value.canonical:
                value=Expr(f'System.Ord({value.code})','bit',True)
            if (value.kind in ('i16','i32','shift16','shift32')
                    or value.kind=='bool' and (write or function_result_kind(lhs)!='boolean')):
                fail(first,'Boolean/signed sbit assignments require a verified storage form')
            if value.kind in ('acc16','acc32'):
                if write or lhs+1!=i or keys[lhs]!=value.origin:
                    fail(first,'Signed shift/OR must assign back to the same direct accumulator')
            if write:
                if value.constant is not None and value.constant not in (0,1):
                    fail(first,'Constant sbit assignments must be 0 or 1; runtime integer assignments use their low bit')
                try:code=ram_write(name,value.code) if ram_lhs is not None else bindings[keys[name]].write_statement(value.code)
                except ValueError as exc:fail(name,str(exc))
                edits.append((tokens[lhs_start].start,tokens[last-1].end,code));covered.update(range(lhs_start,last))
            else:
                edits.append((tokens[first].start,tokens[last-1].end,value.code));covered.update(range(first,last))
        elif key in ('if','while','until'):
            first=i+1;last=end_expression(first)
            if (first,last)==stop_bounds:continue
            conditional = key=='if' and keys[last:last+1]==['then']
            named = fixed_named_dword_operand(first,last) if conditional else None
            named_group = conditional and named is None and contains_named_dword_bit(first,last)
            threshold = aero_real_threshold_condition(first,last) if conditional else None
            if named is None and not named_group and threshold is None and not has_bits(first,last):continue
            checked = (conditional and (checked_scope or named is not None or named_group
                                        or any(j in nested_reads for j in range(first,last)))
                       and not scoped_reference(range(first,last)))
            wrapped_not = last == first+4 and keys[first:first+2] == ['(','not'] and keys[last-1] == ')'
            negated = (last == first+2 and keys[first] == 'not') or wrapped_not
            bare = last == first+1 or negated
            binding = bindings.get(keys[last-2 if wrapped_not else last-1]) if conditional and bare else None
            if threshold is not None:
                value = threshold
            elif named is not None:
                value = named
                needs_named_ram = True
            elif binding is not None and (binding.ram_width or (binding.peripheral and binding.peripheral[1]=='w1c')):
                relation = '= 0' if negated else '<> 0'
                value = Expr(f'({binding.read_expression()} {relation})','bool',True,canonical=True)
            else:
                field_operand=field_condition(first,last) if conditional else None
                value=parse(first,last,field_operand,checked_predicate=checked)
                needs_named_ram |= named_group
            if ((checked and value.kind in ('bit','bitwise')) or
                    (value.kind=='bit' and value.origin in bindings and bindings[value.origin].serial)):
                value=Expr('('+value.code+' <> 0)','bool',True,canonical=True)
            if value.kind!='bool':fail(first,'sbit condition requires an explicit comparison')
            edits.append((tokens[first].start,tokens[last-1].end,value.code));covered.update(range(first,last))
    for i,key in enumerate(keys):
        if i in timer_selectors and i not in covered:
            fail(i,'F767 TIMx_CR1.CEN requires a verified read or literal assignment')
        if (key in bindings or i in ram) and i not in covered:fail(i,'sbit occurrence is outside verified assignments, conditions and Boolean procedure arguments')
    for i in sorted(removed):edits.append((tokens[i].start,tokens[i].end,''))
    # Drop VAR only when all declarations in that section disappeared.
    for i,key in enumerate(keys):
        if key!='var' or i in removed:continue
        next_i=next((j for j in range(i+1,len(keys)) if j not in removed),None)
        if next_i is not None and keys[next_i] in ('var','type','const','procedure','function','operator','implementation','begin','end'):
            edits.append((tokens[i].start,tokens[i].end,''))
    needs_gpio = any(not b.serial and not b.ram_width and not b.peripheral for b in bindings.values())
    needs_ram = bool(ram) or needs_named_ram or any(b.ram_width for b in bindings.values())
    return edits,allowed,needs_gpio,needs_ram,any(b.serial for b in bindings.values())

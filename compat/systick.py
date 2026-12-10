"""Bounded SysTick lowering, selected explicitly; no generic SFR/RAM alias."""
REGISTERS={'stk_ctrl':('Ctrl',7),'stk_load':('Load',0xffffff),'stk_val':('Val',0xffffff)}
H7_REGISTERS = {'stk_csr': REGISTERS['stk_ctrl'], 'stk_rvr': REGISTERS['stk_load'],
                'stk_cvr': REGISTERS['stk_val']}
FIELDS={'enable':0,'tickint':1,'clksource':2,'countflag':16,'b0':0,'b1':1,'b2':2,'b16':16,'0':0,'1':1,'2':2,'16':16}
ALIASES={'enable_bit':0,'tickint_bit':1,'clksource_bit':2,'countflag_bit':16}
HELPERS={'apcsystickread'+name.lower() for name,_ in REGISTERS.values()}|{'apcsystickwrite'+name.lower() for name,_ in REGISTERS.values()}|{'apcsystickreadfield','apcsystickwritefield'}
OWNED=set(REGISTERS)|set(ALIASES)|HELPERS
H7_OWNED = set(H7_REGISTERS) | {'apcsystickxorval'}
ELAPSED_MASKS={'0x00ffffff','$00ffffff','0xffffff','$ffffff','16777215'}

def unsigned_noarg_function(module, index):
    keys = module.keys
    if keys[index-1:index] != ['function']:
        return False
    result = index+3 if keys[index+1:index+3]==['(',')'] else index+1
    return (keys[result:result+1]==[':'] and keys[result+1:result+2] in (['dword'],['longword'])
            and keys[result+2:result+3]==[';'])


def checked_xor_mask(tokens, keys, path, project, current):
    # Match the 32-bit register XOR a proven 32-bit call product.
    from .callback_project import Module
    from .const_pointers import enum_declarations
    from .ram_scopes import ScalarScopes
    from .sbit_bindings import public_names
    from .scoped_aliases import declared_names

    operand = current+3
    if (current<3 or operand+6>=len(keys) or keys[current-1:current]!=[':=']
            or tokens[current-2].kind!='id' or keys[current-3] not in ('begin',';','then','else','do')
            or keys[current+1:current+3]!=['xor','('] or tokens[operand].kind!='id'
            or keys[operand+1:operand+4]!=['(',')','*'] or tokens[operand+4].kind not in ('number','hex')
            or keys[operand+5]!=')' or keys[operand+6] not in (';','end','else')
            or {'with','object','class'}.intersection(keys)):
        return False
    literal = keys[operand+4]
    try:
        scale = int(literal[1:], 16) if literal.startswith('$') else int(literal, 16 if literal.startswith('0x') else 10)
    except ValueError:
        return False
    if not 0<=scale<=0xffffffff:
        return False
    module = Module(tokens, path)
    types = {'dword':'dword', 'longword':'longword'}
    if types.keys() & {keys[i] for i in declared_names(module) | enum_declarations(module)}:
        return False

    def reject(_index, _message):
        raise ValueError

    try:
        scopes = ScalarScopes(module, types, reject)
        destination = scopes.resolve(current-2)
    except ValueError:
        return False
    if destination.kind not in types:
        return False

    imports = {}
    function = keys[operand]
    for name, position in module.imports:
        if module.is_unit and not module.public(position) and operand<module.boundary:
            continue
        owners = [owner for owner in getattr(project,'modules',()) if owner.is_unit and owner.name==name]
        if len(owners)!=1:
            return False
        owner, = owners
        exported = public_names(owner)
        if types.keys() & exported:
            return False
        if function in exported:
            imports[name] = owner
    local = scopes.names.get(function, ())
    if local:
        return (not imports and len(local)==1 and local[0].scope==0 and local[0].declaration<operand
                and unsigned_noarg_function(module, local[0].declaration))
    if len(imports)!=1:
        return False
    owner, = imports.values()
    functions = [i for i in declared_names(owner) if owner.public(i) and owner.keys[i]==function]
    if len(functions)!=1 or not unsigned_noarg_function(owner, functions[0]):
        return False
    for name, position in owner.imports:
        if not owner.public(position):
            continue
        providers = [unit for unit in project.modules if unit.is_unit and unit.name==name]
        if len(providers)!=1 or types.keys() & public_names(providers[0]):
            return False
    return True


def lower_systick(tokens,path,libraries,project=None):
    f767='systick-f767' in libraries
    h7 = 'systick-h7' in libraries
    if not f767 and not h7 and 'systick-f401' not in libraries:return [],set()
    registers = REGISTERS | H7_REGISTERS if h7 else REGISTERS
    from .frontend import CompatibilityError
    keys=[t.text.lower() for t in tokens];edits=[];covered=set();i=0
    def fail(i,message):raise CompatibilityError(path,tokens[i],'MP024',message)
    while i<len(tokens):
        key=keys[i]
        if key not in registers and key not in ALIASES:i+=1;continue
        start=i;end=i+1;bit=ALIASES.get(key)
        if i and keys[i-1] in ('.','@','^'):fail(i,'Qualified/addressed SysTick registers are not supported')
        if end<len(keys) and keys[end]=='.':
            if key not in ('stk_ctrl','stk_csr') or end+1>=len(keys) or keys[end+1] not in FIELDS:
                fail(i,'Only ENABLE/TICKINT/CLKSOURCE/COUNTFLAG fields of STK_CTRL are supported')
            bit=FIELDS[keys[end+1]];end+=2
        suffix,maximum=registers.get(key,('Ctrl',7))
        if (f767 and key=='stk_val' and i>=10 and keys[i-10:i-8]==[':=','(']
                and tokens[i-8].kind=='id' and keys[i-7:i]==['shl','24',')','or','(','(','-']
                and i+5<len(keys) and keys[i+1:i+3]==[')','and'] and keys[i+3] in ELAPSED_MASKS
                and keys[i+4:i+5]==[')'] and keys[i+5:i+6] in ([';'],['end'],['else'])):
            # mPARM reads the high software byte before sampling CVR.
            high=tokens[i-8].text
            edits.append((tokens[i-9].start,tokens[i+4].end,f'APCSysTickReadElapsed({high})'))
            covered.add(tokens[i].start)
            i+=5
            continue
        if (h7 and suffix=='Val' and keys[end:end+1]==['xor']
                and checked_xor_mask(tokens,keys,path,project,start)):
            # The argument completes before the function samples the register.
            edits.extend(((tokens[start].start,tokens[start].end,'APCSysTickXorVal'),
                          (tokens[end].start,tokens[end].end,'')))
            covered.add(tokens[start].start)
            i = end+1
            continue
        if keys[end:end+1]==[':=']:
            if bit==16:fail(i,'SysTick COUNTFLAG is read-only')
            value=end+1
            if value>=len(keys) or tokens[value].kind not in ('number','hex') or keys[value+1:value+2] not in ([';'],['end'],['else']):
                fail(i,'SysTick writes currently require a single unsigned integer literal')
            literal=keys[value]
            try:number=int(literal[1:],16) if literal.startswith('$') else int(literal,16 if literal.startswith('0x') else 10)
            except ValueError:fail(value,'SysTick write requires an integer literal')
            if not 0<=number<=(1 if bit is not None else maximum):
                fail(value,'SysTick value sets reserved bits or exceeds the supported field range')
            code=f'APCSysTickWriteField({bit}, {number})' if bit is not None else f'APCSysTickWrite{suffix}(${number:X})'
            edits.append((tokens[start].start,tokens[value].end,code));covered.update(t.start for t in tokens[start:value+1]);i=value+1
        else:
            if not i or keys[i-1]!=':=' or keys[end:end+1] not in ([';'],['end'],['else']):
                fail(i,'SysTick reads currently require a direct assignment; calls/VAR/addressing/compound expressions are not verified')
            code=f'APCSysTickReadField({bit})' if bit is not None else f'APCSysTickRead{suffix}'
            edits.append((tokens[start].start,tokens[end-1].end,code));covered.update(t.start for t in tokens[start:end]);i=end
    return edits,covered

"""Bind declared sbit names and resolve direct imports for expression lowering."""
from dataclasses import dataclass, replace
import re
from .callback_project import Module
from .gpio import H7_PORTS, gpio_profile
from .serial_bits import REGISTERS as SERIAL_REGISTERS, SUPPORT as SERIAL_SUPPORT, resolve as resolve_serial
from .records import parameter_regions
from .scoped_aliases import declared_names


@dataclass(frozen=True)
class SBitBinding:
    name: str
    register: str
    bit: int
    address: int | None
    declaration_start: int  # significant-token indices, inclusive
    declaration_end: int
    public: bool
    serial: bool = False
    ram_width: int = 0
    ram_symbol: str | None = None
    imported_gpio_alias: bool = False
    gpio_alias: int | None = None
    gpio_byte_comparison: tuple[str, int] | None = None
    peripheral: tuple[str, str] | None = None

    def ram_address(self):
        if self.ram_symbol is not None:
            return f'System.PtrUInt(@{self.ram_symbol})'
        return f'${self.address:08X}'

    def read_expression(self):
        if self.peripheral:
            word, policy = self.peripheral
            if policy == 'bitband':
                return f'(MikroCompat.__APCVolatileLoad32(@{word}) and 1)'
            if policy in ('action', 'trigger'):
                raise ValueError('Write-one command register cannot be read')
            return f'((MikroCompat.__APCVolatileLoad32(@{word}) shr {self.bit}) and 1)'
        if self.serial:
            if self.bit not in SERIAL_REGISTERS[self.register][1]:raise ValueError('SER003: Serial flag clear register is write-only')
            if self.register == 'DMA2_HISR':
                return f'((APCSerialBits.APCDMA2HighStatus shr {self.bit}) and 1)'
            return f'APCReadSerialBit(${self.address:08X}, {self.bit})'
        if self.ram_width:
            return f'APCReadRAMBit({self.ram_address()}, {self.ram_width}, {self.bit})'
        if self.gpio_alias is not None:
            return f'System.PLongWord(${self.gpio_alias:08X})^'
        return f'APCReadGPIOBit(${self.address:08X}, {self.bit})'

    def inverted_expression(self):
        # A native sbit NOT is numeric 0/1, not a 32-bit complement.
        return '('+self.read_expression()+' xor 1)'

    def write_statement(self, value):
        if self.peripheral:
            word, policy = self.peripheral
            if policy == 'read':
                raise ValueError('Peripheral status bit is read-only')
            if value not in ('0','$0','1','$1'):
                raise ValueError('Peripheral bit writes require a literal 0 or 1')
            is_set = value in ('1','$1')
            if policy in ('set-only', 'trigger') and not is_set:
                raise ValueError('Control bit requires assignment of one')
            mask = f'${1 << self.bit:X}'
            store = f'MikroCompat.__APCVolatileStore32(@{word}, '
            if policy == 'bitband':
                return store+value+')'
            if policy in ('action', 'w1c'):
                return store+mask+')' if is_set else 'begin end'
            read = f'MikroCompat.__APCVolatileLoad32(@{word})'
            value = f'{read} or {mask}' if is_set else f'{read} and not System.LongWord({mask})'
            write = store+value+')'
            if policy == 'clock':
                return f'begin {write}; {read}; end'
            return write
        if self.serial:
            if self.bit not in SERIAL_REGISTERS[self.register][2]:raise ValueError('SER004: Serial status register is read-only')
            if self.register == 'DMA2_HIFCR':
                if value in ('0', '$0'):
                    return 'begin end'
                if value in ('1', '$1'):
                    return f'APCSerialBits.APCDMA2HighClear := ${1 << self.bit:X}'
            return f'APCWriteSerialBit(${self.address:08X}, {self.bit}, {value})'
        if self.ram_width:
            return f'APCWriteRAMBit({self.ram_address()}, {self.ram_width}, {self.bit}, {value})'
        if not self.register.endswith('_ODR'):
            raise ValueError('GPIO003: Input register is read-only')
        if self.gpio_alias is not None:
            return f'System.PLongWord(${self.gpio_alias:08X})^ := {value}'
        return f'APCWriteGPIOBit(${self.address:08X}, {self.bit}, {value})'


def public_names(module):
    # Formal names shadow in their own module, but callers only import the
    # routine declaration. Module.declarations already excludes typed formals.
    parameters = parameter_regions(module.tokens)
    exported = {module.keys[i] for i in module.declarations
                if module.public(i) and not any(first <= i < end for first,end,_ in parameters)}
    for i in range(max(module.boundary-1, 0)):
        if module.keys[i:i+2] == ['=', '(']:
            end = next((j for j in range(i+2, module.boundary) if module.keys[j] == ')'), module.boundary)
            exported.update(module.keys[i+2:end])
    return exported | {module.name}


def bind_h7_gpio_inputs(module, target, project, explicit, approved_with):
    """Bind the device input aliases using the target's read-only GPIO map."""
    if target not in H7_PORTS:
        return {}
    pattern = re.compile(r'id(0|[1-9]|1[0-5])_gpio([a-k])_idr_bit')
    candidates = {}
    for i, key in enumerate(module.keys):
        if key in explicit or (match := pattern.fullmatch(key)) is None:
            continue
        bit, port = match.groups()
        if port.upper() in H7_PORTS[target]:
            candidates.setdefault(key, (f'GPIO{port.upper()}_IDR', int(bit), []))[2].append(i)
    if not candidates:
        return {}

    from .const_pointers import enum_declarations
    from .frontend import CompatibilityError

    declared = {module.keys[i] for i in declared_names(module) | enum_declarations(module)}
    seen_imports = set()
    for dependency, _ in module.imports:
        owners = [owner for owner in getattr(project,'modules',()) if owner.is_unit and owner.name==dependency]
        if len(owners)!=1:
            return {}
        seen_imports.update(public_names(owners[0]))
    protected = {'apcgpio','apcreadgpiobit','apcwritegpiobit','system'}
    with_scopes = named_with_scopes(module,approved_with)
    profile = gpio_profile(target)
    result = {}
    shadowed = declared | seen_imports | {module.name}
    for name, (register, bit, positions) in candidates.items():
        if name in shadowed:
            continue
        qualified = any(i and module.keys[i-1] in ('.','@','^') for i in positions)
        in_with = with_scopes is None or any(start<=i<=end for i in positions for start,end in with_scopes)
        if qualified or in_with or protected.intersection(shadowed):
            index = min(positions)
            raise CompatibilityError(module.path,module.tokens[index],'MP022',
                                     'Named GPIO inputs require an unqualified reference in a verified scope')
        result[name] = SBitBinding(name,register,bit,profile.resolve(register,bit),-1,-1,False)
    return result


def ordinary_ram_symbol(module, declarations, name, alias_start):
    keys = module.keys
    matches = [index for index in declarations if keys[index] == name]
    if len(matches) != 1:
        return None
    index = matches[0]
    if (index >= alias_start or keys[index+1:index+4] not in ([':', 'dword', ';'], [':', 'longword', ';'])
            or keys[index+4:index+5] in (['absolute'], ['volatile'], ['sfr'], ['external'])):
        return None
    boundary = 0 if module.public(index) else module.boundary
    section = next((key for key in reversed(keys[boundary:index])
                    if key in ('var', 'const', 'type', 'begin', 'end')), None)
    if section != 'var' or (not module.public(index)
                            and any(key in ('procedure', 'function', 'operator', 'begin')
                                    for key in keys[boundary:index])):
        return None
    storage_type = keys[index+2]
    if any(keys[i] in ('system', storage_type) for i in declarations):
        return None
    return module.tokens[index].text


F767_IMPORTED_GPIO_OUTPUTS = frozenset({('GPIOD_ODR',15), ('GPIOB_ODR',9), ('GPIOA_ODR',15)})


def imported_gpio_alias(module, declarations, name, position, target, project, cache):
    from .const_pointers import enum_declarations

    if target!='STM32F767ZI' or project is None:
        return None
    if any(module.keys[i]==name for i in declarations | enum_declarations(module)):
        return None
    matches = {}
    for dependency, start in module.imports:
        if start>=position:
            continue
        owners = [owner for owner in project.modules if owner.is_unit and owner.name==dependency]
        if len(owners)!=1:
            return None
        owner, = owners
        if name in public_names(owner):
            matches[dependency] = owner
    if len(matches)!=1:
        return None
    owner, = matches.values()
    if owner.name not in cache:
        cache[owner.name] = bind_local_sbits(owner.tokens,owner.path,target,project,import_gpio_aliases=False)
    binding = cache[owner.name].get(name)
    if (binding is None or not binding.public or binding.ram_width or binding.serial
            or (binding.register,binding.bit) not in F767_IMPORTED_GPIO_OUTPUTS
            or owner.keys[binding.declaration_start+5:binding.declaration_start+6]!=['.']):
        return None
    return binding


def named_with_scopes(module, approved_with=None):
    from .with_scopes import structured_with_end

    scopes = []
    for i, key in enumerate(module.keys):
        if key!='with':
            continue
        end = structured_with_end(module.tokens,module.keys,i,approved_with)
        if end is None:
            return None
        scopes.append((i,end))
    return scopes


def bind_local_sbits(tokens, path, target, project=None, *, import_gpio_aliases=True, approved_with=None,
                     peripheral_registers=None):
    """Return checked local declarations; never infer aliases from flat names.

    Unit interface prototypes may precede declarations. Implementation/program
    declarations must precede the first routine/body. Local/nested/record sbit
    declarations and any shadowing of aliases/registers are rejected. Direct
    USES sources must be supplied to rule out conflicting exported identifiers.
    Expression contexts are validated by the lowering pass.
    """
    from .frontend import CompatibilityError
    module=Module(tokens,path);keys=module.keys
    candidates=[i for i,t in enumerate(tokens) if t.kind=='id' and keys[i]=='sbit']
    if not candidates:return {}
    def fail(i,message):raise CompatibilityError(path,tokens[i],'MP022',message)
    try:profile=gpio_profile(target)
    except ValueError as exc:fail(candidates[0],str(exc))
    if any(k in ('class','object','label') for k in keys):
        fail(candidates[0],'sbit binding in object/class/label scopes requires a full scope checker')
    with_scopes = named_with_scopes(module,approved_with) if 'with' in keys else ()
    if with_scopes is None:
        fail(candidates[0],'sbit binding requires bounded named WITH scopes')
    parameters=parameter_regions(tokens)
    record_depth=0;record_indices=set()
    for i,key in enumerate(keys):
        if key=='record':record_depth+=1
        if record_depth:record_indices.add(i)
        if key=='end' and record_depth:record_depth-=1
    from .absolute_ram import bind_absolute_ram
    scalar_ram, _, _, _ = bind_absolute_ram(tokens, path, target)
    declarations=declared_names(module)
    result={}
    imported_sources={}
    serial_present=any(i+2<len(keys) and keys[i+2].upper() in SERIAL_REGISTERS for i in candidates)
    register_names={n.lower() for n in profile.registers}
    if serial_present:register_names.update(n.lower() for n in SERIAL_REGISTERS)
    peripheral_registers = peripheral_registers or {}
    register_names.update(peripheral_registers)
    support_names={'sbit','apcgpio','apcreadgpiobit','apcwritegpiobit',
                   'apcrambits','apcreadrambit','apcwriterambit'}|SERIAL_SUPPORT
    for i in candidates:
        # Bind a literal storage bit or reuse an earlier alias in the same unit.
        start = i - 2
        chained = keys[i+3:i+4] == [';']
        end = i + (3 if chained else 5)
        if (start<3 or end>=len(keys) or tokens[start].kind!='id'
                or keys[start+1]!=':' or keys[i+1]!='at'
                or tokens[i+2].kind!='id' or (not chained and keys[i+3]!='.') or keys[end]!=';'
                or keys[start-1] not in ('var',';')):
            fail(i,'Expected one module-level name: sbit at storage.literal_bit or an earlier sbit alias')
        section=next((keys[j] for j in range(start-1,-1,-1)
            if keys[j] in ('var','const','type','begin','end','implementation','procedure','function','operator')),None)
        if section!='var' or i in record_indices or any(a<=i<b for a,b,_ in parameters):
            fail(i,'sbit declarations require module-level VAR storage outside fields and parameters')
        in_interface=module.is_unit and module.boundary>i
        boundary=module.boundary if module.is_unit and not in_interface else 0
        if (not in_interface and any(k in ('procedure','function','operator','begin') for k in keys[boundary:start])):
            fail(i,'Local or late sbit declarations require separate scope support')
        name=keys[start]
        if name in register_names|support_names:
            fail(start,'sbit alias name conflicts with a register or generated support')
        if name in result:fail(start,'Duplicate sbit alias')
        if chained:
            original = result.get(keys[i+2])
            from_import = original is None
            if from_import and import_gpio_aliases:
                original = imported_gpio_alias(module,declarations,keys[i+2],start,profile.target,project,imported_sources)
            if original is None:
                fail(i+2,'Expected a previously declared sbit alias in the same module or a verified F767 GPIO output import')
            result[name] = replace(original, name=name, declaration_start=start, declaration_end=end,
                                   public=module.public(start), imported_gpio_alias=from_import)
            continue
        bit_text=keys[i+4]
        if tokens[i+4].kind=='number' and re.fullmatch(r'[0-9]+',bit_text):bit=int(bit_text)
        elif tokens[i+4].kind=='id' and re.fullmatch(r'b[0-9]+',bit_text):bit=int(bit_text[1:])
        else:fail(i+4,'sbit bit number must be a decimal literal or Bn')
        register=tokens[i+2].text.upper()
        if (profile.target in ('STM32H743VI','STM32H723ZG') and register=='RCC_AHB1ENR'
                and register not in scalar_ram and 2<=bit<=4):
            fail(i+4, 'RCC_AHB1ENR bits 2..4 are reserved on this STM32H7 device')
        if register.lower() in peripheral_registers:
            unit, policies = peripheral_registers[register.lower()]
            policy = policies.get(bit)
            if policy is None:
                fail(i+4, 'Peripheral register bit has no checked access policy')
            result[name] = SBitBinding(name, register, bit, None, start, end, module.public(start),
                                       peripheral=(f'{unit}.{register}', policy))
            continue
        serial=register in SERIAL_REGISTERS
        ram_width = 0
        ram_symbol = None
        if profile.target == 'STM32F767ZI' and not serial and register not in scalar_ram:
            ram_symbol = ordinary_ram_symbol(module, declarations, keys[i+2], start)
        try:
            if serial:address=resolve_serial(profile.target,register,bit)
            elif register in scalar_ram:
                address, ram_width = scalar_ram[register]
            elif ram_symbol is not None:
                address, ram_width = None, 32
            else:profile.resolve(register,bit);address=profile.registers[register]
        except ValueError as exc:fail(i+2,str(exc))
        if (register in scalar_ram or ram_symbol is not None) and not 0 <= bit < ram_width:
            fail(i+4, 'sbit bit exceeds the integer RAM storage width')
        result[name]=SBitBinding(name,register,bit,address,start,end,module.public(start),serial,ram_width,ram_symbol)
    if with_scopes:
        from .with_scopes import approved_with_at
        if not all(approved_with_at(approved_with,start) for start,_ in with_scopes):
            if any(not binding.imported_gpio_alias for binding in result.values()):
                fail(candidates[0],'sbit in a module with WITH requires a verified imported F767 GPIO alias')
        elif any(not (binding.imported_gpio_alias or
                      (not binding.public and binding.ram_symbol is not None)) for binding in result.values()):
            fail(candidates[0],'Local sbit beside verified WITH requires private ordinary RAM or a verified GPIO alias')
        for start,end in with_scopes:
            use = next((i for i in range(start,end+1) if keys[i] in result),None)
            if use is not None:
                fail(use,'The sbit alias must be outside the WITH scope')
    protected=set(result)|register_names|support_names
    if any(binding.ram_symbol is not None for binding in result.values()):
        protected.add('system')
    if any(binding.peripheral for binding in result.values()):
        protected.update(('system', 'mikrocompat'))
    starts={b.declaration_start for b in result.values()}
    for i in sorted(declarations):
        if keys[i] in protected and i not in starts:
            fail(i,'sbit alias, register or generated support name is shadowed by a declaration')
    if module.name in protected:fail(1,'Module name conflicts with sbit binding')
    # Enum items have no colon and are not included in declared_names.
    for i in range(len(keys)-1):
        if keys[i:i+2]==['=','(']:
            end=next((j for j in range(i+2,len(keys)) if keys[j]==')'),len(keys))
            collision=next((j for j in range(i+2,end) if keys[j] in protected),None)
            if collision is not None:fail(collision,'Enum/aggregate names may shadow a sbit alias or register')
    for dependency,position in module.imports:
        owners=[m for m in getattr(project,'modules',[]) if m.is_unit and m.name==dependency]
        if len(owners)!=1:fail(position,'sbit binding requires a unique source for each direct USES unit')
        if public_names(owners[0]) & protected:
            fail(position,'Imported declaration conflicts with local sbit alias/register/support name')
    for name,binding in result.items():
        for i,key in enumerate(keys):
            if key!=name or binding.declaration_start<=i<=binding.declaration_end:continue
            if i<binding.declaration_end:fail(i,'sbit alias is used before its declaration')
            if i and keys[i-1] in ('.','@','^'):
                fail(i,'Qualified/addressed sbit references require separate expression support')
    return result


def bind_imported_sbits(module, target, project, local_bindings, *, shuttle_fixed_sbits=False,
                        approved_with=None, g2t_ethernet_driver=False, peripheral_registers=None):
    from .frontend import CompatibilityError

    def fail(i, message):
        raise CompatibilityError(module.path, module.tokens[i], 'MP022', message)

    if not module.imports or project is None:
        return {}
    dependencies = {name for name, _ in module.imports}
    owners = [unit for unit in project.modules if unit.is_unit and unit.name in dependencies]
    # A directly verified GPIO import can be used solely to define a local
    # alias. Its source name does not also introduce an executable reference.
    alias_declarations = {i for binding in local_bindings.values() if binding.imported_gpio_alias
                          for i in range(binding.declaration_start,binding.declaration_end+1)}
    uses = {}
    for i,key in enumerate(module.keys):
        if i not in alias_declarations:
            uses.setdefault(key,i)
    resolved = {}
    defining_units = {}
    qualifiers = set()
    for owner in owners:
        candidate = any(owner.public(i) and owner.keys[i] == 'sbit' and owner.keys[i-2] in uses
                        for i in range(2, owner.boundary))
        if not candidate:
            continue
        for name, binding in bind_local_sbits(owner.tokens, owner.path, target, project,
                                             peripheral_registers=peripheral_registers).items():
            if not binding.public or name not in uses:
                continue
            at = uses[name]
            if sum(unit.name == owner.name for unit in owners) != 1 or name in local_bindings or name in resolved:
                fail(at, 'Imported sbit must have exactly one visible owner')
            if any(other is not owner and name in public_names(other) for other in owners):
                fail(at, 'Imported sbit conflicts with another public declaration')
            if binding.ram_symbol is not None:
                unit_name = owner.tokens[1].text
                binding = replace(binding, ram_symbol=f'{unit_name}.{binding.ram_symbol}')
                qualifiers.update((owner.name, 'system'))
            resolved[name] = binding
            defining_units[name] = owner
            if binding.peripheral:
                qualifiers.update(('system', 'mikrocompat'))
    if not resolved:
        return resolved
    verified_g2t = frozenset()
    if g2t_ethernet_driver and target=='STM32F767ZI':
        from .goz_g2t_ethernet_flags import verified_arp_stores

        verified_g2t = verified_arp_stores(module,resolved,defining_units)
        if not verified_g2t:
            fail(min(uses[name] for name in resolved),'Expected the two verified fixed GOZ-G2T ARP status stores')
    scoped = any(key in ('class','object') for key in module.keys)
    if 'label' in module.keys:
        from .with_scopes import declared_named_labels

        protected = resolved.keys() | qualifiers | {
            'system','byte','word','dword','longword','integer','longint','ptruint','boolean',
            'apcrambits','apcreadrambit','apcwriterambit'}
        labels = declared_named_labels(module.tokens,module.keys)
        scoped |= (not (shuttle_fixed_sbits or verified_g2t) or target!='STM32F767ZI' or labels is None
                   or bool(protected.intersection(labels)))
    if scoped:
        fail(min(uses[name] for name in resolved), 'Imported sbit in WITH/object/class/label scope requires a full scope checker')
    if 'with' in module.keys:
        from .with_scopes import approved_with_at
        with_scopes = named_with_scopes(module,approved_with)
        if with_scopes is None:
            fail(min(uses[name] for name in resolved), 'Imported sbit requires bounded named WITH scopes')
        inside = next((i for start,end in with_scopes for i in range(start,end+1)
                       if module.keys[i] in resolved),None)
        if inside is not None:
            fail(inside, 'Imported sbit in WITH/object/class/label scope requires a full scope checker')
        approved = verified_g2t
        if shuttle_fixed_sbits and target == 'STM32F767ZI':
            from .goz_shuttle_cycle_toggle import verified_cycle_toggle
            from .goz_shuttle_directions import verified_direction_sources
            from .goz_shuttle_dtcm import verified_outprog_stores
            from .goz_shuttle_force_flags import verified_force_flag_accesses
            from .goz_shuttle_jog_flag import verified_jog_stores
            from .goz_shuttle_main_status import verified_manual_stop_stores
            approved = verified_outprog_stores(module, resolved, defining_units)
            approved |= verified_manual_stop_stores(module, resolved, defining_units)
            approved |= verified_cycle_toggle(module, resolved, defining_units)
            approved |= verified_force_flag_accesses(module, resolved, defining_units, owners)
            approved |= verified_jog_stores(module, resolved, defining_units)
            directions = verified_direction_sources(module, resolved, defining_units, owners, project)
            approved |= directions.keys()
            for name, comparison in directions.items():
                resolved[name] = replace(resolved[name], gpio_byte_comparison=comparison)
        if target == 'STM32F767ZI':
            from .goz_g2t_manual_stop import verified_manual_stop
            from .goz_g2t_translate_flags import verified_translate_flags
            approved |= verified_manual_stop(module, resolved, defining_units, with_scopes)
            approved |= verified_translate_flags(module, resolved, defining_units, with_scopes, owners)
        all_verified = all(approved_with_at(approved_with,start) for start,_ in with_scopes)
        outside = [uses[name] for name, binding in resolved.items() if not all_verified and name not in approved and
                   (target != 'STM32F767ZI' or binding.ram_width != 32 or binding.ram_symbol is None)]
        if outside:
            fail(min(outside), 'Only directly imported ordinary F767 RAM sbit is verified outside bounded WITH scopes')
        for name, owner in defining_units.items():
            at = uses[name]
            if not any(dependency==owner.name and start<at for dependency,start in module.imports):
                fail(at, 'Imported RAM sbit must be visible at its use')
            if owner.name==module.name or any(other is not owner and owner.name in public_names(other) for other in owners):
                fail(at, 'Imported RAM sbit owner is shadowed by a visible declaration')
    for i in declared_names(module):
        if module.keys[i] in resolved:
            fail(i, 'Imported sbit is shadowed by a local declaration')
        if module.keys[i] in qualifiers:
            fail(i, 'Imported RAM sbit address is shadowed by a local declaration')
    for i, key in enumerate(module.keys):
        if key in resolved and (i == 1 or (i and module.keys[i-1] in ('.','@','^'))):
            fail(i, 'Imported sbit requires a bare expression or assignment')
        if module.keys[i:i+2] == ['=', '(']:
            end = next((j for j in range(i+2, len(module.keys)) if module.keys[j] == ')'), len(module.keys))
            if (resolved.keys() | qualifiers) & set(module.keys[i+2:end]):
                fail(i, 'Enum/aggregate names may shadow an imported sbit')
    return resolved

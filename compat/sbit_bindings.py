"""Bind module-local sbit declarations without rewriting executable Pascal.

This is a scope/address analysis stage. Expression lowering and imported sbit
access require separate verification; the production MP003 guard remains.
"""
from dataclasses import dataclass
import re
from .callback_project import Module
from .gpio import gpio_profile
from .records import parameter_regions
from .scoped_aliases import declared_names


@dataclass(frozen=True)
class SBitBinding:
    name: str
    register: str
    bit: int
    address: int
    declaration_start: int  # significant-token indices, inclusive
    declaration_end: int
    public: bool

    def read_expression(self):
        return f'APCReadGPIOBit(${self.address:08X}, {self.bit})'

    def inverted_expression(self):
        # A native sbit NOT is numeric 0/1, not a 32-bit complement.
        return '('+self.read_expression()+' xor 1)'

    def write_statement(self, value):
        if not self.register.endswith('_ODR'):
            raise ValueError('GPIO003: Input register is read-only')
        return f'APCWriteGPIOBit(${self.address:08X}, {self.bit}, {value})'


def bind_local_sbits(tokens, path, target, project=None):
    """Return checked local declarations; never infer aliases from flat names.

    Unit interface prototypes may precede declarations. Implementation/program
    declarations must precede the first routine/body. Local/nested/record sbit
    declarations and any shadowing of aliases/registers are rejected. Direct
    USES sources must be supplied to rule out conflicting exported identifiers.
    This does NOT validate or lower expression contexts, VAR calls, or imports.
    """
    from .frontend import CompatibilityError
    module=Module(tokens,path);keys=module.keys
    candidates=[i for i,t in enumerate(tokens) if t.kind=='id' and keys[i]=='sbit']
    if not candidates:return {}
    def fail(i,message):raise CompatibilityError(path,tokens[i],'MP022',message)
    try:profile=gpio_profile(target)
    except ValueError as exc:fail(candidates[0],str(exc))
    if any(k in ('with','class','object','label') for k in keys):
        fail(candidates[0],'sbit binding in WITH/object/class/label scopes requires a full scope checker')
    parameters=parameter_regions(tokens)
    record_depth=0;record_indices=set()
    for i,key in enumerate(keys):
        if key=='record':record_depth+=1
        if record_depth:record_indices.add(i)
        if key=='end' and record_depth:record_depth-=1
    result={}
    for i in candidates:
        # Exactly one name and a literal bit: x: sbit at GPIOA_ODR.2;
        start=i-2;end=i+5
        if (start<3 or end>=len(keys) or tokens[start].kind!='id'
                or keys[start+1]!=':' or keys[i+1]!='at'
                or tokens[i+2].kind!='id' or keys[i+3]!='.' or keys[end]!=';'
                or keys[start-1] not in ('var',';')):
            fail(i,'Expected one module-level name: sbit at GPIOx_IDR/ODR.literal_bit;')
        section=next((keys[j] for j in range(start-1,-1,-1)
            if keys[j] in ('var','const','type','begin','end','implementation','procedure','function','operator')),None)
        if section!='var' or i in record_indices or any(a<=i<b for a,b,_ in parameters):
            fail(i,'sbit declarations require module-level VAR storage, not fields, parameters or aliases')
        in_interface=module.is_unit and module.boundary>i
        boundary=module.boundary if module.is_unit and not in_interface else 0
        if (not in_interface and any(k in ('procedure','function','operator','begin') for k in keys[boundary:start])):
            fail(i,'Local or late sbit declarations require separate scope support')
        bit_text=keys[i+4]
        if tokens[i+4].kind=='number' and re.fullmatch(r'[0-9]+',bit_text):bit=int(bit_text)
        elif tokens[i+4].kind=='id' and re.fullmatch(r'b[0-9]+',bit_text):bit=int(bit_text[1:])
        else:fail(i+4,'sbit bit number must be a decimal literal or Bn')
        register=tokens[i+2].text.upper()
        try:profile.resolve(register,bit)
        except ValueError as exc:fail(i+2,str(exc))
        name=keys[start]
        if name in {n.lower() for n in profile.registers}|{'sbit','apcgpio','apcreadgpiobit','apcwritegpiobit'}:
            fail(start,'sbit alias name conflicts with a register or generated support')
        if name in result:fail(start,'Duplicate sbit alias')
        result[name]=SBitBinding(name,register,bit,profile.registers[register],start,end,module.public(start))
    declarations=declared_names(module)
    protected=set(result)|{name.lower() for name in profile.registers}|{'sbit','apcgpio','apcreadgpiobit','apcwritegpiobit'}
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
        owner=owners[0]
        exported={owner.keys[j] for j in declared_names(owner) if owner.public(j)}
        # Public enums and module names also participate in name resolution.
        for j in range(max(owner.boundary-1,0)):
            if owner.keys[j:j+2]==['=','(']:
                end=next((k for k in range(j+2,owner.boundary) if owner.keys[k]==')'),owner.boundary)
                exported.update(owner.keys[j+2:end])
        if (exported|{owner.name}) & protected:
            fail(position,'Imported declaration conflicts with local sbit alias/register/support name')
    for name,binding in result.items():
        for i,key in enumerate(keys):
            if key!=name or binding.declaration_start<=i<=binding.declaration_end:continue
            if i<binding.declaration_end:fail(i,'sbit alias is used before its declaration')
            if i and keys[i-1] in ('.','@','^'):
                fail(i,'Qualified/addressed sbit references require separate expression support')
    return result

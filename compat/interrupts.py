"""Bounded Cortex-M4/M7 IV/ICS_AUTO project binding and integer exception wrappers."""
from dataclasses import dataclass,asdict
import json
from pathlib import Path
import re

from .targets import get_target

VECTOR_FILES = {name: 'f401-vectors.json' for name in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE')}
VECTOR_FILES.update({'STM32F767ZI':'f767-vectors.json', 'STM32H743VI':'h743-vectors.json',
                     'STM32H750VB':'h743-vectors.json'})
TARGETS = frozenset(VECTOR_FILES)
PREFIXES=('apc_isr_','apc_entry_')


def vector_table(target):
    if target not in TARGETS:
        raise ValueError('IRQ001: Interrupt bindings are not supported for this target')
    path = Path(__file__).parent / 'data' / VECTOR_FILES[target]
    return json.loads(path.read_text(encoding='utf-8'))['vectors']


def vector_names(target):
    return {name.lower(): row for row in vector_table(target)
            for name in (row['legacyName'], *row.get('aliases', ()))}


@dataclass(frozen=True)
class Binding:
    module:str
    procedure:str
    vectorIndex:int
    vectorName:str
    source:str
    line:int
    column:int
    policy:str='ICS_AUTO'
    orgAddress:int|None=None

    def report(self):
        data=dict(asdict(self),symbol='APC_ISR_'+str(self.vectorIndex))
        if self.orgAddress is None:
            data.pop('orgAddress')
        return data


class InterruptProject:
    def __init__(self,sources,paths,target):
        from .frontend import tokenize,CompatibilityError
        if len(sources)!=len(paths):raise ValueError('IRQ source/path count mismatch')
        self.target=target;self.modules={};self.bindings=[];claimed={};org_claimed={}
        for source,path in zip(sources,paths):
            tokens=[t for t in tokenize(source,str(path)) if t.kind not in ('space','comment')]
            keys=[t.text.lower() for t in tokens]
            def fail(i,message):raise CompatibilityError(str(path),tokens[i],'MP004',message)
            for i,t in enumerate(tokens):
                if t.kind=='id' and keys[i].startswith(PREFIXES):fail(i,'Identifier prefix is reserved for interrupt support')
            active=[i for i,k in enumerate(keys) if tokens[i].kind=='id' and k in ('iv','ics')]
            if not active:
                self.modules[str(path)]=(source,[],set(),[]);continue
            if target not in TARGETS:
                fail(active[0],'Interrupt binding requires '+', '.join(sorted(TARGETS)))
            table=vector_names(target)
            if len(keys)<3 or keys[0] not in ('program','unit') or tokens[1].kind!='id' or keys[2]!=';':
                fail(active[0],'Interrupt binding requires a named program or unit')
            module=keys[1];is_unit=keys[0]=='unit'
            boundary=keys.index('implementation') if is_unit and 'implementation' in keys else 0
            if is_unit and not boundary:fail(active[0],'Interrupt unit requires implementation')
            edits=[];allowed=set();local=[];bodies={};prototypes={};i=3
            def skip_record(start):
                depth=1;j=start+1
                while j<len(keys) and depth:
                    if keys[j]=='record':depth+=1
                    elif keys[j]=='end':depth-=1
                    j+=1
                if depth:fail(start,'Unterminated record in interrupt module')
                return j
            while i<len(keys):
                key=keys[i]
                if key=='record':i=skip_record(i);continue
                if key in ('class','object','operator','asm'):
                    fail(i,'Methods/operators/assembler in an interrupt module require separate verification')
                if key not in ('procedure','function'):
                    i+=1;continue
                start=i
                if i+2>=len(keys) or tokens[i+1].kind!='id' or keys[i+2] not in ('(',':',';'):
                    fail(i,'Interrupt module requires named top-level routines')
                name=keys[i+1];depth=0;header=None
                for j in range(i+2,len(keys)):
                    if keys[j]=='(':depth+=1
                    elif keys[j]==')':
                        depth-=1
                        if depth<0:fail(j,'Malformed routine header')
                    elif keys[j]==';' and depth==0:header=j;break
                    elif keys[j] in ('begin','end','procedure','function'):fail(j,'Malformed routine header')
                if header is None:fail(start,'Unterminated routine header')
                signature=keys[start:header+1]
                if is_unit and start<boundary:
                    prototypes.setdefault(name,[]).append((signature,start))
                    i=header+1;continue
                bodies.setdefault(name,[]).append(start)
                after=header+1
                if keys[after:after+1]==['iv']:
                    if signature not in (['procedure',name,';'],['procedure',name,'(',')',';']):
                        fail(start,'ISR must be a procedure without parameters or return value')
                    if (len(keys)<after+6 or tokens[after+1].kind!='id'
                            or keys[after+2:after+4]!=[';','ics'] or keys[after+5]!=';'):
                        fail(after,'Expected iv IVT_INT_name; ics ICS_AUTO;')
                    if keys[after+4]!='ics_auto':fail(after+4,'Only ICS_AUTO integer exception context is verified')
                    row=table.get(keys[after+1])
                    if row is None:fail(after+1,f'Unknown {target} interrupt vector name')
                    vector_name = next(name for name in (row['legacyName'], *row.get('aliases', ()))
                                       if name.lower()==keys[after+1])
                    vector=row['vectorIndex']
                    if row['stHandler']=='0':fail(after+1,'Reserved vector cannot be bound')
                    if vector<16 and vector!=15:fail(after+1,'Only SysTick and external IRQ contexts are verified')
                    if vector in claimed:fail(after+1,'Duplicate vector binding; first at '+claimed[vector])
                    claimed[vector]=f'{path}:{tokens[start].line}'
                    allowed.update((tokens[after].start,tokens[after+3].start))
                    iv_start=tokens[after].start
                    after+=6
                    org=None
                    if keys[after:after+1]==['org']:
                        if target!='STM32F767ZI' or not is_unit:
                            fail(after,'Interrupt ORG requires an STM32F767ZI unit implementation')
                        if (len(keys)<after+3 or tokens[after+1].kind not in ('hex','number')
                                or keys[after+2]!=';'):
                            fail(after,'Interrupt ORG requires a single literal address')
                        literal=tokens[after+1]
                        org=(int(literal.text.removeprefix('$'),16) if literal.kind=='hex'
                             else int(literal.text,10))
                        if not valid_org(get_target(target),org):
                            fail(after+1,'Interrupt ORG must be word-aligned inside Flash after the vector table')
                        if org in org_claimed:
                            fail(after+1,'Duplicate interrupt ORG address; first at '+org_claimed[org])
                        org_claimed[org]=f'{path}:{tokens[start].line}'
                        allowed.add(tokens[after].start)
                        after+=3
                    binding=Binding(module,tokens[start+1].text,vector,vector_name,str(path),
                                    tokens[start].line,tokens[start].column,orgAddress=org)
                    local.append(binding);self.bindings.append(binding)
                    edits.append((iv_start,tokens[after-1].end,f"public name 'APC_ISR_{vector}';"))
                # Only simple Pascal declarations may occur before the body.
                if keys[after:after+1] not in (['begin'],['var'],['const'],['type']):
                    fail(min(after,len(keys)-1),'Only Pascal local declarations or a body may follow the routine header/context')
                j=after
                while j<len(keys) and keys[j]!='begin':
                    if keys[j]=='record':j=skip_record(j);continue
                    if keys[j] in ('procedure','function','operator','forward','external','assembler','asm','class','object','public','export','interrupt','cdecl','stdcall','register','overload','inline','end','implementation'):
                        fail(j,'Nested or modified routine in interrupt module is not verified')
                    j+=1
                if j==len(keys):fail(start,'Missing routine body')
                depth=1;j+=1
                while j<len(keys) and depth:
                    if keys[j] in ('procedure','function','operator','asm'):fail(j,'Nested/assembler routine body is not verified')
                    if keys[j] in ('begin','case','try'):depth+=1
                    elif keys[j]=='end':depth-=1
                    j+=1
                if depth or keys[j:j+1]!=[';']:fail(start,'Unterminated routine body')
                i=j+1
            for binding in local:
                name=binding.procedure.lower()
                if len(bodies[name])!=1:fail(bodies[name][-1],'Duplicate ISR procedure definition')
                declared=prototypes.get(name,[])
                if len(declared)>1:fail(declared[-1][1],'Duplicate ISR prototype')
                for signature,index in declared:
                    if signature not in (['procedure',name,';'],['procedure',name,'(',')',';']):
                        fail(index,'ISR prototype must be a procedure without parameters')
            for index in active:
                if tokens[index].start not in allowed:fail(index,'IV/ICS must bind a top-level implementation procedure')
            self.modules[str(path)]=(source,edits,allowed,local)
        if self.bindings:
            from .callback_project import Module
            from .scoped_aliases import declared_names
            reserved=vector_names(target).keys() | {'ics_auto'}
            for path,(source,_,_,_) in self.modules.items():
                tokens=[t for t in tokenize(source,path) if t.kind not in ('space','comment')]
                module=Module(tokens,path);keys=module.keys
                names=declared_names(module)|({1} if len(keys)>1 else set())
                for i,key in enumerate(keys[:-1]):
                    if keys[i:i+2]==['=','(']:
                        end=next((j for j in range(i+2,len(keys)) if keys[j]==')'),len(keys))
                        names.update(range(i+2,end))
                for i in sorted(names):
                    if keys[i] in reserved:
                        raise CompatibilityError(path,tokens[i],'MP004','Vector/context constant redeclaration in an interrupt project is not supported')

    def context(self,source,path,target):
        if target!=self.target or str(path) not in self.modules:raise ValueError('Interrupt project context mismatch')
        original,edits,allowed,bindings=self.modules[str(path)]
        if original!=source:raise ValueError('Interrupt source changed after validation')
        return edits,allowed,[b.report() for b in bindings]

    def report(self):return [b.report() for b in self.bindings]


def valid_org(target,address):
    return (target.name=='STM32F767ZI' and type(address) is int and address%4==0
            and target.flash_base+target.vector_bytes<=address<target.flash_base+target.flash_bytes)


def render_org_layout(target,bindings,*,boot_units=()):
    fixed=[b for b in bindings if 'orgAddress' in b]
    if not fixed:
        return ''
    seen=set()
    for binding in fixed:
        address=binding['orgAddress']
        if (not valid_org(target,address) or address in seen
                or any(not re.fullmatch(r'[a-z_]\w*',binding[key],re.I|re.ASCII) for key in ('module','procedure'))):
            raise ValueError('IRQ003: Invalid or duplicate interrupt ORG placement')
        seen.add(address)
    if any(not re.fullmatch(r'[a-z_]\w*',unit,re.ASCII) for unit in boot_units):
        raise ValueError('IRQ003: Invalid unit name before interrupt ORG')
    startup = ['KEEP(*(.init .init.*))', '*(.text.startup .text.apc_entry_*)']
    startup.extend(f'*(.text.n_{unit}_$$_*)' for unit in boot_units)
    sections=[f'SECTIONS {{\n  .apc_boot {target.flash_base:#010x} : '
              '{ ' + ' '.join(startup) + ' } >flash']
    checks=[]
    previous='.apc_boot'
    for binding in sorted(fixed,key=lambda b:b['orgAddress']):
        address=binding['orgAddress']
        section=f".apc_irq_org_{binding['vectorIndex']}"
        source=f".text.n_{binding['module']}_$$_{binding['procedure']}".lower()
        symbol=binding['symbol']
        sections.append(f'  {section} {address:#010x} : {{ KEEP(*({source})) }} >flash')
        checks.extend([
            f'ASSERT(ADDR({previous}) + SIZEOF({previous}) <= {address:#010x}, "IRQ003: overlapping interrupt ORG placement");',
            f'ASSERT(SIZEOF({section}) > 0 && ({symbol} & ~1) == {address:#010x}, "IRQ003: incorrect interrupt ORG entry");',
        ])
        previous=section
    return '\n'.join([*sections,'}',*checks,'INSERT BEFORE .text;',''])


def render_startup(target,startup,bindings):
    rows=vector_table(target.name);valid={r['vectorIndex'] for r in rows if r['stHandler']!='0' and (r['vectorIndex']>=16 or r['vectorIndex']==15)}
    indices=[]
    for b in bindings:
        v=b['vectorIndex']
        if type(v) is not int or v not in valid or v in indices or b['symbol']!='APC_ISR_'+str(v) or b['policy']!='ICS_AUTO':
            raise ValueError('IRQ001: Invalid or duplicate interrupt binding')
        indices.append(v)
    slots={r['vectorIndex']:r['stHandler'] for r in rows}
    values=['_stack_top','_START']+[
        ('APC_ENTRY_'+str(i)) if i in indices else ('0' if slots[i]=='0' else 'Default_Handler')
        for i in range(2,target.irqs+16)]
    table=f'.syntax unified\n.cpu {target.cpu}\n.thumb\n.section .init.interrupt_vectors,"a",%progbits\n.balign 4\n.global g_vectors\ng_vectors:\n'
    table+=''.join('  .word '+value+'\n' for value in values)
    result=table+'.section .text.startup'+startup.split('.section .text.startup',1)[1]
    for vector in sorted(indices):
        result+=f'''
.section .text.apc_entry_{vector},"ax",%progbits
.global APC_ENTRY_{vector}
.type APC_ENTRY_{vector},%function
.thumb_func
APC_ENTRY_{vector}:
  push {{r4,lr}}
  mov r4,sp
  bic r0,r4,#7
  mov sp,r0
  bl APC_ISR_{vector}
  mov sp,r4
  pop {{r4,pc}}
.size APC_ENTRY_{vector},.-APC_ENTRY_{vector}
'''
    return result

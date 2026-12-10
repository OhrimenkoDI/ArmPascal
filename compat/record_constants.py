"""Bounded module-level positional record constants and direct Char constants.

Supports local aggregates and flat public records from direct USES units.
The backend lays out the fields and encodes decimal Real literals.
"""
import re

from .callback_project import Module
from .const_pointers import enum_declarations
from .sbit_bindings import public_names
from .record_members import definitions
from .records import field_spans
from .scoped_aliases import declared_names
from .capacities import CapacityConstants
from .ascii import ordinal

RANGES={'byte':(0,255),'char':(0,255),'word':(0,65535),'dword':(0,0xffffffff),
        'short':(-128,127),'integer':(-32768,32767),'longint':(-0x80000000,0x7fffffff)}
SCALARS = RANGES.keys() | {'real'}
DECIMAL = re.compile(r'[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?')

def lower_record_constants(tokens,path,project=None):
    from .frontend import CompatibilityError
    keys=[t.text.lower() for t in tokens];module=Module(tokens,path)
    records=definitions(module);record_names={r['name'] for r in records}
    bodies={i for r in records for i in range(r['start'],r['end']+1)}
    declared=declared_names(module)-bodies
    local_names={keys[i] for i in declared}
    units = {}
    for owner in getattr(project, 'modules', ()):
        if owner.is_unit:
            units.setdefault(owner.name, []).append(owner)
    imported_records = {}
    for dependency, position in module.imports:
        owners = units.get(dependency, ())
        if len(owners) == 1:
            owner, = owners
            for record in definitions(owner):
                name = record['name']
                if name not in local_names and owner.public(record['nameIndex']):
                    imported_records.setdefault(name, []).append((owner, position, record))
    candidates=[i for i in range(len(keys)-4) if tokens[i].kind=='id' and keys[i+1]==':' and
        keys[i+2] in record_names|imported_records.keys()|{'char'} and keys[i+3]=='=']
    if not candidates:return [],set(),set(),{}
    def fail(i,message):raise CompatibilityError(path,tokens[i],'MP025',message)
    sections={};scope={};section=None;at_module=True
    for i,key in enumerate(keys):
        if i in bodies:continue
        if key=='implementation':at_module=True;section=None
        if key in ('procedure','function','operator','begin'):at_module=False
        if key in ('const','type','var'):section=key
        sections[i]=section;scope[i]=at_module
        # Enum identifiers are not returned by declaration_names.
        if section=='type' and keys[i:i+2]==['=','(']:
            end=next((j for j in range(i+2,len(keys)) if keys[j] in (')',';')),len(keys))
            declared.update(j for j in range(i+2,end) if tokens[j].kind=='id')
    if any(k in ('with','object','class','label') for k in keys):fail(candidates[0],'Record/Char constants in WITH/class/object/label scopes require full scope resolution')
    imports = []
    for dependency, position in module.imports:
        owners = units.get(dependency, ())
        if len(owners) != 1:
            fail(position, 'Aggregate constant checking requires known direct USES units')
        owner, = owners
        imports.append((owner, position, public_names(owner)))
    imported_names = set().union(*(names for _, _, names in imports))
    def unique(name,index):
        if {i for i in declared if keys[i]==name}!={index} or name in imported_names:
            fail(index,'Constant/type name is shadowed, duplicated or conflicts with an import: '+name)
    def primitive(name,at):
        if name not in SCALARS:fail(at,'Only direct scalar field types are supported')
        if any(keys[i] in (name,'system') for i in declared) or name in imported_names or 'system' in imported_names:
            fail(at,'Primitive constant type is shadowed or imported ambiguously: '+name)
        return ('scalar',name)
    capacities=CapacityConstants(tokens);layouts={}

    def imported_type(name, at):
        def visible(position):
            return not module.is_unit or module.public(position) or at >= module.boundary

        found = {(owner.name, record['nameIndex']): (owner, record)
                 for owner, position, record in imported_records.get(name, ()) if visible(position)}
        exported_by = {owner.name for owner, position, names in imports if visible(position) and name in names}
        if len(found) != 1 or any(keys[i] == name for i in declared):
            fail(at, 'Record constant requires a unique visible named record')
        owner, record = next(iter(found.values()))
        owner_keys = owner.keys
        public_declarations = {i for i in declared_names(owner) | enum_declarations(owner)
                               if owner.public(i) and owner_keys[i] == name}
        if (exported_by != {owner.name} or public_declarations != {record['nameIndex']}
                or not record['moduleScope'] or record['fields'] is None):
            fail(at, 'Imported record type is shadowed or unsupported')
        if 'case' in owner_keys[record['start']:record['end']]:
            fail(at, 'Variant record constant initialization requires an explicit verified branch policy')

        shadowed = {owner_keys[i] for i in declared_names(owner) | enum_declarations(owner)
                    if owner.public(i)}
        for dependency, position in owner.imports:
            if owner.public(position):
                providers = units.get(dependency, ())
                if len(providers) != 1:
                    fail(at, 'Imported record field types require known USES units')
                shadowed.update(public_names(providers[0]))
        fields = []
        for indices, first, stop in field_spans(owner.tokens, record['start'], record['end']):
            kind = owner_keys[first]
            if stop != first+1 or kind not in SCALARS or kind in shadowed:
                fail(at, 'Imported record constants require direct scalar fields')
            fields.extend((owner.tokens[i].text, ('scalar', kind)) for i in indices)
        if not fields:
            fail(at, 'Empty record constants are not supported')
        return ('record', fields)

    def record_type(name,at,chain=()):
        if len(chain)>=8 or name in chain:fail(at,'Recursive/deep record constant type is not supported')
        found=[r for r in records if r['name']==name]
        if not found and not chain:
            return imported_type(name, at)
        if len(found)!=1:fail(at,'Record field requires a unique local named record')
        record=found[0];unique(name,record['nameIndex'])
        if not record['moduleScope'] or record['end']>=at:fail(at,'Record type must be module-level and precede the constant/type use')
        if 'case' in keys[record['start']:record['end']]:fail(at,'Variant record constant initialization requires an explicit verified branch policy')
        if record['fields'] is None:fail(at,'Unsupported record constant field layout')
        if name in layouts:return layouts[name]
        fields=[]
        for indices,first,stop in field_spans(tokens,record['start'],record['end']):
            if stop==first+1:
                base=keys[first]
                spec=primitive(base,first) if base in SCALARS else record_type(base,first,chain+(name,))
            elif keys[first:first+2]==['array','[']:
                close=next((j for j in range(first+2,stop) if keys[j]==']'),stop)
                if keys[close:close+2]!=[']','of'] or close+3!=stop:fail(first,'Only flat scalar field arrays are supported')
                base=keys[close+2];primitive(base,close+2)
                try:
                    if '..' in keys[first+2:close]:
                        dot=keys.index('..',first+2,close);lo=capacities.expression(first+2,dot);hi=capacities.expression(dot+1,close);count=hi-lo+1
                    else:count,_=capacities.string_capacity(first)
                    if not 1<=count<=65534:raise ValueError('array count outside 1..65534')
                except ValueError as exc:fail(first,'Unverified field array capacity: '+str(exc))
                if '..' not in keys[first+2:close] and base in ('short','longint'):
                    fail(first,'Short/LongInt capacity shorthand is not verified; use an explicit array range')
                # The existing record/Char-array pass lowers array of Char to Byte.
                # Its established storage contract includes one terminator byte.
                spec=('array',count,('scalar','byte' if base=='char' else base),base=='char')
            else:fail(first,'Unsupported record constant field type')
            fields += [(tokens[n].text,spec) for n in indices]
        if not fields:fail(at,'Empty record constants are not supported')
        layouts[name]=('record',fields);return layouts[name]
    constants={}
    for i in range(len(keys)-2):
        if not scope.get(i) or sections.get(i)!='const' or tokens[i].kind!='id' or (i and keys[i-1] not in ('const',';')):continue
        if keys[i+1]=='=':kind=None;first=i+2
        elif keys[i+1]==':' and keys[i+3:i+4]==['=']:kind=keys[i+2];first=i+4
        else:continue
        end=next((j for j in range(first,len(keys)) if keys[j]==';'),len(keys))
        constants.setdefault(keys[i],[]).append((i,kind,first,end))
    def value(first,stop,at,chain=()):
        if first>=stop:fail(at,'Missing scalar initializer')
        sign=1
        if keys[first] in ('+','-'):sign=-1 if keys[first]=='-' else 1;first+=1
        if first>=stop:fail(at,'Missing signed scalar initializer')
        token=tokens[first];parsed=ordinal(tokens,first)
        if parsed is not None and parsed[1]==stop:return sign*parsed[0]
        if first+1!=stop:fail(first,'Scalar constants support one literal or preceding local constant; expressions are unverified')
        if token.kind in ('number','hex'):
            try:return sign*(int(token.text[1:],16) if token.text.startswith('$') else int(token.text,16 if token.kind=='hex' else 10))
            except ValueError:fail(first,'Invalid integer constant literal')
        if token.kind=='id':
            name=keys[first];found=constants.get(name,[])
            if len(found)!=1 or name in chain or len(chain)>=16:fail(first,'Unknown, ambiguous or recursive scalar constant')
            index,kind,start,end=found[0];unique(name,index)
            if end>=at:fail(first,'Scalar constant must precede its use')
            result=value(start,end,index,chain+(name,))
            if kind is not None:
                if kind not in RANGES:
                    fail(index, 'Integer fields require integer/Char constant references')
                primitive(kind,index);low,high=RANGES[kind]
                if not low<=result<=high:fail(index,'Referenced typed constant is outside its declared range')
            return sign*result
        fail(first,'Only ASCII characters, #0..#255 and integer constants are supported')
    edits=[];handled=set();accepted=set();char_values={}
    def encode(spec,first,stop,at,depth=0):
        if depth>16:fail(first,'Aggregate initializer nesting exceeds supported bound')
        if spec[0]=='scalar':
            if spec[1] == 'real':
                literal = first+1 if keys[first] in ('+', '-') else first
                if literal+1 != stop or not DECIMAL.fullmatch(tokens[literal].text):
                    fail(first, 'Real record fields require a signed or unsigned decimal literal')
                return ''.join(token.text for token in tokens[first:stop])
            number=value(first,stop,at);low,high=RANGES[spec[1]]
            if not low<=number<=high:fail(first,'Initializer value is outside '+spec[1]+' range; no truncation is permitted')
            return f'System.AnsiChar({number})' if spec[1]=='char' else str(number)
        if stop-first<2 or keys[first]!='(' or keys[stop-1]!=')':fail(first,'Aggregate initializer requires parentheses')
        level=0;parts=[];begin=first+1
        for i in range(first+1,stop-1):
            if keys[i]=='(':level+=1
            elif keys[i]==')':
                level-=1
                if level<0:fail(i,'Unbalanced aggregate initializer')
            elif keys[i]==',' and level==0:parts.append((begin,i));begin=i+1
        if level:fail(first,'Unbalanced aggregate initializer')
        parts.append((begin,stop-1))
        expected=spec[1] if spec[0]=='array' else len(spec[1])
        if len(parts)!=expected or any(a==b for a,b in parts):fail(first,'Initializer count must exactly match all record fields/array elements')
        if spec[0]=='array':
            values=[encode(spec[2],a,b,at,depth+1) for a,b in parts]
            if spec[3]:values.append('0')
            return '('+','.join(values)+')'
        return '('+';'.join(name+':'+encode(child,a,b,at,depth+1) for (name,child),(a,b) in zip(spec[1],parts))+')'
    for i in candidates:
        if not scope.get(i) or sections.get(i)!='const' or (i and keys[i-1] not in ('const',';')):
            fail(i,'Record/Char constants require direct module-level CONST declarations')
        unique(keys[i],i);kind=keys[i+2];first=i+4
        stop=next((j for j in range(first,len(keys)) if keys[j]==';'),len(keys))
        if stop==len(keys):fail(i,'Unterminated constant declaration')
        spec=primitive(kind,i+2) if kind=='char' else record_type(kind,i+2)
        code=encode(spec,first,stop,i)
        edits.append((tokens[first].start,tokens[stop-1].end,code))
        handled.update(t.start for t in tokens[first:stop] if t.kind=='literal' or t.text=='#')
        if kind!='char':accepted.add(tokens[i].start)
        else:char_values[keys[i]]=(tokens[i].start,value(first,stop,i))
    return edits,handled,accepted,char_values

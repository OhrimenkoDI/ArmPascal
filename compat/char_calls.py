"""Bounded Char-buffer reads passed to source-local Byte value procedures.

No cast is needed: the storage adapter already emits Byte arrays. Permission
is granted only after resolving an unambiguous local declaration and body.
Unknown, imported, nested, overloaded and reference-parameter calls retain
the existing MP016 guard. This is deliberately not a general scope checker.
"""
from .callback_project import Module


def local_byte_procedures(module):
    tokens=module.tokens;keys=module.keys
    # These constructs need a richer scope/control-flow parser.
    if any(k in ('with','class','object','asm','try','overload','operator') for k in keys):
        return {},set(),[]
    declarations={};headers=set();bodies=[]
    pending=None;active=None;depth=0;record_depth=0;i=0
    while i<len(keys):
        key=keys[i]
        if key=='record':record_depth+=1
        elif record_depth and key=='end':record_depth-=1
        elif not record_depth:
            if key in ('procedure','function'):
                # Routine types and nested definitions are outside this boundary.
                if pending is not None or depth or i+1>=len(tokens) or tokens[i+1].kind!='id':
                    return {},set(),[]
                name=i+1;j=i+2;parens=0
                while j<len(keys):
                    if keys[j]=='(':parens+=1
                    elif keys[j]==')':parens-=1
                    elif keys[j]==';' and parens==0:break
                    if parens<0:return {},set(),[]
                    j+=1
                if j==len(keys):return {},set(),[]
                params=keys[i+2:j];count=0
                if key=='procedure' and params[:1]==['('] and params[-1:]==[')']:
                    groups=[];first=i+3
                    for stop in range(first,j):
                        if keys[stop] in (';',')'):
                            groups.append((first,stop));first=stop+1
                    valid=bool(groups)
                    for first,stop in groups:
                        group=keys[first:stop]
                        if len(group)<3 or group[-2:]!=[':','byte']:
                            valid=False;break
                        names=tokens[first:stop-2]
                        if len(names)%2!=1 or any(
                            (t.kind!='id' or t.text.lower() in ('var','const','out','constref')) if n%2==0 else t.text!=','
                            for n,t in enumerate(names)):
                            valid=False;break
                        count+=(len(names)+1)//2
                    if not valid:count=0
                row={'index':name,'end':j,'count':count,'public':module.public(name),'body':False}
                declarations.setdefault(keys[name],[]).append(row);headers.add(name)
                if not row['public']:pending=row
                i=j+1;continue
            elif key in ('external','forward') and pending is not None:
                pending['count']=0;pending=None
            elif key=='begin':
                if depth==0:
                    active=i
                    if pending is not None:pending['body']=True;pending=None
                depth+=1
            elif key=='case' and depth:depth+=1
            elif key=='end' and depth:
                depth-=1
                if depth==0:bodies.append((active,i));active=None
        i+=1
    result={}
    for name,rows in declarations.items():
        if not rows[0]['count'] or not all(r['count']==rows[0]['count'] for r in rows):continue
        if len(rows)==1 and rows[0]['body']:
            result[name]=(rows[0]['count'],rows[0]['end'])
        elif (len(rows)==2 and rows[0]['public'] and not rows[1]['public'] and rows[1]['body']):
            result[name]=(rows[0]['count'],rows[0]['end'])
    return result,headers,bodies


def byte_call_elements(tokens,variables,path,project=None):
    """Return token indices whose complete argument is a verified Char element."""
    from .strings import declaration_names
    module=Module(tokens,path);keys=module.keys
    signatures,headers,bodies=local_byte_procedures(module)
    if not signatures:return set()
    # Include formal parameters in the conflict set. Reject ambiguous names
    # module-wide instead of guessing their lexical scope.
    other={keys[i] for i in module.declarations if i not in headers}
    for i,k in enumerate(keys):
        if k==':':other.update(keys[n] for n in declaration_names(tokens,i) if n not in headers)
    for dependency,_ in module.imports:
        matches=[m for m in getattr(project,'modules',[]) if m.name==dependency and m.is_unit]
        if len(matches)!=1:return set()
        owner=matches[0]
        other.update(owner.keys[n] for n in owner.declarations if owner.public(n))
    if 'byte' in other or any(keys[n]=='byte' for n in headers):return set()
    signatures={name:shape for name,shape in signatures.items() if name not in other}
    allowed=set()
    for i,key in enumerate(keys):
        if key not in signatures or i in headers or i+1>=len(keys) or keys[i+1]!='(':continue
        count,available=signatures[key]
        if i<=available or not any(a<i<b for a,b in bodies):continue
        if i==0 or keys[i-1] not in ('begin',';','then','else','do'):continue
        args=[];first=i+2;parens=1;brackets=0;close=None
        for j in range(first,len(keys)):
            k=keys[j]
            if k=='(':parens+=1
            elif k==')':
                parens-=1
                if parens==0:args.append((first,j));close=j;break
            elif k=='[':brackets+=1
            elif k==']':brackets-=1
            elif k==',' and parens==1 and brackets==0:args.append((first,j));first=j+1
            elif k in (';','end'):break
        if close is None or len(args)!=count or brackets:continue
        for a,b in args:
            if (b-a==4 and keys[a] in variables and variables[keys[a]].character_array
                    and '.' not in tokens[a].text and keys[a+1]=='[' and keys[a+3]==']'
                    and tokens[a+2].kind in ('id','number','hex')):
                allowed.add(a)
    return allowed
